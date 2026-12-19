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
  await page.goto(process.env.B1_TEST_URL + '/desktop/', {waitUntil:'load'});
  await page.waitForTimeout(100);
  assert.deepEqual(errors, [], `initial external-request check: ${errors.join('; ')}`);
  browserDiagnostics.assertClean('initial Desktop load');
  await page.locator('.desktop-shell').waitFor();
  await page.waitForFunction(() => !document.querySelector('#b1-new').disabled, null, {timeout:10000});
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
  await page.locator('#b1-permission[open]').waitFor({timeout:10000});
  assert((await page.locator('#b1-command').textContent()).includes('print(17)'));
  await page.reload({waitUntil:'domcontentloaded'});
  await page.locator('#b1-permission[open]').waitFor({timeout:10000});
  await page.locator('#b1-deny').click();
  await page.locator('#b1-permission').waitFor({state:'hidden',timeout:10000});
  await page.getByText('Завершение: completed',{exact:false}).waitFor({timeout:10000});
  await page.locator('#b1-new').click();
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
  await page.locator('[data-chat-mode="Agent"]').click();
  await page.waitForFunction(() => document.querySelector('[data-chat-mode="Agent"]')?.getAttribute('aria-pressed') === 'true');
  await page.locator('#b1-prompt').fill('permission_allow');
  await page.locator('#b1-send').click();
  await page.locator('#b1-permission[open]').waitFor({timeout:10000});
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
