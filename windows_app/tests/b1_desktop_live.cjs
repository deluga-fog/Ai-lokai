/* End-to-end test of the approved Desktop shell, never uses a real model. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {attachBrowserDiagnostics, waitForCspCompatibleFunction} = require('./browser_diagnostics.cjs');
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
async function currentSnapshot(page) {
  return page.evaluate(async () => {
    const csrf = document.querySelector('meta[name="b1-csrf"]').content;
    const r = await fetch('/api/b1', {method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':csrf}, body:JSON.stringify({action:'snapshot'})});
    return r.json();
  });
}
async function assertNoCyrillicUi(page, label) {
  const remaining = await page.evaluate(() => {
    const cyrillic = /[\u0400-\u04FF]/;
    const excluded = 'script,style,noscript,textarea,code,pre,.message-text,.thinking p,.b1-message-content,[data-no-translate],[contenteditable="true"]';
    const visible = element => Boolean(element && (element.offsetWidth || element.offsetHeight || element.getClientRects().length));
    const output = [];
    const walker = document.createTreeWalker(document.querySelector('.desktop-shell'), NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      if (!node.data.trim() || node.parentElement?.closest(excluded) || !visible(node.parentElement)) continue;
      if (cyrillic.test(node.data)) output.push(node.data.trim());
    }
    for (const element of document.querySelectorAll('[aria-label],[title],[placeholder]')) {
      if (!visible(element)) continue;
      for (const attribute of ['aria-label','title','placeholder']) {
        const value = element.getAttribute(attribute);
        if (value && cyrillic.test(value)) output.push(`${attribute}: ${value}`);
      }
    }
    return [...new Set(output)];
  });
  assert.deepEqual(remaining, [], `${label} has untranslated UI text: ${remaining.join(' | ')}`);
}
async function createNewChat(page) {
  const previousSession = await page.locator('#b1-prompt').getAttribute('data-session-id');
  await page.locator('#b1-new').click();
  await waitForCspCompatibleFunction(page, previous => {
    const button = document.querySelector('#b1-new');
    const prompt = document.querySelector('#b1-prompt');
    return button && !button.disabled && prompt?.dataset.sessionId && prompt.dataset.sessionId !== previous;
  }, previousSession, {timeout:10000});
  await page.getByText('Новый чат. Напишите сообщение.', {exact:true}).waitFor({timeout:10000});
}
const bin = process.env.CHROMIUM_PATH ? null : require('@sparticuz/chromium');
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || await bin.executablePath(), args:bin ? bin.args : [], headless:true});
  const page = await browser.newPage({viewport:{width:1366,height:768}});
  const errors=[], apiActions=[], uploadRequests=[];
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
  page.on('request', r => { if (new URL(r.url()).pathname === '/api/b1-upload') uploadRequests.push(r); });
  page.on('request', r => { if (new URL(r.url()).hostname !== '127.0.0.1') errors.push('external request'); });
  const noModelRoute = route => route.fulfill({json:{ready:false,provider:'koboldcpp',models:[],
    message:'Модель недоступна: подключите локальный KoboldCpp.'}});
  await page.route('**/api/b1', arenaRoute);
  await page.route('**/api/ready', noModelRoute);
  await page.goto(process.env.B1_TEST_URL + '/desktop/', {waitUntil:'load'});
  await page.waitForTimeout(100);
  assert.deepEqual(errors, [], `initial external-request check: ${errors.join('; ')}`);
  browserDiagnostics.assertClean('initial Desktop load');
  await page.locator('.desktop-shell').waitFor();
  await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-new').disabled, null, {timeout:10000});
  await page.locator('#b1-prompt').waitFor();
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-model-select')?.options[0]?.textContent === 'Модель недоступна');
  assert.equal(await page.locator('#b1-new').isVisible(), true, 'the live sidebar exposes a working new-chat action');
  assert.equal(await page.locator('#b1-interaction-mode').count(), 1);
  assert.equal(await page.locator('#b1-model-select option').count(), 1, 'no synthetic model options are shown');
  for (const pageName of ['tools', 'skills', 'tasks'])
    assert.equal(await page.locator(`.desktop-nav [data-page="${pageName}"]`).count(), 0, `${pageName} has no duplicate placeholder route`);
  for (const pageName of ['chat','projects','local','modules','diagnostics','settings','memory','voice','cost'])
    assert.equal(await page.locator(`.desktop-nav [data-page="${pageName}"]`).count(), 1,
      `${pageName} remains reachable from the compact live navigation`);
  await page.locator('#desktop-models-nav > summary').waitFor();
  await page.locator('#desktop-nav-more > summary').click();
  for (const pageName of ['memory','voice','cost'])
    assert.equal(await page.locator(`.desktop-nav [data-page="${pageName}"]`).isVisible(), true,
      `${pageName} is available inside the additional-functions disclosure`);
  await page.locator('#desktop-nav-more > summary').click();
  await page.locator('#desktop-models-nav > summary').click();
  assert.equal(await page.locator('.desktop-nav [data-page="local"]').isVisible(), true);
  assert.equal(await page.locator('.desktop-nav [data-page="cloud"]').count(), 1,
    'the cloud route has a single availability-controlled entry');
  await page.locator('#desktop-models-nav > summary').click();
  assert.equal(await page.locator('#b1-sessions').count(), 1);
  assert.equal(await page.locator('.nav-archive-link').isVisible(), true);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true,
    'the live shell has no horizontal overflow at the desktop viewport');
  await createNewChat(page);
  assert.equal(await page.locator('#b1-chat > .chat-header').isVisible(), true,
    'a new empty chat keeps its introductory header');
  assert.equal(await page.locator('#b1-core-warning').isVisible(), true,
    'a new empty chat keeps the workspace safety warning visible');
  const permissionsBeforeFirstMessage = (await currentSnapshot(page)).state.permission_policy;
  fs.mkdirSync(path.join(process.cwd(), 'FIX4_SCREENSHOTS'), {recursive:true});
  await page.screenshot({path:path.join(process.cwd(), 'FIX4_SCREENSHOTS', '023-live-after.png'), animations:'disabled'});

  const draftSession = await page.locator('#b1-prompt').getAttribute('data-session-id');
  const layoutDraft = 'Draft retained across settings navigation';
  await page.locator('#b1-prompt').fill(layoutDraft);
  await page.locator('.desktop-nav [data-page="settings"]').click();
  await page.locator('.live-settings > h1').waitFor({timeout:10000});
  await page.locator('[data-settings-tab="connection"]').click();
  await page.locator('#live-connection').waitFor({state:'visible',timeout:10000});
  const setConnectionCallsBeforeNoop = apiActions.filter(action => action === 'set_connection').length;
  let unexpectedNoopConfirmation = false;
  const noopDialog = async dialog => { unexpectedNoopConfirmation = true; await dialog.dismiss(); };
  page.on('dialog', noopDialog);
  await page.locator('#live-connection button[type="submit"]').click();
  await page.waitForTimeout(100);
  page.off('dialog', noopDialog);
  assert.equal(unexpectedNoopConfirmation, false, 'saving unchanged local provider details needs no confirmation');
  assert.equal(apiActions.filter(action => action === 'set_connection').length, setConnectionCallsBeforeNoop,
    'saveLocalConnection is never called without an explicit confirmation for a changed value');
  const setConnectionCallsBeforeCancel = apiActions.filter(action => action === 'set_connection').length;
  await page.locator('#live-connection [name="model"]').fill('synthetic-consent-check');
  let localSaveDialogMessage = '';
  const cancelLocalSave = async dialog => { localSaveDialogMessage = dialog.message(); await dialog.dismiss(); };
  page.on('dialog', cancelLocalSave);
  await page.locator('#live-connection button[type="submit"]').click();
  await waitForCspCompatibleFunction(page, () => document.querySelector('#live-connection button[type="submit"]')?.disabled === false,
    null,{timeout:10000});
  page.off('dialog', cancelLocalSave);
  assert(localSaveDialogMessage.includes('не загружает, не останавливает и не перезапускает KoboldCpp'),
    'changing the local model ID requires an explicit confirmation with no server reload claim');
  assert.equal(apiActions.filter(action => action === 'set_connection').length, setConnectionCallsBeforeCancel,
    'dismissing local model confirmation makes no connection API call');
  await page.locator('[data-settings-tab="interface"]').click();
  await page.locator('[data-setting="composerWidth"]').selectOption('wide');
  await page.setViewportSize({width:1920,height:768});
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await waitForCspCompatibleFunction(page, text => document.querySelector('#b1-prompt')?.value === text, layoutDraft, {timeout:10000});
  assert.equal(await page.locator('#b1-prompt').getAttribute('data-session-id'), draftSession,
    'navigating to settings and back keeps the same chat');
  let composerWidth = await page.locator('.composer-wrap').evaluate(node => node.getBoundingClientRect().width);
  assert(Math.abs(composerWidth-1240)<1, `wide composer respects its 1240px cap, got ${composerWidth}`);
  await page.locator('.desktop-nav [data-page="settings"]').click();
  await page.locator('[data-settings-tab="interface"]').click();
  await page.locator('[data-setting="composerWidth"]').selectOption('full');
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await waitForCspCompatibleFunction(page, text => document.querySelector('#b1-prompt')?.value === text, layoutDraft, {timeout:10000});
  composerWidth = await page.locator('.composer-wrap').evaluate(node => {
    const chat = document.querySelector('#b1-chat').getBoundingClientRect();
    const style = getComputedStyle(document.querySelector('#b1-chat'));
    return {width:node.getBoundingClientRect().width,
      available:chat.width-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)};
  });
  assert(Math.abs(composerWidth.width-composerWidth.available)<1,
    `full composer uses all available width, got ${JSON.stringify(composerWidth)}`);
  await page.locator('.desktop-nav [data-page="settings"]').click();
  await page.locator('[data-settings-tab="interface"]').click();
  await page.locator('[data-setting="composerWidth"]').selectOption('normal');
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await waitForCspCompatibleFunction(page, text => document.querySelector('#b1-prompt')?.value === text, layoutDraft, {timeout:10000});
  composerWidth = await page.locator('.composer-wrap').evaluate(node => node.getBoundingClientRect().width);
  assert(Math.abs(composerWidth-1024)<1, `normal composer respects its 1024px cap, got ${composerWidth}`);

  const prompt = page.locator('#b1-prompt');
  const sendCountBeforeIme = apiActions.filter(action => action === 'send').length;
  await prompt.fill('IME composition');
  const imeDispatch = await prompt.evaluate(el => {
    el.dispatchEvent(new CompositionEvent('compositionstart', {bubbles:true,data:''}));
    const key = new KeyboardEvent('keydown', {key:'Enter',code:'Enter',keyCode:229,which:229,
      isComposing:true,bubbles:true,cancelable:true});
    const notPrevented = el.dispatchEvent(key);
    el.dispatchEvent(new CompositionEvent('compositionend', {bubbles:true,data:''}));
    return {notPrevented,value:el.value};
  });
  assert.equal(imeDispatch.notPrevented, true, 'IME Enter is left to the input method');
  assert.equal(imeDispatch.value, 'IME composition');
  assert.equal(apiActions.filter(action => action === 'send').length, sendCountBeforeIme,
    'Enter during IME composition is not submitted');
  await prompt.fill('Shift+Enter line');
  await prompt.press('Shift+Enter');
  assert.equal(await prompt.inputValue(), 'Shift+Enter line\n', 'Shift+Enter inserts a newline in the normal editor');

  const longCode = Array.from({length:300}, (_,index) => `const item${index} = "${'synthetic-code-'.repeat(3)}";`).join('\n');
  await prompt.fill(longCode);
  const autoSize = await prompt.evaluate(el => ({height:el.getBoundingClientRect().height, value:el.value, viewportHeight:window.innerHeight}));
  assert(autoSize.height > 200 && autoSize.height <= autoSize.viewportHeight*0.6+1,
    `the editor grows to at most 60% of the viewport: ${autoSize.height}px`);
  assert.equal(autoSize.value, longCode, 'hundreds of code lines remain intact in the textarea');
  await prompt.evaluate(el => { el.focus(); el.setSelectionRange(40,64); });
  await page.evaluate(() => document.querySelector('#b1-editor-wrap').click());
  assert.equal(await prompt.evaluate(el => el.classList.contains('editor-no-wrap')), true);
  assert.equal(await prompt.inputValue(), longCode, 'changing wrap mode does not alter editor text');
  const editorSelection = await prompt.evaluate(el => [el.selectionStart,el.selectionEnd]);
  assert.deepEqual(editorSelection, [40,64], 'wrap mode preserves the cursor selection');
  await page.evaluate(() => document.querySelector('#b1-editor-wrap').click());
  await prompt.evaluate(el => el.setSelectionRange(el.value.length,el.value.length));
  await page.keyboard.press('Control+Shift+F');
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-composer')?.classList.contains('is-expanded'));
  await prompt.press('Enter');
  const expandedEnter = await prompt.evaluate(el => ({lines:el.value.split('\n').length,
    tail:el.value.slice(-30),start:el.selectionStart,end:el.selectionEnd,focused:document.activeElement === el,
    expanded:document.querySelector('#b1-composer')?.classList.contains('is-expanded')}));
  assert.equal(expandedEnter.lines, 301, `Enter inserts a line in the expanded editor: ${JSON.stringify(expandedEnter)}`);
  await page.keyboard.press('Escape');
  await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-composer')?.classList.contains('is-expanded'));
  assert.equal((await prompt.inputValue()).startsWith(longCode), true, 'collapsing the editor preserves all entered text');
  await prompt.fill('composer_enter');
  await prompt.press('Enter');
  await page.locator('#b1-send').waitFor({state:'hidden',timeout:10000});
  await page.locator('#b1-stop').waitFor({state:'visible',timeout:10000});
  await waitForCspCompatibleFunction(page, () => Boolean(document.querySelector('#b1-activity-status')?.textContent.trim()), null,{timeout:10000});
  assert.equal(await page.locator('#b1-chat > .chat-header').isVisible(), false,
    'the introductory header collapses as soon as generation begins');
  assert.equal(await page.locator('#b1-core-warning').isVisible(), false,
    'the workspace warning collapses when generation begins');
  assert.equal(await page.locator('#b1-provider').isVisible(), true,
    'a provider-unavailable warning remains visible in the conversation view');
  assert.equal(await page.locator('#b1-status').isVisible(), false,
    'routine turn status is moved out of the top area while the compact activity indicator remains');
  assert.equal(await page.locator('#b1-thought').isVisible(), true,
    'the compact activity indicator stays visible during generation');
  await page.locator('#b1-send').waitFor({state:'visible',timeout:10000});
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-activity-status')?.textContent === 'Ход завершён успешно', null,{timeout:10000});
  assert.equal(await page.locator('#b1-core-warning').isVisible(), false,
    'the workspace warning is hidden once the conversation begins');
  assert.deepEqual((await currentSnapshot(page)).state.permission_policy, permissionsBeforeFirstMessage,
    'hiding the warning changes only presentation and does not modify the permission policy');
  await prompt.fill('composer_ctrl_enter');
  await page.keyboard.press('Control+Shift+F');
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-composer')?.classList.contains('is-expanded'));
  await prompt.press('Enter');
  assert.equal(await prompt.inputValue(), 'composer_ctrl_enter\n');
  await page.keyboard.press('Control+Enter');
  await page.locator('#b1-send').waitFor({state:'hidden',timeout:10000});
  await page.locator('#b1-stop').waitFor({state:'visible',timeout:10000});
  await page.locator('#b1-send').waitFor({state:'visible',timeout:10000});
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-activity-status')?.textContent === 'Ход завершён успешно', null,{timeout:10000});
  assert.equal(await prompt.inputValue(), '', 'Ctrl+Enter submits from the expanded editor without retaining a sent draft');
  await page.keyboard.press('Escape');
  await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-composer')?.classList.contains('is-expanded'));
  await prompt.fill('');

  await page.locator('.topbar [data-action="toggle-right"]').click();
  await waitForCspCompatibleFunction(page, () => !document.querySelector('.desktop-shell').classList.contains('right-collapsed'));
  const axisBefore = await page.evaluate(() => {
    const main=document.querySelector('.desktop-main').getBoundingClientRect();
    const composer=document.querySelector('.composer-wrap').getBoundingClientRect();
    return {mainCenter:(main.left+main.right)/2, composerCenter:(composer.left+composer.right)/2,
      composerWidth:composer.width, overflow:document.documentElement.scrollWidth>window.innerWidth};
  });
  assert(Math.abs(axisBefore.mainCenter-axisBefore.composerCenter)<1, 'chat input centers in the free main area');
  assert.equal(axisBefore.overflow, false);
  await page.setViewportSize({width:1920,height:768});
  await waitForCspCompatibleFunction(page, () => window.innerWidth === 1920);
  const roomyBefore = await page.evaluate(() => {
    const main=document.querySelector('.desktop-main').getBoundingClientRect();
    const composer=document.querySelector('.composer-wrap').getBoundingClientRect();
    return {mainCenter:(main.left+main.right)/2, composerCenter:(composer.left+composer.right)/2,
      composerWidth:composer.width};
  });
  assert(Math.abs(roomyBefore.composerWidth-1024)<1, 'the normal composer uses its configured maximum when space is available');
  const resizePrompt = page.locator('#b1-prompt');
  const resizeDraft = 'Keep focus and selection while the right panel resizes';
  await resizePrompt.fill(resizeDraft);
  await resizePrompt.evaluate(el => { el.focus(); el.setSelectionRange(5,15); });
  const resizeHandle = await page.locator('.right-resize').boundingBox();
  await page.mouse.move(resizeHandle.x+2, resizeHandle.y+20);
  await page.mouse.down();
  await page.mouse.move(resizeHandle.x+12, resizeHandle.y+20, {steps:3});
  await page.mouse.up();
  await waitForCspCompatibleFunction(page, () => document.querySelector('.right-resize')?.getAttribute('aria-valuenow') === '300');
  const resizedInputState = await resizePrompt.evaluate(el => ({focused:document.activeElement === el,
    start:el.selectionStart,end:el.selectionEnd,value:el.value}));
  assert.deepEqual(resizedInputState, {focused:true,start:5,end:15,value:resizeDraft},
    'drag-resizing a panel preserves composer focus, selected text and draft');
  const roomyAfter = await page.evaluate(() => {
    const main=document.querySelector('.desktop-main').getBoundingClientRect();
    const composer=document.querySelector('.composer-wrap').getBoundingClientRect();
    return {mainCenter:(main.left+main.right)/2, composerCenter:(composer.left+composer.right)/2,
      composerWidth:composer.width};
  });
  assert(Math.abs(roomyAfter.composerWidth-roomyBefore.composerWidth)<1, 'panel resizing does not stretch a composer below its cap');
  assert(Math.abs((roomyAfter.mainCenter-roomyBefore.mainCenter)-5)<1, 'narrowing the right panel shifts the free-area center by half the width change');
  assert(Math.abs(roomyAfter.mainCenter-roomyAfter.composerCenter)<1);
  await page.locator('.right-resize').dblclick();
  await waitForCspCompatibleFunction(page, () => document.querySelector('.right-resize')?.getAttribute('aria-valuenow') === '310');
  await page.setViewportSize({width:1366,height:768});
  const leftToggle = page.locator('.topbar [data-action="toggle-left"]');
  await leftToggle.click();
  await waitForCspCompatibleFunction(page, () => document.querySelector('.desktop-shell')?.classList.contains('left-collapsed'));
  assert.equal(await page.locator('#work-panel').isVisible(), true, 'closing navigation does not close the right panel');
  await leftToggle.click();
  await waitForCspCompatibleFunction(page, () => !document.querySelector('.desktop-shell')?.classList.contains('left-collapsed'));
  await createNewChat(page);
  const attachmentPrompt = page.locator('#b1-prompt');
  const attachButton = page.getByRole('button', {name:'Прикрепить файлы'});
  assert.equal(await attachButton.getAttribute('title'), 'Прикрепить файлы');
  assert.equal(await attachButton.locator('svg use').getAttribute('href'), '#i-paperclip');
  assert.equal(await page.locator('#i-paperclip path').count(), 1, 'the control uses a real paperclip glyph');
  assert.equal(await page.locator('#b1-file').getAttribute('aria-label'), 'Выбрать файлы для вложения');
  assert.equal(await page.locator('#b1-file').isVisible(), false, 'the untranslated native file input stays hidden');
  assert.doesNotMatch(await page.locator('#b1-composer').innerText(), /Choose Files|No file chosen/i);
  const fileChooserPromise = page.waitForEvent('filechooser');
  await attachButton.click();
  const fileChooser = await fileChooserPromise;
  assert.equal(fileChooser.isMultiple(), true, 'the Russian-labeled clip button opens a multi-file chooser');
  await fileChooser.setFiles({name:'clip-button.txt',mimeType:'text/plain',buffer:Buffer.from('attached')});
  await page.locator('#b1-files .b1-file-name').getByText('clip-button.txt · 8 Б · путь к файлу', {exact:true}).waitFor();
  const queueRemoveButton = page.getByRole('button', {name:'Убрать «clip-button.txt» из очереди сообщения'});
  assert.equal(await queueRemoveButton.isVisible(), true, 'attachment card has an accessible remove action');
  await queueRemoveButton.click();
  await waitForCspCompatibleFunction(page, () => document.querySelectorAll('#b1-files [data-remove-attachment]').length === 0);
  assert((await currentSnapshot(page)).state.uploaded_files.some(file => file.name === 'clip-button.txt'),
    'removing the card only clears the send queue; the chat attachment remains saved');
  const uploadsBeforePaste = uploadRequests.length;

  await attachmentPrompt.fill('plain paste remains available');
  const plainPaste = await attachmentPrompt.evaluate(el => {
    const transfer = new DataTransfer();
    transfer.setData('text/plain', 'ordinary clipboard text');
    const event = new ClipboardEvent('paste', {clipboardData:transfer,bubbles:true,cancelable:true});
    el.dispatchEvent(event);
    return {prevented:event.defaultPrevented,value:el.value};
  });
  assert.equal(plainPaste.prevented, false, 'ordinary text paste remains with the browser default');
  assert.equal(uploadRequests.length, uploadsBeforePaste, 'text-only paste does not start an upload');

  await attachmentPrompt.fill('leftRIGHT');
  const imagePaste = await attachmentPrompt.evaluate(el => {
    el.focus(); el.setSelectionRange(4, 9);
    const transfer = new DataTransfer();
    transfer.setData('text/plain', '+clipboard');
    transfer.items.add(new File([new Uint8Array([137,80,78,71,13,10,26,10])], 'clipboard.png', {type:'image/png'}));
    const event = new ClipboardEvent('paste', {clipboardData:transfer,bubbles:true,cancelable:true});
    el.dispatchEvent(event);
    return {prevented:event.defaultPrevented,value:el.value};
  });
  assert.deepEqual(imagePaste, {prevented:true,value:'left+clipboard'},
    'pasting an image preserves the clipboard text and replaces only the current selection');
  await page.locator('#b1-files .b1-file-name').getByText('clipboard.png · 8 Б', {exact:false}).waitFor();
  assert.equal(uploadRequests.length, uploadsBeforePaste + 1, 'pasted image is uploaded once into the active chat workspace');
  await page.locator('#b1-files [data-remove-attachment]').click();
  await waitForCspCompatibleFunction(page, () => document.querySelectorAll('#b1-files [data-remove-attachment]').length === 0);
  assert((await currentSnapshot(page)).state.uploaded_files.some(file => file.name === 'clipboard.png'),
    'removing a file from the send queue does not remove its saved chat attachment');

  const dropState = await attachmentPrompt.evaluate(el => {
    const transfer = new DataTransfer();
    transfer.items.add(new File(['drop'], 'dropped.txt', {type:'text/plain'}));
    const over = new DragEvent('dragover', {dataTransfer:transfer,bubbles:true,cancelable:true});
    el.dispatchEvent(over);
    const dragOver = over.defaultPrevented && document.querySelector('#b1-composer').classList.contains('drag-over');
    const drop = new DragEvent('drop', {dataTransfer:transfer,bubbles:true,cancelable:true});
    el.dispatchEvent(drop);
    return {dragOver,prevented:drop.defaultPrevented};
  });
  assert.deepEqual(dropState, {dragOver:true,prevented:true}, 'drag/drop exposes an active target and handles files');
  await page.locator('#b1-files .b1-file-name').getByText('dropped.txt · 4 Б', {exact:false}).waitFor();
  assert.equal(uploadRequests.length, uploadsBeforePaste + 2, 'dropped file is uploaded exactly once');
  await page.locator('#b1-files [data-remove-attachment]').click();
  await waitForCspCompatibleFunction(page, () => document.querySelectorAll('#b1-files [data-remove-attachment]').length === 0);
  assert((await currentSnapshot(page)).state.uploaded_files.some(file => file.name === 'dropped.txt'));

  const uploadsBeforeLimit = uploadRequests.length;
  const tooManyFiles = Array.from({length:21}, (_,index) => ({name:`limit-${index}.txt`,mimeType:'text/plain',buffer:Buffer.alloc(0)}));
  await page.locator('#b1-file').setInputFiles(tooManyFiles);
  await page.locator('#b1-status').getByText('Лимит вложений в сообщении: 20 файлов', {exact:false}).waitFor();
  assert.equal(uploadRequests.length, uploadsBeforeLimit, 'the 20-file limit rejects locally without an API request');

  const mobileDraft = 'Draft remains with an attachment on narrow resize';
  const mobilePrompt = page.locator('#b1-prompt');
  await mobilePrompt.fill(mobileDraft);
  await page.locator('#b1-file').setInputFiles({name:'layout-state.txt',mimeType:'text/plain',buffer:Buffer.from('synthetic attachment')});
  await page.locator('#b1-files [data-remove-attachment]').waitFor({state:'visible',timeout:10000});
  await mobilePrompt.evaluate(el => { el.focus(); el.setSelectionRange(7,18); });
  await page.setViewportSize({width:1000,height:600});
  await waitForCspCompatibleFunction(page, () => document.querySelector('.desktop-shell')?.classList.contains('responsive-overlay'));
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true,
    'opening both saved panels at a constrained width switches to overlays before overflow');
  await page.setViewportSize({width:760,height:600});
  await waitForCspCompatibleFunction(page, () => document.querySelector('.desktop-shell')?.classList.contains('responsive-overlay'));
  const narrowState = await page.evaluate(() => ({focused:document.activeElement === document.querySelector('#b1-prompt'),
    start:document.querySelector('#b1-prompt').selectionStart,end:document.querySelector('#b1-prompt').selectionEnd,
    value:document.querySelector('#b1-prompt').value,
    attachment:document.querySelector('#b1-files .b1-file-name')?.textContent,
    overflow:document.documentElement.scrollWidth>window.innerWidth}));
  assert.deepEqual(narrowState, {focused:true,start:7,end:18,value:mobileDraft,
    attachment:'layout-state.txt · 20 Б · путь к файлу',overflow:false},
    'narrow responsive overlay preserves input focus, selection, draft and staged attachment without overflow');
  assert.equal(await page.locator('.panel-scrim').isVisible(), true);
  assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.desktop-sidebar')).position), 'absolute');
  assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.work-panel')).position), 'absolute');
  await leftToggle.click();
  assert.equal(await page.locator('#work-panel').isVisible(), true, 'the right overlay remains independent when navigation closes');
  await leftToggle.click();
  await page.locator('.panel-scrim').click();
  await waitForCspCompatibleFunction(page, () => document.querySelector('.panel-scrim')?.hidden === true);
  await page.locator('#b1-files [data-remove-attachment]').click();
  await waitForCspCompatibleFunction(page, () => document.querySelectorAll('#b1-files [data-remove-attachment]').length === 0);
  await mobilePrompt.fill('');
  await mobilePrompt.evaluate(el => el.blur());
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true,
    'the narrow live shell has no horizontal overflow');
  await page.screenshot({path:path.join(process.cwd(), 'FIX4_SCREENSHOTS', '023-live-mobile.png'), animations:'disabled'});
  console.log('Fix4 #015 attachments (accessible chooser, text/image paste, drop, saved paths and limits) + #023 navigation/composer/panels: OK');
  await page.unroute('**/api/ready', noModelRoute);
  await page.setViewportSize({width:1366,height:768});
  await waitForCspCompatibleFunction(page, () => !document.querySelector('.desktop-shell')?.classList.contains('responsive-overlay'));
  await leftToggle.click();
  await waitForCspCompatibleFunction(page, () => !document.querySelector('.desktop-shell')?.classList.contains('left-collapsed'));

  // Exercise the previously unwired fixed-module and Arena controls using only
  // the local adapter plus a synthetic Arena response; no provider request is sent.
  const sendsBeforeArenaControls = apiActions.filter(action => action === 'send').length;
  await page.locator('.desktop-nav [data-page="modules"]').click();
  const webModule = page.locator('[data-runtime-module="web"]');
  await webModule.locator('[data-live-module-toggle="web"]').waitFor({timeout:10000});
  await webModule.locator('button[data-live-module-toggle="web"]').click();
  await webModule.getByText('ВЫКЛЮЧЕН', {exact:true}).waitFor({timeout:10000});
  assert(apiActions.includes('modules_set_enabled'), 'module control must call the local Desktop API');
  await webModule.locator('button[data-live-module-toggle="web"]').click();
  await webModule.getByText('ВКЛЮЧЁН', {exact:true}).waitFor({timeout:10000});
  await page.locator('#desktop-models-nav > summary').click();
  await page.locator('.desktop-nav [data-page="cloud"]').click();
  await page.locator('#arena-secret').waitFor({timeout:10000});
  await waitForCspCompatibleFunction(page, () => document.querySelector('#arena-secret')?.disabled === false, null, {timeout:10000});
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
  await waitForCspCompatibleFunction(page, () => document.querySelector('#arena-action-status')?.textContent.includes('подтвердите передачу данных'), null, {timeout:10000});
  assert.equal(arenaCalls.filter(call => call.action === 'arena_configure').length, 0,
    'selecting Arena without consent must not reach even the local configure API');
  await arenaForm.locator('[name="consent_to_external_data"]').check();
  await arenaForm.locator('button[type="submit"]').click();
  await waitForCspCompatibleFunction(page, () => document.querySelector('#arena-config-form [name="enabled"]')?.checked === true, null, {timeout:10000});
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
  await page.locator('#desktop-models-nav > summary').click();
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
  assert.equal(apiActions.filter(action => action === 'send').length, sendsBeforeArenaControls,
    'Arena UI management must not send a model generation request');
  assert.deepEqual(errors, [], 'synthetic Arena/module UI actions must stay on loopback');
  await page.unroute('**/api/b1', arenaRoute);
  console.log('Desktop module controls, explicit Arena consent, key redaction and read-only API check: OK');
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await waitForCspCompatibleFunction(page, () => Boolean(document.querySelector('#b1-new')), null, {timeout:10000});
  const archivedRecentRow = page.locator(`#b1-sessions [data-b1-session-row="${draftSession}"]`);
  await archivedRecentRow.locator('.b1-session-menu > summary').click();
  await archivedRecentRow.locator('[data-history-action="archive"]').click();
  await waitForCspCompatibleFunction(page, id => !document.querySelector(`#b1-sessions [data-b1-session="${id}"]`), draftSession);
  await page.locator('.nav-archive-link').click();
  await page.locator(`#live-history-archive [data-history-action="open"][data-session-id="${draftSession}"]`).waitFor();
  await page.locator(`#live-history-archive [data-history-action="open"][data-session-id="${draftSession}"]`).click();
  await page.locator('#b1-history').getByText('composer_enter', {exact:true}).waitFor();
  await page.locator('#b1-history').getByText('composer_ctrl_enter', {exact:true}).waitFor();
  assert.equal((await page.locator('#b1-history').innerText()).split('synthetic streamed answer').length - 1, 2,
    'opening an archived chat restores both complete assistant turns, not only its preview');
  await page.reload({waitUntil:'domcontentloaded'});
  await page.locator('#b1-prompt').waitFor();
  assert.equal(await page.locator(`#b1-sessions [data-b1-session="${draftSession}"]`).count(), 0,
    'an archived chat stays out of recent chats after reload');
  await page.locator('.nav-archive-link').click();
  await page.locator(`#live-history-archive [data-history-action="open"][data-session-id="${draftSession}"]`).waitFor();
  await page.locator(`#live-history-archive [data-history-action="open"][data-session-id="${draftSession}"]`).click();
  await page.locator('#b1-history').getByText('composer_enter', {exact:true}).waitFor();
  await page.locator('#b1-history').getByText('composer_ctrl_enter', {exact:true}).waitFor();
  await page.locator('.nav-archive-link').click();
  const archivedHistoryEntry = page.locator(`#live-history-archive [data-history-action="unarchive"][data-session-id="${draftSession}"]`);
  await archivedHistoryEntry.waitFor();
  await archivedHistoryEntry.click();
  await page.locator(`#live-history-list [data-history-action="archive"][data-session-id="${draftSession}"]`).waitFor();
  assert.equal(await page.locator(`#live-history-archive [data-session-id="${draftSession}"]`).count(), 0,
    'restoring an archived chat returns it to the regular history list');
  await page.locator('.desktop-nav [data-page="chat"]').click();
  await createNewChat(page);
  assert.equal(await page.locator('#b1-core-warning').isVisible(), true,
    'a newly selected chat restores its own empty-chat warning');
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
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-activity-status')?.textContent === 'Ход завершён успешно', null, {timeout:10000});
  assert.equal((await page.locator('#b1-history').innerText()).split('main_simple').length-1, 1);
  await createNewChat(page);
  await page.locator('#b1-interaction-mode').selectOption('Agent');
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-interaction-mode')?.value === 'Agent'
    && document.querySelector('#b1-interaction-mode')?.disabled === false);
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
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-activity-status')?.textContent === 'Ход завершён успешно', null, {timeout:10000});
  await createNewChat(page);
  await page.locator('#b1-interaction-mode').selectOption('Agent');
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-interaction-mode')?.value === 'Agent'
    && document.querySelector('#b1-interaction-mode')?.disabled === false);
  await page.locator('#b1-prompt').fill('permission_allow');
  await page.locator('#b1-send').click();
  await page.locator('#b1-permission:not([hidden])').waitFor({timeout:10000});
  await page.locator('#b1-allow').click();
  await page.locator('#b1-permission').waitFor({state:'hidden',timeout:10000});
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-activity-status')?.textContent === 'Ход завершён успешно', null, {timeout:10000});
  await page.locator('#b1-sessions button').filter({hasText:'main_simple'}).click();
  await page.locator('#b1-history').getByText('main_simple',{exact:true}).waitFor({timeout:10000});
  assert(!(await page.locator('#b1-history').innerText()).includes('permission'));
  await createNewChat(page);
  await page.locator('#b1-prompt').fill('cancel');
  await page.locator('#b1-send').click();
  await page.getByText('waiting for stop',{exact:false}).waitFor({timeout:10000});
  assert.equal(await page.locator('#b1-stop').isEnabled(), true);
  assert((await activeRequest(page)).active?.request_id, 'stop must be available during an active request');
  await page.reload({waitUntil:'domcontentloaded'});
  await page.getByText('waiting for stop',{exact:false}).waitFor({timeout:10000});
  await page.locator('#b1-stop').click();
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-activity-status')?.textContent === 'Ход остановлен', null, {timeout:10000});
  await releaseProvider(process.env.B1_FAKE_CANCEL_URL);
  await createNewChat(page);
  let dropped = false;
  await page.route('**/api/b1', async route => {
    if (route.request().postDataJSON().action === 'send' && !dropped) {
      dropped=true; await route.fetch(); expectedFailedRequests++; await route.abort('failed');
    } else await route.continue();
  });
  await page.locator('#b1-prompt').fill('main_lost');
  await page.locator('#b1-send').click();
  await page.getByText('Неизвестен результат отправки', {exact:false}).waitFor({timeout:10000});
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-history').textContent.includes('main_lost'), null, {timeout:10000});
  await page.reload({waitUntil:'domcontentloaded'});
  await page.getByText('Неизвестен результат отправки', {exact:false}).waitFor({timeout:10000});
  assert.equal(await page.locator('#b1-status').isVisible(), true,
    'the top status remains available when an uncertain send needs acknowledgement');
  assert.equal((await page.locator('#b1-history').innerText()).split('main_lost').length-1, 1);
  await page.locator('#b1-ack').click();
  await page.unroute('**/api/b1');
  await createNewChat(page);
  await page.locator('#b1-prompt').fill('main_xss');
  const xssStart = apiActions.length;
  await page.locator('#b1-send').click();
  await page.getByText('<img src=x onerror=alert(1)> synthetic',{exact:false}).waitFor({timeout:10000});
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-activity-status')?.textContent === 'Ход завершён успешно', null, {timeout:10000});
  assert.equal(await page.locator('#b1-history img').count(), 0);
  assert.equal(apiActions.slice(xssStart).filter(action => action === 'snapshot').length, 0, 'normal turn must not request a full snapshot');
  await createNewChat(page);
  await page.locator('#b1-prompt').fill('main_overflow');
  await page.locator('#b1-send').click();
  await page.getByText('overflow finished',{exact:false}).waitFor({timeout:10000});
  await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-activity-status')?.textContent === 'Ход завершён успешно', null, {timeout:10000});
  assert.equal((await page.locator('#b1-history').innerText()).split('main_overflow').length-1, 1);
  await page.locator('.desktop-nav [data-page="settings"]').click();
  await page.locator('[data-settings-tab="interface"]').click();
  await page.locator('[data-setting="language"]').selectOption('en');
  await page.waitForFunction(() => document.documentElement.lang === 'en'
    && document.querySelector('.desktop-nav [data-page="chat"] span')?.textContent.trim() === 'Chat');
  assert((await page.locator('#content').innerText()).includes('Interface language'));
  await assertNoCyrillicUi(page, 'English settings');
  const modelsNav = page.locator('#desktop-models-nav');
  if (!(await modelsNav.evaluate(element => element.open))) await modelsNav.locator('summary').click();
  await page.locator('.desktop-nav [data-page="local"]').click();
  await page.getByRole('heading', {name:'Local models'}).waitFor({timeout:10000});
  assert((await page.locator('#content').innerText()).includes('Context (tokens)'));
  await assertNoCyrillicUi(page, 'English local-models page');
  await page.locator('.desktop-nav [data-page="modules"]').click();
  await page.getByRole('heading', {name:'Tools and skills catalog'}).waitFor({timeout:10000});
  assert((await page.locator('#content').innerText()).includes('English-Russian technical dictionary'));
  await assertNoCyrillicUi(page, 'English modules page');
  await page.locator('.desktop-nav [data-page="diagnostics"]').click();
  await page.getByRole('heading', {name:'Web search'}).waitFor({timeout:10000});
  await assertNoCyrillicUi(page, 'English diagnostics page');
  const moreNav = page.locator('#desktop-nav-more');
  if (!(await moreNav.evaluate(element => element.open))) await moreNav.locator('summary').click();
  await page.locator('.desktop-nav [data-page="memory"]').click();
  await page.getByRole('heading', {name:'Memory & context'}).waitFor({timeout:10000});
  await assertNoCyrillicUi(page, 'English memory page');
  if (!(await moreNav.evaluate(element => element.open))) await moreNav.locator('summary').click();
  await page.locator('.desktop-nav [data-page="cost"]').click();
  await page.getByRole('heading', {name:'Usage and costs'}).waitFor({timeout:10000});
  assert((await page.locator('#content').innerText()).includes('Responses with usage data'));
  await assertNoCyrillicUi(page, 'English cost page');
  await page.reload({waitUntil:'domcontentloaded'});
  await page.locator('.desktop-nav [data-page="settings"]').click();
  await page.locator('[data-settings-tab="interface"]').click();
  assert.equal(await page.locator('[data-setting="language"]').inputValue(), 'en',
    'English preference persists across Desktop reload');
  await page.locator('[data-setting="language"]').selectOption('ru');
  await page.waitForFunction(() => document.documentElement.lang === 'ru'
    && document.querySelector('.desktop-nav [data-page="chat"] span')?.textContent.trim() === 'Чат');
  assert.deepEqual(errors, []);
  browserDiagnostics.assertClean('B1 Desktop browser scenario');
  await browser.close();
  console.log('Approved Desktop: chat, history, stream, permission, reload, stop and lost response: OK');
})().catch(e => {console.error(e); process.exit(1);});
