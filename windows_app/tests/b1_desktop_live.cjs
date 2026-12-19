/* End-to-end test of the approved Desktop shell, never uses a real model. */
const assert = require('node:assert/strict');
const {attachBrowserDiagnostics} = require('./browser_diagnostics.cjs');
const {chromium} = require('playwright-core');
const http = require('node:http');
function releaseProvider(url = process.env.B1_FAKE_CONTROL_URL) {
  return new Promise((resolve, reject) => {
    const req = http.request(url, {method:'POST', headers:{'X-Test-Control':process.env.B1_FAKE_CONTROL_TOKEN}}, res => {
      res.resume(); res.on('end', () => res.statusCode === 200 ? resolve() : reject(new Error(`provider release failed: ${res.statusCode}`)));
    });
    req.on('error', reject); req.setTimeout(5000, () => req.destroy(new Error('provider release timeout'))); req.end();
  });
}
async function activeRequest(page) {
  return page.evaluate(async () => {
    const csrf = document.querySelector('meta[name="b1-csrf"]').content;
    const r = await fetch('/api/b1', {method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':csrf}, body:JSON.stringify({action:'watch'})});
    return r.json();
  });
}
const bin = process.env.CHROMIUM_PATH ? null : require('@sparticuz/chromium');
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || await bin.executablePath(), args:bin ? bin.args : [], headless:true});
  const page = await browser.newPage({viewport:{width:1366,height:768}});
  const errors=[], apiActions=[];
  let expectedFailedRequests = 0;
  let arenaFakeKey = false;
  const arenaFake = {
    selected:false, model:'arena-auto', max_requests_per_day:5,
    max_output_tokens_per_request:1024, max_output_tokens_per_day:4096,
    usd_reservation_per_request:'0.01', usd_limit_per_turn:'0.05', usd_limit_per_day:'0.25',
  };
  const arenaCalls = [];
  const arenaStatus = () => ({
    provider:'arena', base_url:'https://api.arena.ai/v1', enabled:arenaFake.selected && arenaFakeKey,
    selected:arenaFake.selected, ready:arenaFake.selected && arenaFakeKey, module_enabled:true,
    config_valid:true, key_configured:arenaFakeKey, credential_store_available:true,
    model:arenaFake.model, max_requests_per_day:arenaFake.max_requests_per_day,
    max_output_tokens_per_request:arenaFake.max_output_tokens_per_request,
    max_output_tokens_per_day:arenaFake.max_output_tokens_per_day,
    usd_reservation_per_request:arenaFake.usd_reservation_per_request,
    usd_limit_per_turn:arenaFake.usd_limit_per_turn, usd_limit_per_day:arenaFake.usd_limit_per_day,
    ledger:{requests_today:0, requests_limit:arenaFake.max_requests_per_day,
      output_tokens_reserved_today:0, output_tokens_limit:arenaFake.max_output_tokens_per_day,
      known_cost_usd_today:'0', exact_cost_usd_today:null, pending_requests:0,
      unknown_requests:0, recent:[]}, ledger_error:'', budget_blocked:false,
  });
  const arenaRoute = async route => {
    const payload = route.request().postDataJSON();
    const {action} = payload;
    if (!String(action || '').startsWith('arena_')) { await route.continue(); return; }
    arenaCalls.push({action, payload});
    if (action === 'arena_status') {
      await route.fulfill({json:{api_version:'1.0-experimental',ok:true,arena:arenaStatus()}});
    } else if (action === 'arena_save_key') {
      arenaFakeKey = typeof payload.secret === 'string' && payload.secret.length > 0;
      await route.fulfill({json:{api_version:'1.0-experimental',ok:true,
        key_configured:arenaFakeKey,key_returned:false}});
    } else if (action === 'arena_delete_key') {
      arenaFakeKey = false;
      await route.fulfill({json:{api_version:'1.0-experimental',ok:true,
        key_configured:false,key_returned:false}});
    } else if (action === 'arena_configure') {
      Object.assign(arenaFake, payload, {selected:payload.enabled === true});
      await route.fulfill({json:{api_version:'1.0-experimental',ok:true,arena:arenaStatus()}});
    } else if (action === 'arena_restore_defaults') {
      arenaFake.selected = false;
      arenaFake.model = 'arena-auto';
      await route.fulfill({json:{api_version:'1.0-experimental',ok:true,arena:arenaStatus(),key_retained:true}});
    } else {
      await route.fulfill({status:400,json:{ok:false,error:{message:'unexpected synthetic Arena action'}}});
    }
  };
  const browserDiagnostics = attachBrowserDiagnostics(page, 'B1 Desktop', {
    // Suppress only the browser errors corresponding to the two deliberate aborts below.
    isExpectedConsoleError: message => {
      if (message !== 'Failed to load resource: net::ERR_FAILED' || expectedFailedRequests < 1) return false;
      expectedFailedRequests--;
      return true;
    },
  });
  page.on('request', r => { if (r.url().endsWith('/api/b1')) apiActions.push(r.postDataJSON().action); });
  page.on('request', r => { if (new URL(r.url()).hostname !== '127.0.0.1') errors.push('external request'); });
  await page.route('**/api/b1', arenaRoute);
  await page.goto(process.env.B1_TEST_URL + '/desktop/', {waitUntil:'load'});
  await page.waitForTimeout(100);
  assert.deepEqual(errors, [], `initial external-request check: ${errors.join('; ')}`);
  browserDiagnostics.assertClean('initial Desktop load');
  await page.locator('.desktop-shell').waitFor();
  await page.waitForFunction(() => !document.querySelector('#b1-new').disabled, null, {timeout:10000});

  // Exercise the previously unwired fixed-module and Arena controls using only
  // the local adapter plus a synthetic Arena response; no provider request is sent.
  await page.locator('.desktop-nav [data-page="modules"]').click();
  const webModule = page.locator('[data-runtime-module="web"]');
  await webModule.locator('[data-live-module-toggle="web"]').waitFor({timeout:10000});
  await webModule.locator('button[data-live-module-toggle="web"]').click();
  await webModule.getByText('ВЫКЛЮЧЕН', {exact:true}).waitFor({timeout:10000});
  assert(apiActions.includes('modules_set_enabled'), 'module control must call the local Desktop API');
  await webModule.locator('button[data-live-module-toggle="web"]').click();
  await webModule.getByText('ВКЛЮЧЁН', {exact:true}).waitFor({timeout:10000});
  await page.locator('.desktop-nav [data-page="cloud"]').click();
  await page.locator('#arena-secret').waitFor({timeout:10000});
  await page.waitForFunction(() => document.querySelector('#arena-secret')?.disabled === false, null, {timeout:10000});
  const syntheticKey = 'synthetic-test-key-not-a-real-credential';
  await page.locator('#arena-secret').fill(syntheticKey);
  await page.locator('#arena-key-form button[type="submit"]').click();
  await page.getByText('Ключ передан в Windows Credential Manager', {exact:false}).waitFor({timeout:10000});
  assert.equal(await page.locator('#arena-secret').inputValue(), '');
  const saveKeyCall = arenaCalls.find(call => call.action === 'arena_save_key');
  assert(saveKeyCall && saveKeyCall.payload.confirmed === true && saveKeyCall.payload.secret === syntheticKey);
  assert(!(await page.locator('body').innerText()).includes(syntheticKey), 'key must not be echoed in the UI');

  const arenaForm = page.locator('#arena-config-form');
  await arenaForm.locator('[name="model"]').fill('synthetic-arena-model');
  await arenaForm.locator('[name="max_requests_per_day"]').fill('5');
  await arenaForm.locator('[name="max_output_tokens_per_request"]').fill('512');
  await arenaForm.locator('[name="max_output_tokens_per_day"]').fill('2048');
  await arenaForm.locator('[name="usd_reservation_per_request"]').fill('0.01');
  await arenaForm.locator('[name="usd_limit_per_turn"]').fill('0.05');
  await arenaForm.locator('[name="usd_limit_per_day"]').fill('0.25');
  await arenaForm.locator('[name="enabled"]').check();
  await arenaForm.locator('button[type="submit"]').click();
  await page.waitForFunction(() => document.querySelector('#arena-action-status')?.textContent.includes('подтвердите передачу данных'), null, {timeout:10000});
  assert.equal(arenaCalls.filter(call => call.action === 'arena_configure').length, 0,
    'selecting Arena without consent must not reach even the local configure API');
  await arenaForm.locator('[name="consent_to_external_data"]').check();
  await arenaForm.locator('button[type="submit"]').click();
  await page.waitForFunction(() => document.querySelector('#arena-config-form [name="enabled"]')?.checked === true, null, {timeout:10000});
  const configureCall = arenaCalls.find(call => call.action === 'arena_configure');
  assert(configureCall?.payload.enabled === true && configureCall.payload.consent_to_external_data === true);
  assert.equal(configureCall.payload.model, 'synthetic-arena-model');

  await page.locator('.desktop-nav [data-page="modules"]').click();
  const arenaModule = page.locator('[data-runtime-module="arena"]');
  await arenaModule.locator('[data-live-module-toggle="arena"]').waitFor({timeout:10000});
  await arenaModule.locator('button[data-live-module-toggle="arena"][data-enabled="false"]').click();
  await arenaModule.getByText('ВЫКЛЮЧЕН', {exact:true}).waitFor({timeout:10000});
  const moduleDialogMessages = [];
  const acceptModuleDialog = async dialog => { moduleDialogMessages.push(dialog.message()); await dialog.accept(); };
  page.on('dialog', acceptModuleDialog);
  await arenaModule.locator('button[data-live-module-toggle="arena"][data-enabled="true"]').click();
  await arenaModule.getByText('ВКЛЮЧЁН', {exact:true}).waitFor({timeout:10000});
  page.off('dialog', acceptModuleDialog);
  assert(moduleDialogMessages.some(message => message.includes('тарифицироваться')),
    'reactivating a previously selected Arena route must be explicitly confirmed');
  await page.locator('.desktop-nav [data-page="cloud"]').click();
  await page.locator('#arena-test-connection').waitFor({timeout:10000});
  assert.equal(await page.locator('#arena-test-connection').isEnabled(), true);

  const readyRoute = route => route.fulfill({json:{ready:true,provider:'arena',message:'synthetic Arena API ready'}});
  await page.route('**/api/ready', readyRoute);
  await page.locator('#arena-test-connection').click();
  await page.getByText('Arena API отвечает на GET /models. Генерация и платный запрос не запускались.', {exact:true}).waitFor({timeout:10000});
  await page.unroute('**/api/ready', readyRoute);
  const statusRefreshes = arenaCalls.filter(call => call.action === 'arena_status').length;
  await page.locator('#arena-status-refresh').click();
  await page.getByText('Локальный статус Arena обновлён.', {exact:true}).waitFor({timeout:10000});
  assert(arenaCalls.filter(call => call.action === 'arena_status').length > statusRefreshes);

  const dialogMessages = [];
  const acceptDialog = async dialog => { dialogMessages.push(dialog.message()); await dialog.accept(); };
  page.on('dialog', acceptDialog);
  await page.locator('#arena-restore-defaults').click();
  await page.getByText('Настройки Arena сброшены', {exact:false}).waitFor({timeout:10000});
  assert.equal(arenaFakeKey, true, 'resetting provider settings must retain the credential');
  await page.locator('#arena-delete-key').click();
  await page.getByText('Ключ удалён из Windows Credential Manager', {exact:false}).waitFor({timeout:10000});
  assert.equal(arenaFakeKey, false);
  page.off('dialog', acceptDialog);
  assert(dialogMessages.some(message => message.includes('Сбросить выбор и лимиты Arena')));
  assert(dialogMessages.some(message => message.includes('Удалить ключ Arena')));
  assert.equal(apiActions.includes('send'), false, 'Arena UI management must not send a model generation request');
  assert.deepEqual(errors, [], 'synthetic Arena/module UI actions must stay on loopback');
  await page.unroute('**/api/b1', arenaRoute);
  console.log('Desktop module controls, explicit Arena consent, key redaction and read-only API check: OK');
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await page.waitForFunction(() => Boolean(document.querySelector('#b1-new')), null, {timeout:10000});
  await page.locator('#b1-new').click();
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
  await page.locator('#b1-prompt').fill('main_simple');
  await page.locator('#b1-send').click();
  await page.getByText('first streamed fragment', {exact:false}).waitFor({timeout:10000});
  assert.equal(await page.locator('#b1-stop').isEnabled(), true);
  const duringStream = await activeRequest(page);
  assert(duringStream.ok && duringStream.active?.request_id, 'first fragment must arrive during an active request');
  let eventDropped = false;
  await page.route('**/api/b1', async route => {
    if (route.request().postDataJSON().action === 'events' && !eventDropped) {
      eventDropped = true; expectedFailedRequests++; await route.abort('failed');
    } else await route.continue();
  });
  await page.getByText('Нет связи с ядром', {exact:false}).waitFor({timeout:10000});
  await page.unroute('**/api/b1');
  await releaseProvider();
  await page.getByText('synthetic streamed answer', {exact:false}).waitFor({timeout:10000});
  assert(eventDropped);
  await page.getByText('Завершение: completed', {exact:false}).waitFor({timeout:10000});
  assert.equal((await page.locator('#b1-history').innerText()).split('main_simple').length-1, 1);
  await page.locator('#b1-new').click();
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
  await page.locator('[data-chat-mode="Agent"]').click();
  await page.waitForFunction(() => document.querySelector('[data-chat-mode="Agent"]')?.getAttribute('aria-pressed') === 'true');
  await page.locator('#b1-prompt').fill('permission');
  await page.locator('#b1-send').click();
  await page.locator('#b1-permission:not([hidden])').waitFor({timeout:10000});
  const permissionPlacement = await page.evaluate(() => {
    const scroll=document.querySelector('#b1-conversation-scroll');
    const panel=document.querySelector('#b1-permission');
    const composer=document.querySelector('.composer-wrap');
    const buttons=panel.querySelector('.b1-live-permission-actions').getBoundingClientRect();
    const viewport=scroll.getBoundingClientRect();
    return {inside:scroll.contains(panel), gap:composer.getBoundingClientRect().top-panel.getBoundingClientRect().bottom,
      actionsVisible:buttons.top>=viewport.top && buttons.bottom<=viewport.bottom+1,
      following:scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<2};
  });
  assert(permissionPlacement.inside && permissionPlacement.actionsVisible && permissionPlacement.following,
    'approval actions must remain in the chat scroll area and visible above the composer');
  assert(permissionPlacement.gap>=32 && permissionPlacement.gap<=48,
    `approval card should keep a 32–48px gap above the composer, got ${permissionPlacement.gap}px`);
  assert((await page.locator('#b1-command').textContent()).includes('print(17)'));
  await page.reload({waitUntil:'domcontentloaded'});
  await page.locator('#b1-permission:not([hidden])').waitFor({timeout:10000});
  await page.locator('#b1-deny').click();
  await page.locator('#b1-permission').waitFor({state:'hidden',timeout:10000});
  await page.getByText('Завершение: completed',{exact:false}).waitFor({timeout:10000});
  await page.locator('#b1-new').click();
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
  await page.locator('[data-chat-mode="Agent"]').click();
  await page.waitForFunction(() => document.querySelector('[data-chat-mode="Agent"]')?.getAttribute('aria-pressed') === 'true');
  await page.locator('#b1-prompt').fill('permission_allow');
  await page.locator('#b1-send').click();
  await page.locator('#b1-permission:not([hidden])').waitFor({timeout:10000});
  await page.locator('#b1-allow').click();
  await page.locator('#b1-permission').waitFor({state:'hidden',timeout:10000});
  await page.getByText('Завершение: completed',{exact:false}).waitFor({timeout:10000});
  await page.locator('#b1-sessions button').filter({hasText:'main_simple'}).click();
  await page.locator('#b1-history').getByText('main_simple',{exact:true}).waitFor({timeout:10000});
  assert(!(await page.locator('#b1-history').innerText()).includes('permission'));
  await page.locator('#b1-new').click();
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
  await page.locator('#b1-prompt').fill('cancel');
  await page.locator('#b1-send').click();
  await page.getByText('waiting for stop',{exact:false}).waitFor({timeout:10000});
  assert.equal(await page.locator('#b1-stop').isEnabled(), true);
  assert((await activeRequest(page)).active?.request_id, 'stop must be available during an active request');
  await page.reload({waitUntil:'domcontentloaded'});
  await page.getByText('waiting for stop',{exact:false}).waitFor({timeout:10000});
  await page.locator('#b1-stop').click();
  await page.waitForFunction(() => document.querySelector('#b1-status')?.textContent.includes('Завершение: cancelled'), null, {timeout:10000});
  await releaseProvider(process.env.B1_FAKE_CANCEL_URL);
  await page.locator('#b1-new').click();
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
  let dropped = false;
  await page.route('**/api/b1', async route => {
    if (route.request().postDataJSON().action === 'send' && !dropped) {
      dropped=true; await route.fetch(); expectedFailedRequests++; await route.abort('failed');
    } else await route.continue();
  });
  await page.locator('#b1-prompt').fill('main_lost');
  await page.locator('#b1-send').click();
  await page.getByText('Неизвестен результат отправки', {exact:false}).waitFor({timeout:10000});
  await page.waitForFunction(() => document.querySelector('#b1-history').textContent.includes('main_lost'), null, {timeout:10000});
  await page.reload({waitUntil:'domcontentloaded'});
  await page.getByText('Неизвестен результат отправки', {exact:false}).waitFor({timeout:10000});
  assert.equal((await page.locator('#b1-history').innerText()).split('main_lost').length-1, 1);
  await page.locator('#b1-ack').click();
  await page.unroute('**/api/b1');
  await page.locator('#b1-new').click();
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
  await page.locator('#b1-prompt').fill('main_xss');
  const xssStart = apiActions.length;
  await page.locator('#b1-send').click();
  await page.getByText('<img src=x onerror=alert(1)> synthetic',{exact:false}).waitFor({timeout:10000});
  await page.getByText('Завершение: completed',{exact:false}).waitFor({timeout:10000});
  assert.equal(await page.locator('#b1-history img').count(), 0);
  assert.equal(apiActions.slice(xssStart).filter(action => action === 'snapshot').length, 0, 'normal turn must not request a full snapshot');
  await page.locator('#b1-new').click();
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
  await page.locator('#b1-prompt').fill('main_overflow');
  await page.locator('#b1-send').click();
  await page.getByText('overflow finished',{exact:false}).waitFor({timeout:10000});
  await page.getByText('Завершение: completed',{exact:false}).waitFor({timeout:10000});
  assert.equal((await page.locator('#b1-history').innerText()).split('main_overflow').length-1, 1);
  assert.deepEqual(errors, []);
  browserDiagnostics.assertClean('B1 Desktop browser scenario');
  await browser.close();
  console.log('Approved Desktop: chat, history, stream, permission, reload, stop and lost response: OK');
})().catch(e => {console.error(e); process.exit(1);});
