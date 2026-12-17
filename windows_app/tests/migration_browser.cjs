const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/mV0AAAAASUVORK5CYII=', 'base64');
(async () => {
 const context = await chromium.launchPersistentContext(process.env.B21_PROFILE, {
  executablePath: process.env.CHROMIUM_PATH, args:['--no-sandbox'], headless:true, viewport:{width:1600,height:1000},
 });
 try {
  const page = context.pages()[0] || await context.newPage();
  await page.goto('http://127.0.0.1:18765/desktop/', {waitUntil:'domcontentloaded'});
  await page.locator('#b1-provider').getByText('synthetic-b2-model', {exact:false}).waitFor();
  await page.waitForFunction(() => !document.querySelector('#b1-send').disabled);
  const api = (action, fields={}) => page.evaluate(async ({action,fields}) => {
   const csrf = document.querySelector('meta[name=b1-csrf]').content;
   const res = await fetch('/api/b1',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({action,...fields})});
   const data = await res.json(); if (!res.ok || !data.ok) throw new Error(JSON.stringify(data)); return data;
  }, {action,fields});
  const nav = async name => { await page.locator(`.desktop-nav [data-page=${name}]`).click(); };
  const history = async () => { await nav('history'); await page.locator('#live-history-list .history-entry').first().waitFor(); };
  const open = async id => {
   await page.locator(`[data-history-action=open][data-session-id="${id}"]`).click();
   await page.locator('#b1-prompt').waitFor();
   await page.waitForFunction(id => document.querySelector('#b1-sessions [aria-current=true]')?.dataset.b1Session === id, id);
  };
  const rename = async (id, title) => {
   page.once('dialog', d => d.accept(title));
   await page.locator(`[data-history-action=rename][data-session-id="${id}"]`).click();
   await page.locator('.history-entry h2').getByText(title, {exact:true}).waitFor();
  };
  const send = async (text, expected='stream synthetic response') => {
   await page.locator('#b1-prompt').fill(text);
   await page.locator('#b1-composer button[type=submit]').click();
   await page.waitForFunction(() => !document.querySelector('#b1-send').disabled);
   await page.getByText(expected, {exact:false}).last().waitFor();
  };
  if (process.env.B21_PHASE === 'first') {
   // Independent widths and open state across sections, using actual keyboard resizers.
   await page.locator('.left-resize').focus(); await page.keyboard.press('ArrowRight');
   await page.locator('.right-resize').focus(); await page.keyboard.press('ArrowLeft');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '248px');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '320px');
   await page.locator('.topbar [data-action=toggle-right]').click();
   assert.equal(await page.locator('.desktop-shell').evaluate(n=>n.classList.contains('right-collapsed')), true);
   await nav('settings');
   assert.equal(await page.locator('.desktop-shell').evaluate(n=>n.classList.contains('right-collapsed')), false);
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '310px');
   await page.locator('.left-resize').focus(); await page.keyboard.press('ArrowLeft');
   await nav('chat');
   assert.equal(await page.locator('.desktop-shell').evaluate(n=>n.classList.contains('right-collapsed')), true);
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '248px');
   await page.locator('.topbar [data-action=toggle-right]').click();
   await nav('settings');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '228px');
   await nav('chat');
   await nav('local');
   await page.getByText('Модель, сообщённая сервером: synthetic-b2-model', {exact:true}).waitFor();
   await page.getByText('Поиск GGUF и управление запуском моделей', {exact:false}).waitFor();
   let logRequests = 0;
   await page.route(/\/api\/logs\?/, async route => { logRequests++; await route.continue(); });
   await nav('diagnostics');
   assert.equal(logRequests, 0, 'logs must not be loaded automatically');
   await page.locator('#live-log-load').click();
   await page.locator('#live-log-text').getByText('<img src=x onerror=alert(1)> synthetic log', {exact:true}).waitFor();
   assert.equal(logRequests, 1);
   assert.equal(await page.locator('#live-log-text img').count(), 0);
   await page.unroute(/\/api\/logs\?/);
   await nav('settings');
   await page.locator('[data-settings-tab=workspace]').click();
   await page.locator('#live-permission-restrict [name=effect]').selectOption('deny');
   await page.locator('#live-permission-restrict [name=rule]').selectOption('class:net');
   await page.locator('#live-permission-restrict button[type=submit]').click();
   await page.locator('.live-policy-list code').getByText('class:net', {exact:true}).waitFor();
   await nav('chat');
   const initial = (await api('snapshot')).state;
   assert.equal(initial.vision_enabled, true, 'synthetic model/projector fixture did not activate vision');
   const a = initial.session_id;
   await history(); await rename(a, 'Альфа vision');
   await page.locator('#live-history-new').click(); await page.locator('#b1-prompt').waitFor();
   const b = (await api('snapshot')).state.session_id; assert.notEqual(a,b);
   await history(); await rename(b, 'Бета проект');
   await page.locator('#live-history-search').fill('Альфа');
   assert.equal(await page.locator('.history-entry').count(), 1);
   await open(a);
   await page.locator('#b1-file').setInputFiles({name:'browser-image.png',mimeType:'image/png',buffer:png});
   await page.getByText('browser-image.png · vision + путь', {exact:false}).waitFor();
   assert.equal(await page.locator('#b1-new').isDisabled(), true);
   await history();
   await page.locator(`[data-history-action=open][data-session-id="${b}"]`).click();
   await page.getByText('Уберите вложения из очереди', {exact:false}).waitFor();
   assert.equal((await api('snapshot')).state.session_id,a);
   await api('set_generation_options', {options:{stream:false}});
   await nav('chat'); await send('vision browser request', 'settings synthetic response');
   await nav('cost');
   await page.locator('#live-cost-prompt').getByText('4', {exact:true}).waitFor();
   await page.locator('#live-cost-completion').getByText('3', {exact:true}).waitFor();
   await page.locator('#live-cost-total').getByText('7', {exact:true}).waitFor();
   await page.getByText('Денежная стоимость: не рассчитана.', {exact:false}).waitFor();
   await api('set_generation_options', {options:{stream:true}});
   const aState = (await api('snapshot')).state;
   assert.ok(aState.uploaded_files.some(f=>f.name === 'browser-image.png'));
   await history(); await open(b);
   assert.ok(!(await api('snapshot')).state.uploaded_files.some(f=>f.name === 'browser-image.png'));
   await nav('tools');
   const webTool = page.locator('#live-tools-list .settings-card').filter({has:page.getByRole('heading',{name:'web_search',exact:true})});
   await webTool.getByText('Доступен в текущем режиме').waitFor();
   await nav('projects'); await page.locator('#live-project-create').waitFor();
   await page.locator('#live-project-create [name=web]').check();
   await page.locator('#live-project-create [name=coding]').check();
   await page.locator('#live-project-create button[type=submit]').click();
   await page.locator('.live-project-form').waitFor();
   const projectId = await page.locator('.live-project-form').getAttribute('data-project-id');
   await page.locator(`[data-project-assign="${projectId}"]`).click();
   await page.getByText(`Текущая политика: ${projectId}`, {exact:true}).waitFor();
   await nav('tools');
   await webTool.getByText('Отключён политикой проекта').waitFor();
   const capabilities = await api('capabilities');
   assert.ok(!capabilities.tools.includes('web_search') && !capabilities.tools.includes('run_command'));
   await nav('chat'); await send('project policy check');
   await history();
   page.once('dialog', d=>d.accept());
   await page.locator(`[data-history-action=delete][data-session-id="${a}"]`).click();
   await page.locator(`[data-history-action=delete][data-session-id="${a}"]`).waitFor({state:'detached'});
   await page.evaluate(state => localStorage.setItem('migration-e2e-fixture',JSON.stringify(state)), {a,b,projectId});
  } else {
   const state = await page.evaluate(() => JSON.parse(localStorage.getItem('migration-e2e-fixture')));
   assert.ok(state);
   // Chat and settings retain independent geometry after backend/browser restart.
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '248px');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '320px');
   await nav('settings');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '228px');
   await history();
   assert.equal(await page.locator(`[data-history-action=open][data-session-id="${state.a}"]`).count(), 0);
   await page.getByText('Бета проект', {exact:true}).waitFor();
   await open(state.b);
   assert.ok(!(await api('snapshot')).state.uploaded_files.some(f=>f.name === 'browser-image.png'));
   await nav('settings'); await page.locator('[data-settings-tab=workspace]').click();
   await page.locator('.live-policy-list code').getByText('class:net', {exact:true}).waitFor();
   await nav('projects');
   await page.getByText(`Текущая политика: ${state.projectId}`, {exact:true}).waitFor();
   const caps = await api('capabilities'); assert.ok(!caps.tools.includes('web_search') && !caps.tools.includes('run_command'));
  }
  console.log(`Desktop migration browser ${process.env.B21_PHASE}: OK`);
 } finally { await context.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
