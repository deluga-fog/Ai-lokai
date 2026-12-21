const assert = require('node:assert/strict');
const { attachBrowserDiagnostics, waitForCspCompatibleFunction } = require('./browser_diagnostics.cjs');
const { chromium } = require('playwright-core');
(async () => {
 const browser = await chromium.launchPersistentContext(process.env.B21_PROFILE, {executablePath:process.env.CHROMIUM_PATH,args:['--no-sandbox'],headless:true});
 try {
  const page = browser.pages()[0] || await browser.newPage();
  const browserDiagnostics = attachBrowserDiagnostics(page, 'B2 settings', {
   // This phase intentionally aborts one upload response to test ambiguous outcome handling.
   isExpectedConsoleError: message => message === 'Failed to load resource: net::ERR_FAILED',
  });
  if (process.env.B21_PHASE === 'first') await page.addInitScript(() => {
   const key = 'ai-lokai-desktop-live-v1';
   const saved = JSON.parse(localStorage.getItem(key) || '{}');
   saved.pagePanels = {...(saved.pagePanels || {}), settings:{
    ...(saved.pagePanels?.settings || {}), sidebarOpen:true, rightOpen:true, rightWidth:360,
   }};
   localStorage.setItem(key, JSON.stringify(saved));
  });
  await page.goto('http://127.0.0.1:18765/desktop/', {waitUntil:'load'});
  await page.waitForTimeout(100);
  browserDiagnostics.assertClean('initial Desktop load');
  await page.locator('#b1-provider').getByText('synthetic-b2-model', {exact:false}).waitFor();
  await page.locator('[data-page=settings]').click();
  await page.locator('#live-generation').waitFor({state:'attached'});
  if (process.env.B21_PHASE === 'first') {
   const settingsChatPanel = await page.evaluate(() => ({
    collapsed:document.querySelector('.desktop-shell')?.classList.contains('right-collapsed'),
    width:getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim(),
    panelDisplay:getComputedStyle(document.querySelector('#work-panel')).display,
    toggleHidden:document.querySelector('.topbar [data-action=toggle-right]')?.hidden,
    expanded:document.querySelector('.topbar [data-action=toggle-right]')?.getAttribute('aria-expanded'),
   }));
   assert.deepEqual(settingsChatPanel, {collapsed:true,width:'0px',panelDisplay:'none',toggleHidden:true,expanded:'false'},
    'settings never shows or reserves the chat data panel, even when a stale page layout had it open');
   await page.locator('.topbar [data-action=toggle-right]').evaluate(button => button.click());
   assert.equal(await page.locator('.desktop-shell').evaluate(node => node.classList.contains('right-collapsed')),
    true, 'programmatic panel toggles cannot reopen chat data on settings');
   await page.locator('[data-setting=scale]').fill('115');
   await page.locator('[data-setting=textSize]').fill('19');
   await page.locator('[data-setting=composerWidth]').selectOption('wide');
   await page.locator('[data-settings-tab=telemetry]').click();
   await page.locator('[data-setting=footerVisible]').uncheck();
   await page.locator('[data-setting=resourceInterval]').selectOption('5');
   await page.locator('[data-metric=gpu]').uncheck();
   assert.equal(await page.locator('.footer').isVisible(),false);
   await page.locator('[data-settings-tab=workspace]').click();
   await page.locator('#live-workspace [name=root]').fill(process.env.B21_WORKSPACE);
   let workForm = await page.locator('#live-workspace').elementHandle();
   await page.locator('#live-workspace [type=submit]').click();
   await waitForCspCompatibleFunction(page, el => !el.isConnected, workForm);
   await page.locator('[data-settings-tab=connection]').click();
   await page.locator('#live-connection [name=model]').fill('synthetic-other-model');
   let oldForm = await page.locator('#live-connection').elementHandle();
   let localModelConsent = '';
   page.once('dialog', async dialog => { localModelConsent=dialog.message(); await dialog.accept(); });
   await page.locator('#live-connection [type=submit]').click();
   await waitForCspCompatibleFunction(page, el => !el.isConnected, oldForm);
   assert(localModelConsent.includes('не загружает, не останавливает и не перезапускает KoboldCpp'));
   await page.locator('[data-settings-tab=generation]').click();
   assert.equal(await page.locator('#live-generation [name=temperature]').inputValue(), '0.3');
   assert.equal(await page.locator('#live-generation [name=top_k]').inputValue(), '');
   const initial = await page.evaluate(async () => { const csrf = document.querySelector('meta[name=b1-csrf]').content; const r = await fetch('/api/b1',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({action:'snapshot'})}); return (await r.json()).state.generation_options; });
   assert.equal(initial.temperature, 0.3); assert.equal(initial.top_k, null);
   await page.locator('[data-number-range=temperature]').fill('0.45');
   assert.equal(await page.locator('#live-generation [name=temperature]').inputValue(), '0.45');
   await page.locator('#live-generation [name=temperature]').fill('');
   assert.equal(await page.locator('#live-generation [name=temperature]').inputValue(), '');
   await page.locator('#live-generation [name=max_tokens]').fill('77');
   await page.locator('#live-generation [name=temperature]').fill('0.6');
   await page.locator('#live-generation [name=top_p]').fill('0.75');
   await page.locator('#live-generation [name=top_k]').fill('45');
   await page.locator('#live-generation [name=repetition_penalty]').fill('1.15');
   await page.locator('#live-generation [name=stream]').uncheck();
   oldForm = await page.locator('#live-generation').elementHandle();
   await page.locator('#live-generation button').click();
   await waitForCspCompatibleFunction(page, el => !el.isConnected, oldForm);
   await page.locator('[data-settings-tab=workspace]').click();
   await page.locator('#live-components [name=web]').uncheck();
   oldForm = await page.locator('#live-components').elementHandle();
   await page.locator('#live-components button').click();
   await waitForCspCompatibleFunction(page, el => !el.isConnected, oldForm);
   assert.equal(await page.locator('#live-components [name=web]').isChecked(),false);
  } else {
   assert.equal(await page.locator('[data-setting=scale]').inputValue(),'115');
   assert.equal(await page.locator('[data-setting=textSize]').inputValue(),'19');
   assert.equal(await page.locator('[data-setting=composerWidth]').inputValue(),'wide');
   assert.equal(await page.locator('[data-setting=footerVisible]').isChecked(),false);
   assert.equal(await page.locator('[data-setting=resourceInterval]').inputValue(),'5');
   assert.equal(await page.locator('[data-metric=gpu]').isChecked(),false);
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--ui-scale').trim()), '1.15');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--message-size').trim()), '19px');
   assert.equal(await page.locator('#live-workspace [name=root]').inputValue(),process.env.B21_WORKSPACE);
   assert.equal(await page.locator('#live-connection [name=model]').inputValue(),'synthetic-other-model');
   assert.equal(await page.locator('#live-generation [name=max_tokens]').inputValue(),'77');
   assert.equal(await page.locator('#live-generation [name=top_k]').inputValue(),'45');
   assert.equal(await page.locator('#live-generation [name=stream]').isChecked(),false);
   assert.equal(await page.locator('#live-components [name=web]').isChecked(),false);
  }
  await page.locator('[data-page=chat]').click();
  await page.locator('#b1-interaction-mode').selectOption('Agent');
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-interaction-mode')?.value === 'Agent'
    && document.querySelector('#b1-interaction-mode')?.disabled === false);
  if (process.env.B21_PHASE !== 'first') await page.getByText('settings synthetic response', {exact:false}).last().waitFor();
  const normalDraft = 'settings '+process.env.B21_PHASE;
  await page.locator('#b1-prompt').fill(normalDraft);
  await page.locator('#b1-prompt').press('Shift+Enter');
  assert.equal(await page.locator('#b1-prompt').inputValue(), normalDraft+'\n',
    'Shift+Enter inserts a newline in the normal ChatBar editor');
  await page.locator('#b1-prompt').press('Enter');
  await page.getByText('settings synthetic response', {exact:false}).last().waitFor();
  await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-send').disabled);
  if (process.env.B21_PHASE !== 'first') {
   await page.locator('[data-page=settings]').click();
   await page.locator('[data-settings-tab=generation]').click();
   await page.locator('#live-generation [name=temperature]').fill('');
   await page.locator('#live-generation [name=top_k]').fill('');
   await page.locator('#live-generation [name=stream]').check();
   const oldForm = await page.locator('#live-generation').elementHandle();
   await page.locator('#live-generation button').click();
   await waitForCspCompatibleFunction(page, el => !el.isConnected, oldForm);
   await page.locator('[data-page=chat]').click();
   await page.locator('#b1-prompt').fill('settings stream');
   await page.locator('#b1-prompt').press('Control+Enter');
   await page.getByText('stream synthetic response', {exact:false}).last().waitFor();
   await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-new').disabled);
   await page.locator('#b1-new').click();
   await waitForCspCompatibleFunction(page, async root => {
     const csrf = document.querySelector('meta[name=b1-csrf]').content;
     const response = await fetch('/api/b1',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({action:'state'})});
     const data = await response.json(); return data?.state?.workspace_dir?.startsWith(root + '/');
   }, process.env.B21_WORKSPACE);
   // File upload is bound to the selected chat; it must not be repeated after an ambiguous response.
   await page.locator('#b1-file').setInputFiles({name:'notes.txt', mimeType:'text/plain', buffer:Buffer.from('synthetic notes')});
   await page.locator('#b1-files').getByText('notes.txt ·', {exact:false}).waitFor();
   assert.equal(await page.locator('#b1-new').isDisabled(), true);
   await page.locator('#b1-prompt').fill('attachment synthetic');
   await page.locator('#b1-prompt').press('Control+Enter');
   await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-send').disabled);
   await page.locator('#b1-saved-files').locator('text=notes.txt').waitFor({state:'attached'});
   let calls = 0;
   await page.route('**/api/b1-upload', async route => { calls++; await route.fetch(); await route.abort(); });
   await page.locator('#b1-file').setInputFiles({name:'uncertain.txt', mimeType:'text/plain', buffer:Buffer.from('unknown outcome')});
   await page.locator('#b1-ack').waitFor();
   await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-ack').disabled);
   assert.equal(calls, 1);
   await page.locator('#b1-ack').click();
   await page.unroute('**/api/b1-upload');
   await page.locator('#b1-saved-files').locator('text=uncertain.txt').waitFor({state:'attached'});
   assert.equal(calls, 1);
  }
  browserDiagnostics.assertClean('Desktop browser scenario');
  console.log(`B2.1 settings browser ${process.env.B21_PHASE}: OK`);
 } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
