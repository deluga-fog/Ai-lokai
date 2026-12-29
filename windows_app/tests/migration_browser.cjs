const assert = require('node:assert/strict');
const { attachBrowserDiagnostics, waitForCspCompatibleFunction } = require('./browser_diagnostics.cjs');
const { chromium } = require('playwright-core');
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/mV0AAAAASUVORK5CYII=', 'base64');
(async () => {
 const context = await chromium.launchPersistentContext(process.env.B21_PROFILE, {
  executablePath: process.env.CHROMIUM_PATH, args:['--no-sandbox'], headless:true, viewport:{width:1600,height:1000},
 });
 try {
  const page = context.pages()[0] || await context.newPage();
  const browserDiagnostics = attachBrowserDiagnostics(page, 'migration e2e');
  const assertNoBrowserErrors = stage => browserDiagnostics.assertClean(stage);
  await page.addInitScript(() => {
   window.__voiceTrackStops = 0;
   window.__openChatWorkspaceCalls = [];
   window.pywebview = {api:{open_chat_workspace:async sessionId => {
    window.__openChatWorkspaceCalls.push(sessionId);
    return {ok:true,message:'Synthetic Explorer open completed.'};
   }}};
   window.__clipboardWrites = [];
   window.__clipboardFallbackCopies = [];
   window.__clipboardWriteFails = false;
   Object.defineProperty(navigator, 'clipboard', {configurable:true,value:{writeText:async text => {
    if (window.__clipboardWriteFails) throw new Error('Synthetic clipboard permission denied');
    window.__clipboardWrites.push(String(text));
   }}});
   document.execCommand = command => {
    if (command !== 'copy') return false;
    const focused = document.activeElement;
    window.__clipboardFallbackCopies.push(focused?.value || window.getSelection()?.toString() || '');
    return true;
   };
   const samples = new Int16Array(1600), bytes = new ArrayBuffer(44 + samples.byteLength), view = new DataView(bytes);
   const write = (offset, text) => { for (let i=0;i<text.length;i++) view.setUint8(offset+i,text.charCodeAt(i)); };
   write(0,'RIFF'); view.setUint32(4,36+samples.byteLength,true); write(8,'WAVE'); write(12,'fmt ');
   view.setUint32(16,16,true); view.setUint16(20,1,true); view.setUint16(22,1,true); view.setUint32(24,16000,true);
   view.setUint32(28,32000,true); view.setUint16(32,2,true); view.setUint16(34,16,true); write(36,'data');
   view.setUint32(40,samples.byteLength,true); new Uint8Array(bytes,44).set(new Uint8Array(samples.buffer));
   window.__voicePermissionDenied = false;
   Object.defineProperty(navigator,'mediaDevices',{configurable:true,value:{getUserMedia:async()=>{
    if(window.__voicePermissionDenied) throw new DOMException('Synthetic microphone permission denied','NotAllowedError');
    return {getTracks:()=>[{stop:()=>window.__voiceTrackStops++}]};
   }}});
   class SyntheticRecorder {
    static isTypeSupported(){return false;}
    constructor(){this.state='inactive';this.mimeType='audio/wav';this.ondataavailable=null;this.onstop=null;}
    start(){this.state='recording';}
    stop(){this.state='inactive';queueMicrotask(()=>{this.ondataavailable?.({data:new Blob([bytes],{type:'audio/wav'})});this.onstop?.();});}
   }
   Object.defineProperty(window,'MediaRecorder',{configurable:true,value:SyntheticRecorder});
  });
  await page.goto('http://127.0.0.1:18765/desktop/', {waitUntil:'load'});
  await page.waitForTimeout(100);
  assertNoBrowserErrors('initial Desktop load');
  await page.locator('#b1-provider').getByText('synthetic-b2-model', {exact:false}).waitFor();
  await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-send').disabled);
  if (process.env.B21_PHASE === 'first') {
   const shellSelection = await page.evaluate(() => {
    const style = selector => { const node = document.querySelector(selector); return node && getComputedStyle(node).userSelect; };
    const navButton = document.querySelector('.desktop-nav button');
    return {body:style('body'),brand:style('.brand'),navigation:style('.desktop-nav'),button:style('.desktop-nav button'),
     message:style('#b1-history .message-text'),prompt:style('#b1-prompt'),buttonTabIndex:navButton?.tabIndex};
   });
   assert.notEqual(shellSelection.body, 'none', 'selection must not be disabled globally');
   assert.equal(shellSelection.brand, 'none', 'logo/brand text is not selectable');
   assert.equal(shellSelection.navigation, 'none', 'navigation labels are not selectable');
   assert.equal(shellSelection.button, 'none', 'button labels are not selectable');
   assert.equal(shellSelection.message, 'text', 'chat message text remains selectable');
   assert.equal(shellSelection.prompt, 'text', 'composer fields remain selectable');
   assert.ok(shellSelection.buttonTabIndex >= 0, 'unselectable navigation buttons remain keyboard-focusable');
   const message = page.locator('#b1-history .message-text').first();
   await message.waitFor();
   await message.selectText();
   const selectedMessage = await page.evaluate(() => window.getSelection()?.toString() || '');
   assert.ok(selectedMessage.trim(), 'real user selection of message text must remain available');
   await page.evaluate(() => {
    window.__selectabilityCopyObserved = false;
    document.addEventListener('copy', () => { window.__selectabilityCopyObserved = true; }, {once:true});
   });
   await page.keyboard.press('Control+C');
   await waitForCspCompatibleFunction(page, () => window.__selectabilityCopyObserved);
   await page.evaluate(() => window.getSelection()?.removeAllRanges());
   await page.locator('.brand').selectText();
   assert.equal(await page.evaluate(() => window.getSelection()?.toString() || ''), '',
    'attempting to select the logo must not select its label');
   await page.evaluate(() => window.getSelection()?.removeAllRanges());
  }
  const api = (action, fields={}) => page.evaluate(async ({action,fields}) => {
   const csrf = document.querySelector('meta[name=b1-csrf]').content;
   const res = await fetch('/api/b1',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({action,...fields})});
   const data = await res.json(); if (!res.ok || !data.ok) throw new Error(JSON.stringify(data)); return data;
  }, {action,fields});
  const observedApiActions = [];
  page.on('request', request => {
   if (request.url().endsWith('/api/b1') && request.method() === 'POST') {
    try { observedApiActions.push(request.postDataJSON().action); } catch (_) { /* non-JSON request */ }
   }
  });
  const nav = async name => {
   const disclosure = ['local','cloud'].includes(name) ? '#desktop-models-nav'
    : ['memory','voice','cost','blender'].includes(name) ? '#desktop-nav-more' : '';
   if (disclosure) {
    const group = page.locator(disclosure);
    if (!await group.evaluate(node => node.open)) await group.locator('summary').click();
   }
   const link = name === 'history' ? page.locator('.nav-archive-link')
    : page.locator(`.desktop-nav [data-page=${name}]`);
   await link.click();
   if (disclosure && await page.locator(disclosure).evaluate(node => node.open))
    await page.locator(`${disclosure} > summary`).click();
  };
  const history = async () => { await nav('history'); await page.locator('#live-history-list .history-entry').first().waitFor(); };
  const open = async id => {
   await page.locator(`[data-history-action=open][data-session-id="${id}"]`).click();
   await page.locator('#b1-prompt').waitFor();
   await waitForCspCompatibleFunction(page, id => document.querySelector('#b1-sessions [aria-current=true]')?.dataset.b1Session === id, id);
  };
  const rename = async (id, title) => {
   page.once('dialog', d => d.accept(title));
   await page.locator(`[data-history-action=rename][data-session-id="${id}"]`).click();
   await page.locator('.history-entry h3').getByText(title, {exact:true}).waitFor();
  };
  const send = async (text, expected='stream synthetic response') => {
   await page.locator('#b1-prompt').fill(text);
   await page.locator('#b1-composer button[type=submit]').click();
   await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-send').disabled);
   await page.getByText(expected, {exact:false}).last().waitFor();
  };
  if (process.env.B21_PHASE === 'first') {
   const migrated = await api('snapshot');
   const defaultRightPanel = await page.evaluate(() => ({
    collapsed:document.querySelector('.desktop-shell')?.classList.contains('right-collapsed'),
    width:getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim(),
    panelDisplay:getComputedStyle(document.querySelector('#work-panel')).display,
    expanded:document.querySelector('.topbar [data-action=toggle-right]')?.getAttribute('aria-expanded'),
   }));
   assert.deepEqual(defaultRightPanel, {collapsed:true,width:'0px',panelDisplay:'none',expanded:'false'},
    'the live technical panel is closed by default and consumes no layout width');
   assert.equal(migrated.state.interaction_mode, 'Chat');
   assert.equal(migrated.state.agent_migration?.delegation_reviewer, 'owner-cancelled');
   await page.locator('#b1-migration-note').waitFor({state:'visible'});
   const splitMessageLayout = await page.evaluate(() => {
    const user = document.querySelector('#b1-history > .message.user');
    const assistant = document.querySelector('#b1-history > .message.assistant');
    if (!user || !assistant) return null;
    return {
     userAlignment:getComputedStyle(user).justifyContent,
     userBubble:getComputedStyle(user.querySelector('.message-text')).backgroundColor,
     assistantSurface:getComputedStyle(assistant.querySelector('.message-text')).backgroundColor,
     userLabel:user.getAttribute('aria-label'), assistantLabel:assistant.getAttribute('aria-label'),
    };
   });
   assert.ok(splitMessageLayout, 'migrated conversation should render both message roles');
   assert.equal(splitMessageLayout.userAlignment, 'flex-end', 'user turns align to the right');
   assert.notEqual(splitMessageLayout.userBubble, splitMessageLayout.assistantSurface,
    'user bubble is visually distinct from the plain assistant answer');
   assert.equal(splitMessageLayout.userLabel, 'Сообщение пользователя');
   assert.equal(splitMessageLayout.assistantLabel, 'Ответ AI-lokai');
   const legacyDetails = page.locator('#b1-history .b1-message-details');
   await legacyDetails.getByText('Архивный результат Reviewer · миграция отменена', {exact:true}).waitFor();
   await legacyDetails.getByText('Архивный вызов субагента', {exact:false}).waitFor();
   await legacyDetails.getByText('Остановлено', {exact:false}).waitFor();
   const archivedCall = legacyDetails.locator('details.b1-activity-tool').filter({hasText:'Архивный вызов субагента'});
   await archivedCall.locator('summary').click();
   assert.equal(await archivedCall.evaluate(node => node.open), true);
   const archivedText = await archivedCall.locator('pre.b1-live-pre').textContent();
   assert.match(archivedText, /ИСТОРИЧЕСКИЙ РЕЗУЛЬТАТ \(не возобновляется\)/);
   assert.match(archivedText, /Legacy task <img src=x onerror=alert\(1\)>/);
   assert.match(archivedText, /Historical child result <svg onload=alert\(1\)>/);
   assert.equal(await page.locator('#b1-history img').count(), 0, 'legacy trace text must not create HTML');
   assert.equal(await page.locator('.desktop-nav [data-page=translator]').count(), 0,
                'the separate LLM translator is not a Desktop section');
   const defaultCapabilities = await api('capabilities');
   assert.equal(defaultCapabilities.tools.length, 0, 'migrated legacy history must default to Chat');
   assert.equal(defaultCapabilities.tools.includes('run_agent'), false);
   const dictionaryStatus = await api('dictionary_status');
   assert.equal(dictionaryStatus.dictionary.installed, false);
   assert.equal(dictionaryStatus.dictionary.enabled, false);
   await nav('modules');
   await page.locator('[data-module-component=coding]').waitFor();
   await page.locator('[data-module-component=blender]').waitFor();
   await page.locator('.dictionary-card .dictionary-badge').getByText('НЕ УСТАНОВЛЕН', {exact:true}).waitFor();
   const uninstalledContextMenu = await page.evaluate(() => {
    const target = document.querySelector('#live-modules-manager .dictionary-card p');
    const selection = window.getSelection();
    const range = document.createRange(); range.selectNodeContents(target);
    selection.removeAllRanges(); selection.addRange(range);
    const event = new MouseEvent('contextmenu', {bubbles:true, cancelable:true, clientX:20, clientY:20});
    const defaultAllowed = target.dispatchEvent(event);
    const menuCreated = Boolean(document.querySelector('.dictionary-context-menu'));
    selection.removeAllRanges(); return {defaultAllowed, menuCreated};
   });
   assert.equal(uninstalledContextMenu.defaultAllowed, true, 'without the optional module, the normal context menu must remain available');
   assert.equal(uninstalledContextMenu.menuCreated, false, 'an uninstalled dictionary must not expose its context action');
   const dictionaryLookups = [], dictionaryMutations = [];
   const dictionaryFixture = {installed:false,enabled:false,reason:'not_installed'};
   const dictionaryStatusFixture = () => {
    const installed = dictionaryFixture.installed && dictionaryFixture.reason === 'ok';
    return {id:'english_russian_dictionary',name:'Англо-русский технический словарь',
     installed,enabled:installed && dictionaryFixture.enabled,available:installed && dictionaryFixture.enabled,
     entry_count:installed ? 80 : null,license:'MIT',attribution:'vzakaznikov · MIT',
     source_url:'https://github.com/vzakaznikov/english-russian-dictionary-for-programmers',
     upstream_commit:'cfc90b26428a735ce616abf189a505cf077e14db',integrity:'synthetic pinned fixture',
     reason:dictionaryFixture.reason,lookup_network:false,lookup_uses_llm:false,
     lookup_writes_chat:false,scope:'application_data_only'};
   };
   const dictionaryRoute = async route => {
    const request = route.request().postDataJSON();
    if (request.action === 'dictionary_status') {
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,dictionary:dictionaryStatusFixture()}});
     return;
    }
    if (request.action === 'dictionary_install') {
     dictionaryMutations.push({...request});
     dictionaryFixture.installed = true; dictionaryFixture.enabled = false; dictionaryFixture.reason = 'ok';
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,dictionary:dictionaryStatusFixture(),
      user_data_touched:false,chats_touched:false,network_used_for_install:true,lookup_network:false}});
     return;
    }
    if (request.action === 'dictionary_set_enabled') {
     dictionaryMutations.push({...request});
     dictionaryFixture.enabled = request.enabled === true;
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,dictionary:dictionaryStatusFixture(),
      user_data_touched:false,chats_touched:false}});
     return;
    }
    if (request.action === 'dictionary_uninstall') {
     dictionaryMutations.push({...request});
     dictionaryFixture.installed = false; dictionaryFixture.enabled = false; dictionaryFixture.reason = 'not_installed';
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,dictionary:dictionaryStatusFixture(),
      user_data_touched:false,chats_touched:false}});
     return;
    }
    if (request.action === 'dictionary_lookup') {
     dictionaryLookups.push(request.query);
     assert.ok(dictionaryFixture.installed && dictionaryFixture.enabled,
      'the UI only requests lookup while the optional dictionary is enabled');
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,result:{
      query:request.query,normalized_query:'thread pool',exact:true,
      matches:[{term:'thread pool',translations:['группа потоков']}],copy_text:'thread pool — группа потоков',
      attribution:'vzakaznikov · MIT; AI-lokai additions · MIT',message:'Точное совпадение',
      offline:true,network_used:false,llm_used:false,chat_written:false,
     }}});
     return;
    }
    await route.continue();
   };
   await page.route('**/api/b1', dictionaryRoute);
   const dictionaryHistoryBefore = await api('snapshot');
   const dictionaryInstallButton = page.locator('[data-dictionary-action=install]');
   await dictionaryInstallButton.waitFor();
   assert.equal(await dictionaryInstallButton.isDisabled(), true,
    'installation is blocked until the user checks the explicit network-consent box');
   assert.equal(dictionaryMutations.length, 0, 'opening the manager must not trigger installation or downloads');
   await page.locator('[data-dictionary-consent]').check();
   await page.locator('[data-dictionary-action=install]').waitFor({state:'attached'});
   assert.equal(await page.locator('[data-dictionary-action=install]').isEnabled(), true);
   const installResponse = page.waitForResponse(response => response.url().endsWith('/api/b1')
    && response.request().postDataJSON().action === 'dictionary_install');
   await page.locator('[data-dictionary-action=install]').click();
   const installResult = await (await installResponse).json();
   assert.equal(installResult.ok, true);
   assert.equal(installResult.network_used_for_install, true);
   assert.equal(installResult.lookup_network, false);
   assert.equal(installResult.user_data_touched, false);
   assert.equal(installResult.chats_touched, false);
   assert.deepEqual(dictionaryMutations[0], {action:'dictionary_install',confirmed:true,restore:false});
   await page.locator('.dictionary-card .dictionary-badge').getByText('ВЫКЛЮЧЕН', {exact:true}).waitFor();
   assert.equal(await page.locator('[data-dictionary-enabled]').isChecked(), false,
    'a successful installation is not silently enabled');
   await nav('chat');
   const dictionaryPrompt = page.locator('#b1-prompt');
   await dictionaryPrompt.fill('threadPool');
   await dictionaryPrompt.evaluate(node => { node.focus(); node.setSelectionRange(0,node.value.length); });
   const disabledContextMenu = await page.evaluate(() => {
    const target = document.querySelector('#b1-prompt');
    target.focus(); target.setSelectionRange(0,target.value.length);
    const defaultAllowed = target.dispatchEvent(new MouseEvent('contextmenu', {bubbles:true,cancelable:true,clientX:24,clientY:24}));
    return {defaultAllowed,menuCreated:Boolean(document.querySelector('.dictionary-context-menu'))};
   });
   assert.deepEqual(disabledContextMenu,{defaultAllowed:true,menuCreated:false},
    'an installed but disabled dictionary leaves the normal context menu available');
   await nav('modules');
   const enableResponse = page.waitForResponse(response => response.url().endsWith('/api/b1')
    && response.request().postDataJSON().action === 'dictionary_set_enabled');
   await page.locator('[data-dictionary-enabled]').check();
   const enableResult = await (await enableResponse).json();
   assert.equal(enableResult.ok, true);
   assert.equal(enableResult.user_data_touched, false);
   assert.equal(enableResult.chats_touched, false);
   await page.locator('.dictionary-card .dictionary-badge').getByText('ВКЛЮЧЁН', {exact:true}).waitFor();
   assert.deepEqual(dictionaryMutations[1], {action:'dictionary_set_enabled',enabled:true});
   await nav('chat');
   const dictionaryBefore = await api('snapshot');
   const dictionaryActionStart = observedApiActions.length;
   await dictionaryPrompt.fill('threadPool');
   await dictionaryPrompt.evaluate(node => { node.focus(); node.setSelectionRange(0,node.value.length); });
   await dictionaryPrompt.dispatchEvent('contextmenu', {bubbles:true,cancelable:true,clientX:24,clientY:24});
   await page.locator('.dictionary-context-menu [data-dictionary-lookup]').click();
   const dictionaryDialog = page.locator('.dictionary-result-dialog');
   await dictionaryDialog.getByText('Точное совпадение', {exact:true}).waitFor();
   await dictionaryDialog.locator('.dictionary-result-text').getByText('thread pool — группа потоков', {exact:true}).waitFor();
   assert.deepEqual(dictionaryLookups, ['threadPool'], 'search sends only the selected phrase to the local dictionary action');
   await dictionaryDialog.getByRole('button', {name:'Копировать результат',exact:true}).click();
   await dictionaryDialog.getByText('Результат скопирован.', {exact:true}).waitFor();
   assert.deepEqual(await page.evaluate(() => window.__clipboardWrites), ['thread pool — группа потоков']);
   await page.evaluate(() => { window.__clipboardWriteFails = true; });
   await dictionaryDialog.getByRole('button', {name:'Копировать результат',exact:true}).click();
   await dictionaryDialog.getByText('Результат скопирован.', {exact:true}).waitFor();
   assert.deepEqual(await page.evaluate(() => window.__clipboardFallbackCopies), ['thread pool — группа потоков']);
   await page.evaluate(() => { window.__clipboardWriteFails = false; window.__clipboardWrites = []; window.__clipboardFallbackCopies = []; });
   const dictionaryAfter = await api('snapshot');
   const messageTurns = messages => messages.map(message => [message.role, message.content]);
   assert.deepEqual(messageTurns(dictionaryAfter.state.messages), messageTurns(dictionaryBefore.state.messages),
    'dictionary lookup does not append to or alter chat turns');
   assert.ok(!JSON.stringify(dictionaryAfter.state.messages).includes('threadPool'),
    'the dictionary query is not written into the stored conversation');
   assert.equal(observedApiActions.slice(dictionaryActionStart).filter(action => action === 'send').length, 0,
    'dictionary lookup does not start an LLM/chat request');
   await dictionaryDialog.getByRole('button', {name:'Закрыть',exact:true}).click();
   await dictionaryPrompt.fill('');
   await nav('modules');
   const disableResponse = page.waitForResponse(response => response.url().endsWith('/api/b1')
    && response.request().postDataJSON().action === 'dictionary_set_enabled');
   await page.locator('[data-dictionary-enabled]').uncheck();
   const disableResult = await (await disableResponse).json();
   assert.equal(disableResult.ok, true);
   await page.locator('.dictionary-card .dictionary-badge').getByText('ВЫКЛЮЧЕН', {exact:true}).waitFor();
   assert.deepEqual(dictionaryMutations[2], {action:'dictionary_set_enabled',enabled:false});
   dictionaryFixture.installed = false; dictionaryFixture.enabled = false; dictionaryFixture.reason = 'invalid_manifest';
   await nav('chat'); await nav('modules');
   await page.locator('.dictionary-card .dictionary-state').getByText('Манифест или контрольная сумма не прошли проверку.', {exact:true}).waitFor();
   await page.locator('[data-dictionary-consent]').check();
   const restoreResponse = page.waitForResponse(response => response.url().endsWith('/api/b1')
    && response.request().postDataJSON().action === 'dictionary_install');
   await page.locator('[data-dictionary-action=restore]').click();
   const restoreResult = await (await restoreResponse).json();
   assert.equal(restoreResult.ok, true);
   assert.equal(restoreResult.user_data_touched, false);
   assert.equal(restoreResult.chats_touched, false);
   assert.deepEqual(dictionaryMutations[3], {action:'dictionary_install',confirmed:true,restore:true});
   await page.locator('.dictionary-card .dictionary-badge').getByText('ВЫКЛЮЧЕН', {exact:true}).waitFor();
   let uninstallPrompt = '';
   page.once('dialog', dialog => { uninstallPrompt = dialog.message(); void dialog.dismiss(); });
   await page.locator('[data-dictionary-action=uninstall]').click();
   assert.match(uninstallPrompt, /Удалить только файлы словарного модуля/);
   assert.equal(dictionaryMutations.length, 4, 'dismissing uninstall confirmation must not call the API');
   const uninstallResponse = page.waitForResponse(response => response.url().endsWith('/api/b1')
    && response.request().postDataJSON().action === 'dictionary_uninstall');
   page.once('dialog', dialog => { uninstallPrompt = dialog.message(); void dialog.accept(); });
   await page.locator('[data-dictionary-action=uninstall]').click();
   const uninstallResult = await (await uninstallResponse).json();
   assert.equal(uninstallResult.ok, true);
   assert.equal(uninstallResult.user_data_touched, false);
   assert.equal(uninstallResult.chats_touched, false);
   assert.deepEqual(dictionaryMutations[4], {action:'dictionary_uninstall',confirmed:true});
   await page.locator('.dictionary-card .dictionary-badge').getByText('НЕ УСТАНОВЛЕН', {exact:true}).waitFor();
   assert.match(uninstallPrompt, /История чатов и рабочие папки не удаляются/);
   const dictionaryHistoryAfter = await api('snapshot');
   assert.deepEqual(messageTurns(dictionaryHistoryAfter.state.messages), messageTurns(dictionaryHistoryBefore.state.messages),
    'install, enable, lookup, disable, restore and uninstall leave chat history intact');
   assert.equal(dictionaryFixture.reason, 'not_installed');
   await page.unroute('**/api/b1', dictionaryRoute);
   if (process.env.B21_DICTIONARY_ONLY === '1') {
    assertNoBrowserErrors('dictionary lifecycle');
    console.log('Dictionary browser lifecycle: consented install, disabled-by-default, enable/disable, offline lookup/copy, verified restore, confirmed uninstall and preservation: OK');
    return;
   }
   await nav('chat');
   const panelSnapshot = await api('snapshot');
   const panelSessionId = panelSnapshot.state.session_id;
   const expectedWorkspacePath = panelSnapshot.state.workspace_dir;
   assert.ok(expectedWorkspacePath, 'the synthetic current chat has a workspace path');
   await page.locator('.topbar [data-action=toggle-right]').click();
   const panel = page.locator('#work-panel');
   await panel.waitFor({state:'visible'});
   assert.deepEqual(await panel.locator('.panel-tabs [data-tab]').evaluateAll(nodes => nodes.map(node => node.dataset.tab)),
    ['context','files','resources','logs'], 'the live panel includes overview, files, statistics and chat logs');
   await panel.locator('.panel-tabs [data-tab=logs]').click();
   await panel.locator('.chat-logs').waitFor();
   assert.equal(await panel.locator('.panel-tabs [data-tab=logs]').getAttribute('aria-selected'), 'true');
   await panel.locator('.panel-tabs [data-tab=context]').click();
   const pathNode = page.locator('#live-chat-workspace-path');
   await pathNode.waitFor();
   assert.equal(await pathNode.textContent(), expectedWorkspacePath, 'the complete path is present, not shortened');
   const selectedWorkspacePath = await page.evaluate(() => {
    const node = document.querySelector('#live-chat-workspace-path');
    if (!node?.isConnected) return null;
    const range = document.createRange(); range.selectNodeContents(node);
    const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    return selection.toString();
   });
   assert.equal(selectedWorkspacePath, expectedWorkspacePath, 'the full path remains selectable');
   await page.evaluate(() => window.getSelection()?.removeAllRanges());
   await page.locator('#live-chat-open-folder').click();
   await page.locator('#live-chat-path-status').getByText('Synthetic Explorer open completed.', {exact:true}).waitFor();
   assert.deepEqual(await page.evaluate(() => window.__openChatWorkspaceCalls), [panelSessionId],
    'opening a chat folder is scoped to the current session ID');
   await page.locator('#live-chat-copy-path').click();
   await page.locator('#live-chat-path-status').getByText('Полный путь скопирован.', {exact:true}).waitFor();
   assert.deepEqual(await page.evaluate(() => window.__clipboardWrites), [expectedWorkspacePath]);
   await page.evaluate(() => { window.__clipboardWriteFails = true; });
   await page.locator('#live-chat-copy-path').click();
   await page.locator('#live-chat-path-status').getByText('Полный путь скопирован.', {exact:true}).waitFor();
   assert.deepEqual(await page.evaluate(() => window.__clipboardFallbackCopies), [expectedWorkspacePath],
    'the legacy clipboard fallback also copies the complete path');
   await page.locator('.panel-tabs [data-tab=resources]').click();
   await panel.getByRole('heading', {name:'Последний ответ',exact:true}).waitFor();
   await panel.getByRole('heading', {name:'Текущий чат',exact:true}).waitFor();
   await panel.locator('.panel-row').getByText('Промпт-токены · сумма', {exact:true}).waitFor();
   await panel.locator('.panel-row').getByText('Ответов', {exact:true}).waitFor();
   await panel.locator('.panel-row').getByText('Последняя скорость', {exact:true}).waitFor();
   const panelStats = await panel.innerText();
   assert.ok(panelStats.includes('Не передано') || panelStats.includes('Не сообщён'),
    'missing provider usage/context stays explicitly unknown instead of being displayed as zero');
   const quickResources = await panel.locator('.chat-quick-metrics').innerText();
   assert.ok(quickResources.includes('Ресурсы пока не переданы.'),
    'the compact panel explains an absent hardware sample once rather than listing fake zeros');
   assert.doesNotMatch(quickResources, /0\.0\s*(?:ГБ|%)/);
   const resourceDetails = panel.locator('.chat-resource-details');
   assert.equal(await resourceDetails.evaluate(node => node.open), false,
    'detailed hardware metrics stay collapsed until requested');
   await resourceDetails.locator('summary').click();
   assert.equal(await resourceDetails.evaluate(node => node.open), true);
   assert.ok((await resourceDetails.innerText()).includes('отсутствующие значения не считаются нулевыми'));
   await panel.locator('.panel-tabs [data-tab=context]').click();
   await page.locator('.topbar [data-action=toggle-right]').click();
   await waitForCspCompatibleFunction(page, () => document.querySelector('.desktop-shell')?.classList.contains('right-collapsed')
    && getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim() === '0px');
   // Prepare two real chat records so the live task tray can be checked while
   // the user views a different chat, not only when navigating to another page.
   const taskSourceSession = (await api('snapshot')).state.session_id;
   const taskOtherSession = (await api('create_history')).state.session_id;
   await api('select', {session_id:taskSourceSession});
   // Contract fixture through the actual Desktop snapshot renderer: no provider
   // reasoning text, accurate terminal states, success-only grouping, and credential redaction.
   let activityFixtureMode = 'marker-only';
   let reasoningEventSent = false;
   const taskStopRequests = [];
   await page.route('**/api/b1', async route => {
    const request = route.request().postDataJSON();
    if (request.action === 'stop') {
     taskStopRequests.push(request.request_id);
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,request_id:request.request_id}});
     return;
    }
    if (request.action === 'events') {
     const after = Number(request.after) || 0;
     if (activityFixtureMode === 'complete') {
      const sequence = after + 1;
      await route.fulfill({json:{api_version:'1.0-experimental',ok:true,cursor:sequence,events:[{
       sequence,type:'turn_done',session_id:taskSourceSession,request_id:'synthetic-activity-fixture',
       history_recovery:false,status:'completed',finish_reason:'stop',
       reasoning:reasoningEventSent ? 'provider returned this exact synthetic reasoning' : '',
       turn_messages:[{role:'user',content:'background task request'},
        {role:'assistant',content:'background task completed output'}],
      }]}});
      return;
     }
     if (activityFixtureMode === 'reasoning' && !reasoningEventSent) {
      reasoningEventSent = true;
      const sequence = after + 1;
      await route.fulfill({json:{api_version:'1.0-experimental',ok:true,cursor:sequence,events:[{
       sequence,type:'reasoning_delta',session_id:taskSourceSession,request_id:'synthetic-activity-fixture',
       text:'provider returned this exact synthetic reasoning',
      }]}});
      return;
     }
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,cursor:after,events:[]}});
     return;
    }
    if (request.action !== 'snapshot') { await route.continue(); return; }
    const response = await route.fetch();
    const data = await response.json();
    data.active = {
     session_id:taskSourceSession, request_id:'synthetic-activity-fixture', answer:'streamed synthetic answer',
     reasoning:'', reasoning_available:activityFixtureMode === 'marker-only',
     elapsed_seconds:2.5, model_error:'', interrupted:false,
     tools:[
      {id:'write-a',name:'write_file',status:'done',activity_segment:0,elapsed:0.02,
       args:{path:'one.txt',content:'"api_key":"SYNTHETIC-ARG-SECRET"'},
       fileChanges:[{action:'create',path:'one.txt',content:'client_secret = SYNTHETIC-FILE-SECRET'}],
       result:'Authorization: Bearer SYNTHETIC-BEARER-SECRET'},
      {id:'write-b',name:'write_file',status:'done',activity_segment:0,elapsed:1.25,
       args:{path:'two.txt'},result:'sk-SYNTHETIC-KEY-SECRET-123456'},
      {id:'write-confirmed',name:'write_file',status:'done',confirmed:true,activity_segment:0,elapsed:0.1,
       args:{path:'confirmed.txt'},result:'synthetic confirmed result'},
      {id:'write-after',name:'write_file',status:'done',activity_segment:1,elapsed:0.3,
       args:{path:'after-confirm.txt'},result:'synthetic result'},
      {id:'command-error',name:'run_command',status:'error',activity_segment:1,elapsed:0.4,
       args:{command:'echo API_TOKEN=SYNTHETIC-ENV-SECRET'},result:'Ошибка: password=SYNTHETIC-RESULT-SECRET'},
      {id:'command-stopped',name:'run_command',status:'stopped',activity_segment:1,
       args:{command:'synthetic stopped'},result:'Ход остановлен.'},
      {id:'search-blocked',name:'web_search',status:'blocked',activity_segment:1,
       args:{query:'synthetic blocked'},result:'Заблокировано политикой'},
      {id:'unknown-status',name:'write_file',status:'future-state',activity_segment:1,
       args:{path:'unknown.txt'},result:'unknown status fixture'},
      {id:'tests-running',name:'run_tests',status:'running',activity_segment:1,
       args:{path:'synthetic project'}},
     ],
     permission:activityFixtureMode === 'permission' ? {
      id:'synthetic-permission',session_id:taskSourceSession,request_id:'synthetic-activity-fixture',
      command:'curl -H "Authorization: Bearer SYNTHETIC-PERMISSION-SECRET" --api-key SYNTHETIC-API-KEY',
      why:'Подтвердите операцию token=SYNTHETIC-WHY-SECRET',
      analysis:{klass:'net',sensitive:['secret=SYNTHETIC-RISK-SECRET'],danger:[],external_targets:[]},choices:['y','n'],
     } : null,
    };
    if (activityFixtureMode === 'next-turn') {
     data.active = {session_id:taskSourceSession,request_id:'synthetic-next-turn',answer:'',
      reasoning_available:false,elapsed_seconds:0,model_error:'',interrupted:false,tools:[],permission:null};
    }
    if (activityFixtureMode === 'complete') {
     data.active = null;
     data.terminal = {session_id:taskSourceSession,request_id:'synthetic-activity-fixture',
      status:'completed',finish_reason:'stop',reasoning_available:reasoningEventSent,
      reasoning:reasoningEventSent ? 'provider returned this exact synthetic reasoning' : ''};
    } else data.terminal = null;
    await route.fulfill({response,json:data});
   });
   await page.emulateMedia({reducedMotion:'no-preference'});
   await page.reload({waitUntil:'load'});
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-thought')?.hidden === false);
   assert.equal(await page.locator('#b1-reasoning-block').evaluate(node => node.hidden), true,
    'a presence marker without provider text must not show a reasoning block');
   assert.equal(await page.locator('.b1-activity-disclaimer').evaluate(node => node.hidden), true,
    'the reasoning-only disclaimer stays hidden when no provider text arrived');
   assert.ok((await page.locator('#b1-activity-status').textContent()).trim(),
    'current request activity remains visible even when no reasoning text arrived');
   activityFixtureMode = 'reasoning';
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-reasoning-block')?.hidden === false, null, {timeout:10000});
   assert.equal(reasoningEventSent, true, 'provider reasoning text must arrive through the current-turn event stream');
   assert.equal(await page.locator('#b1-reasoning-text').textContent(), 'provider returned this exact synthetic reasoning');
   await page.locator('#b1-activity-status').getByText('Проверка выполняется', {exact:true}).waitFor();
   const activeMotion = await page.evaluate(() => {
    const indicator = document.querySelector('#b1-thought');
    const rect = indicator.getBoundingClientRect();
    return {
     spinner:getComputedStyle(document.querySelector('#b1-activity-spinner')).animationName,
     indicator:{width:rect.width,height:rect.height,border:getComputedStyle(indicator).borderWidth},
     statusPosition:getComputedStyle(document.querySelector('#b1-activity-status')).position,
     cursor:getComputedStyle(document.querySelector('#b1-history .b1-message-streaming .message-text'),'::after').animationName,
    };
   });
   assert.match(activeMotion.spinner, /b1-activity-spin/);
   assert.equal(activeMotion.indicator.width, 20, 'activity is reduced to a 20px indicator instead of a full-width strip');
   assert.equal(activeMotion.indicator.height, 20);
   assert.equal(activeMotion.indicator.border, '0px');
   assert.equal(activeMotion.statusPosition, 'absolute', 'status stays available to assistive technology but is visually hidden');
   assert.match(activeMotion.cursor, /b1-activity-cursor/);
   await page.locator('#b1-thought > summary').click();
   const activity = page.locator('#b1-thought .b1-activity-items');
   await activity.getByText('Записаны файлы: 2', {exact:false}).waitFor();
   assert.equal(await activity.locator('.b1-activity-group').count(), 1,
                'only adjacent successful unconfirmed tools should group');
   assert.equal(await activity.locator('.b1-activity-tool').count(), 9);
   assert.equal(await activity.locator('.b1-activity-tool[data-status=error]').count(), 1);
   assert.equal(await activity.locator('.b1-activity-tool[data-status=stopped]').count(), 1);
   assert.equal(await activity.locator('.b1-activity-tool[data-status=blocked]').count(), 1);
   assert.equal(await activity.locator('.b1-activity-tool[data-status=running]').count(), 1);
   assert.equal(await activity.locator('.b1-activity-tool[data-status=unknown]').count(), 1);
   const activityStateColors = await activity.evaluate(node => Object.fromEntries(
    ['done','error','blocked','unknown','stopped','running'].map(status => [status,
     getComputedStyle(node.querySelector(`.b1-activity-result--${status}`)).color])
   ));
   assert.deepEqual(activityStateColors, {
    done:'rgb(130, 210, 160)', error:'rgb(230, 148, 140)', blocked:'rgb(224, 197, 142)',
    unknown:'rgb(224, 197, 142)', stopped:'rgb(196, 184, 149)', running:'rgb(169, 216, 188)',
   }, 'semantic status colors survive the shared warm-theme cascade');
   assert.ok((await activity.locator('.b1-activity-result--done').first().textContent()).trim().startsWith('✓'));
   assert.ok((await activity.locator('.b1-activity-result--error').textContent()).trim().startsWith('!'));
   assert.ok((await activity.locator('.b1-activity-result--stopped').textContent()).trim().startsWith('—'));
   assert.ok(await activity.locator('use[href="#i-terminal"]').count() >= 1);
   assert.ok(await activity.locator('use[href="#i-spark"]').count() >= 1);
   const activityText = await page.locator('#b1-thought').evaluate(node => node.textContent);
   for (const secret of ['SYNTHETIC-ARG-SECRET','SYNTHETIC-FILE-SECRET',
    'SYNTHETIC-BEARER-SECRET','SYNTHETIC-KEY-SECRET','SYNTHETIC-ENV-SECRET','SYNTHETIC-RESULT-SECRET'])
    assert.ok(!activityText.includes(secret), `activity must redact ${secret}: ${activityText}`);
   assert.ok(activityText.includes('provider returned this exact synthetic reasoning'),
    'the activity panel must display the exact provider text without fabricating or replacing it');
   assert.ok(activityText.includes('[СКРЫТО]') || activityText.includes('[СКРЫТЫЙ КЛЮЧ]'));
   await page.locator('.topbar [data-action=toggle-right]').click();
   const logPanel = page.locator('#work-panel');
   await logPanel.locator('.panel-tabs [data-tab=logs]').click();
   const activeLogs = logPanel.locator('.chat-log-entry[data-active=true]');
   assert.equal(await activeLogs.count(), 9,
    'the Logs tab includes each current-chat tool event, including failures and pending work');
   await activeLogs.evaluateAll(nodes => nodes.forEach(node => { node.open = true; }));
   const chatLogText = await activeLogs.innerText();
   for (const secret of ['SYNTHETIC-ARG-SECRET','SYNTHETIC-FILE-SECRET',
    'SYNTHETIC-BEARER-SECRET','SYNTHETIC-KEY-SECRET','SYNTHETIC-ENV-SECRET','SYNTHETIC-RESULT-SECRET'])
    assert.ok(!chatLogText.includes(secret), `chat logs must redact ${secret}: ${chatLogText}`);
   assert.ok(chatLogText.includes('[СКРЫТО]') || chatLogText.includes('[СКРЫТЫЙ КЛЮЧ]'));
   assert.equal(await activeLogs.locator('[data-status=error]').count(), 1);
   assert.equal(await activeLogs.locator('[data-status=blocked]').count(), 1);
   assert.equal(await activeLogs.locator('[data-status=running]').count(), 1);
   await page.locator('.topbar [data-action=toggle-right]').click();
   await page.emulateMedia({reducedMotion:'reduce'});
   const reducedMotion = await page.evaluate(() => ({
    spinner:getComputedStyle(document.querySelector('#b1-activity-spinner')).animationName,
    cursor:getComputedStyle(document.querySelector('#b1-history .b1-message-streaming .message-text'),'::after').animationName,
   }));
   assert.deepEqual(reducedMotion, {spinner:'none',cursor:'none'}, 'reduced-motion must stop all activity animations');
   await nav('modules');
   const taskDock = page.locator('#b1-task-dock');
   await taskDock.waitFor({state:'visible'});
   await taskDock.locator('.b1-task-status').getByText('Проверка выполняется', {exact:true}).waitFor();
   await taskDock.locator('.b1-task-details > summary').click();
   await taskDock.locator('.b1-task-answer').getByText('streamed synthetic answer', {exact:true}).waitFor();
   assert.equal(await taskDock.locator('.b1-task-reasoning-text').textContent(),
    'provider returned this exact synthetic reasoning', 'the out-of-chat task tray shows only the provider-returned current-turn text');
   assert.equal(await taskDock.locator('.b1-task-tools .b1-activity-tool').count(), 8,
                'the temporary task tray exposes actual current-request activity and output');
   const activeTaskId = (await api('snapshot')).active.session_id;
   assert.equal(await taskDock.locator('[data-b1-task-open]').getAttribute('data-session-id'), activeTaskId,
                'the temporary task tray links to the originating chat');
   assert.equal(await taskDock.locator('[data-b1-task-stop]').isEnabled(), true,
                'the temporary task tray exposes an addressable Stop action');
   await taskDock.locator('[data-b1-task-open]').click();
   await page.locator('#b1-chat').waitFor();
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-task-dock')?.hidden === true);
   await page.locator(`#b1-sessions [data-b1-session="${taskOtherSession}"]`).click();
   await waitForCspCompatibleFunction(page, id => document.querySelector('#b1-sessions [aria-current=true]')?.dataset.b1Session === id,
    taskOtherSession);
   await page.locator('#b1-task-dock:not([hidden])').waitFor();
   assert.equal(await page.locator('#b1-task-dock [data-b1-task-open]').getAttribute('data-session-id'), taskSourceSession,
                'the task tray remains available in chat after switching away from its source');
   const taskStopResponse = page.waitForResponse(response => response.url().endsWith('/api/b1')
    && response.request().postDataJSON().action === 'stop');
   await page.locator('#b1-task-dock [data-b1-task-stop]').click();
   const stoppedTask = await taskStopResponse;
   assert.equal(stoppedTask.request().postDataJSON().request_id, 'synthetic-activity-fixture');
   assert.deepEqual(taskStopRequests, ['synthetic-activity-fixture'], 'Stop must be scoped to the displayed request ID');
   await page.locator('#b1-task-dock [data-b1-task-open]').click();
   await waitForCspCompatibleFunction(page, id => document.querySelector('#b1-sessions [aria-current=true]')?.dataset.b1Session === id,
    taskSourceSession);
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-task-dock')?.hidden === true,
    null, {timeout:10000});
   await page.locator(`#b1-sessions [data-b1-session="${taskOtherSession}"]`).click();
   await waitForCspCompatibleFunction(page, id => document.querySelector('#b1-sessions [aria-current=true]')?.dataset.b1Session === id,
    taskOtherSession);
   await page.locator('#b1-task-dock:not([hidden])').waitFor();
   const otherChatBeforeCompletion = await api('snapshot');
   assert.equal(otherChatBeforeCompletion.state.session_id, taskOtherSession);
   activityFixtureMode = 'complete';
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-task-dock')?.hidden === true,
    null, {timeout:10000});
   const completedAwayFromSource = await api('snapshot');
   assert.equal(completedAwayFromSource.state.session_id, taskOtherSession,
                'completion events must not select or rewrite the originating chat');
   assert.equal(completedAwayFromSource.active, null);
   assert.equal(completedAwayFromSource.terminal?.session_id, taskSourceSession);
   await page.locator(`#b1-sessions [data-b1-session="${taskSourceSession}"]`).click();
   await waitForCspCompatibleFunction(page, id => document.querySelector('#b1-sessions [aria-current=true]')?.dataset.b1Session === id,
    taskSourceSession);
   await page.reload({waitUntil:'load'});
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-thought')?.hidden === false,
    null, {timeout:10000});
   activityFixtureMode = 'next-turn';
   await page.reload({waitUntil:'load'});
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-thought')?.hidden === false,
    null, {timeout:10000});
   assert.equal((await page.locator('#b1-activity-status').textContent()).trim(), 'Модель обрабатывает запрос',
    'a new request shows its own activity status without carrying over a terminal result');
   assert.equal(await page.locator('.b1-activity-disclaimer').evaluate(node => node.hidden), true,
    'a new request without reasoning does not display the reasoning-only disclaimer');
   assert.equal(await page.locator('#b1-reasoning-block').evaluate(node => node.hidden), true,
    'a new request without reasoning does not display a stale reasoning block');
   assert.equal(await page.locator('#b1-private-thinking .b1-activity-items').locator('> *').count(), 0,
    'a new request with no reasoning clears the previous turn activity rather than reusing it');
   activityFixtureMode = 'permission';
   await page.reload({waitUntil:'load'});
   await page.locator('#b1-permission').waitFor({state:'visible'});
   assert.equal(await page.locator('#b1-thought').evaluate(node => node.hidden), true,
    'a permission prompt alone does not make the reasoning-only activity panel visible');
   assert.equal(await page.locator('.desktop-shell').evaluate(node => node.classList.contains('right-collapsed')), true,
    'the pending confirmation remains visible in the chat with the technical panel closed');
   assert.equal(await page.locator('#work-panel').isVisible(), false);
   const permissionText = await page.locator('#b1-permission').evaluate(node => node.textContent);
   for (const secret of ['SYNTHETIC-PERMISSION-SECRET','SYNTHETIC-API-KEY','SYNTHETIC-WHY-SECRET','SYNTHETIC-RISK-SECRET'])
    assert.ok(!permissionText.includes(secret), `confirmation dialog must redact ${secret}`);
   assert.equal(await page.locator('#b1-command').evaluate(node => getComputedStyle(node).userSelect), 'text',
    'permission/error details remain selectable');
   await page.locator('#b1-command').selectText();
   assert.ok((await page.evaluate(() => window.getSelection()?.toString() || '')).trim(),
    'permission details must be available to the user for copying');
   await page.evaluate(() => window.getSelection()?.removeAllRanges());
   await page.unroute('**/api/b1');
   await page.reload({waitUntil:'load'});
   await waitForCspCompatibleFunction(page, () => !document.querySelector('#b1-send').disabled);
   await page.emulateMedia({reducedMotion:'no-preference'});
  }
  if (process.env.B21_PHASE === 'first') {
   // Independent widths and open state across sections, using actual keyboard resizers.
   await page.locator('.left-resize').focus(); await page.keyboard.press('ArrowRight');
   await page.locator('.topbar [data-action=toggle-right]').click();
   await waitForCspCompatibleFunction(page, () => {
    const row = document.querySelector('#work-panel .panel-row');
    return row && getComputedStyle(row).userSelect === 'text';
   }, {timeout:5000});
   assert.equal(await page.locator('#work-panel .panel-row').first().evaluate(node => getComputedStyle(node).userSelect), 'text',
    'technical panel values remain selectable');
   const workspacePath = page.locator('#live-chat-workspace-path');
   if (await workspacePath.count()) {
    assert.equal(await workspacePath.evaluate(node => getComputedStyle(node).userSelect), 'text',
     'the full chat workspace path remains selectable');
    await workspacePath.selectText();
    assert.ok((await page.evaluate(() => window.getSelection()?.toString() || '')).trim(),
     'the full workspace path can be selected for copying');
    await page.evaluate(() => window.getSelection()?.removeAllRanges());
   }
   await page.locator('.right-resize').focus(); await page.keyboard.press('ArrowLeft');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '248px');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '320px');
   assert.equal(await page.locator('.desktop-shell').evaluate(n=>n.classList.contains('right-collapsed')), false);
   await nav('settings');
   assert.equal(await page.locator('.desktop-shell').evaluate(n=>n.classList.contains('right-collapsed')), true);
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '0px',
    'a collapsed panel contributes no width to the active layout');
   await page.locator('.left-resize').focus(); await page.keyboard.press('ArrowLeft');
   await nav('chat');
   assert.equal(await page.locator('.desktop-shell').evaluate(n=>n.classList.contains('right-collapsed')), false);
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '320px',
    'the collapsed panel retains its independent saved width for the next section');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '248px');
   await page.locator('.topbar [data-action=toggle-right]').click();
   await nav('settings');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '228px');
   await nav('chat');
   await page.locator('.topbar [data-action=toggle-right]').click();
   await page.locator('.left-resize').dblclick();
   await page.locator('.right-resize').dblclick();
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '238px');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '310px');
   assert.equal(await page.locator('.left-resize').getAttribute('aria-valuenow'), '238');
   assert.equal(await page.locator('.right-resize').getAttribute('aria-valuenow'), '310');
   await page.locator('.left-resize').focus(); await page.keyboard.press('ArrowRight');
   await page.locator('.right-resize').focus(); await page.keyboard.press('ArrowLeft');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '248px');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '320px');
   await page.locator('.topbar [data-action=toggle-right]').click();
   const skillInventory = await api('skills');
   const runCommandSkill = skillInventory.skills.find(skill => skill.id === 'run_command');
   assert.ok(runCommandSkill, 'run_command skill must be present in the static registry');
   assert.equal(runCommandSkill.available, true, 'synthetic B2 setup must create the registered SKILL.md');
   assert.equal(runCommandSkill.notes_available, true,
                'fixture must exist at B2_DATA/skills/run_command/MY_NOTES.md');
   assert.ok(!JSON.stringify(skillInventory).includes('PRIVATE-NOTES-SENTINEL'),
             'the skills API must not read MY_NOTES.md contents');
   await nav('modules');
   const skillCard = page.locator('[data-skill-card=run_command]');
   await skillCard.waitFor();
   await skillCard.getByText('MY_NOTES.md: есть; не читается интерфейсом', {exact:false}).waitFor();
   assert.ok(!(await page.locator('body').innerText()).includes('PRIVATE-NOTES-SENTINEL'));
   await skillCard.locator('[data-skill-document]').click();
   await skillCard.locator('.skill-document').getByText('# Навык: команды терминала', {exact:false}).waitFor();
   assert.ok(!(await page.locator('body').innerText()).includes('PRIVATE-NOTES-SENTINEL'));
   await page.locator('[data-open-module-permissions]').click();
   await page.locator('[data-settings-pane=workspace]:not([hidden]) #live-permission-restrict').waitFor();
   await nav('modules');
   const localCatalog = await api('local_models');
   assert.deepEqual(localCatalog.models, [], 'invalid synthetic fixture bytes must never be treated as real GGUF models');
   assert.equal(localCatalog.ignored_count, 2, 'both fake GGUF fixtures should be explicitly rejected');
   await nav('local');
   await page.getByText('Модель, сообщённая сервером: synthetic-b2-model', {exact:true}).waitFor();
   await page.locator('#live-local-catalog-status').getByText('подходящие GGUF не найдены', {exact:false}).waitFor();
   await page.locator('.local-models-ignored').getByText('demo-Q4.gguf', {exact:false}).waitFor();
   assert.equal(await page.locator('#live-local-plan-submit').isDisabled(), true,
                'the synthetic fixture must not be selected or offered for memory planning');
   const directoryInput = page.locator('#live-local-model-directory');
   const controlSelection = await page.evaluate(() => ({
    label:getComputedStyle(document.querySelector('#live-local-directory-form label')).userSelect,
    input:getComputedStyle(document.querySelector('#live-local-model-directory')).userSelect,
    button:getComputedStyle(document.querySelector('#live-local-directory-browse')).userSelect,
    inputTabIndex:document.querySelector('#live-local-model-directory').tabIndex,
   }));
   assert.equal(controlSelection.label, 'none', 'control labels must not be selectable');
   assert.equal(controlSelection.input, 'text', 'path fields must remain selectable and copyable');
   assert.equal(controlSelection.button, 'none', 'button labels must not be selectable');
   assert.ok(controlSelection.inputTabIndex >= 0, 'path field must remain keyboard-focusable');
   await directoryInput.selectText();
   assert.ok(await directoryInput.evaluate(node => node.selectionStart < node.selectionEnd),
    'the existing model path value must remain selectable');
   assert.equal(await page.locator('#live-local-directory-browse').isVisible(), true);
   assert.doesNotMatch(await directoryInput.getAttribute('placeholder'), /[A-Za-z]:[\\/]/,
    'manual path entry must not suggest a hard-coded drive');
   assert.equal(await page.locator('#live-local-directory-form button').filter({hasText:'Использовать'}).count(), 0,
    'the old fixed-path shortcut must not return');
   const setDirectoryCalls = () => observedApiActions.filter(action => action === 'set_local_models_directory').length;
   const selectedDefaultDirectory = localCatalog.models_directory;
   const beforeCancelPicker = setDirectoryCalls();
   await page.evaluate(() => { window.pywebview = {api:{choose_model_directory:async()=>''}}; });
   await page.locator('#live-local-directory-browse').click();
   await page.locator('#live-local-directory-note').getByText('Выбор отменён', {exact:false}).waitFor();
   assert.notEqual(await page.locator('#live-local-directory-note').evaluate(node => getComputedStyle(node).userSelect), 'none',
    'status and error explanations must remain selectable');
   assert.equal(setDirectoryCalls(), beforeCancelPicker, 'cancelling the picker must not persist a path');
   assert.equal((await api('local_models')).models_directory, selectedDefaultDirectory,
    'cancelling the picker leaves the selected directory unchanged');

   await directoryInput.fill(process.env.B21_MANUAL_MODEL_DIRECTORY);
   await directoryInput.press('Enter');
   await waitForCspCompatibleFunction(page, () => Array.from(document.querySelector('#live-local-model-select')?.options || []).some(option => option.value === 'manual-Q4.gguf'));
   await page.locator('#live-local-catalog-status').getByText(process.env.B21_MANUAL_MODEL_DIRECTORY, {exact:false}).waitFor();
   const manualCatalog = await api('local_models');
   assert.equal(manualCatalog.models_directory, process.env.B21_MANUAL_MODEL_DIRECTORY,
    'pressing Enter applies a manual Unicode/space path');
   assert.deepEqual(manualCatalog.models.map(item => item.name), ['manual-Q4.gguf']);

   const beforeBrowseApply = setDirectoryCalls();
   await page.evaluate(path => { window.pywebview = {api:{choose_model_directory:async()=>path}}; }, process.env.B21_MODEL_DIRECTORY);
   await page.locator('#live-local-directory-browse').click();
   await waitForCspCompatibleFunction(page, path => document.querySelector('#live-local-model-directory')?.value === path,
    process.env.B21_MODEL_DIRECTORY);
   assert.equal(setDirectoryCalls(), beforeBrowseApply,
    'choosing a folder only fills the field; applying it is a separate user action');
   assert.equal((await api('local_models')).models_directory, process.env.B21_MANUAL_MODEL_DIRECTORY,
    'the previous path remains active until Save and scan is pressed');
   await page.locator('#live-local-directory-save').click();
   await waitForCspCompatibleFunction(page, () => Array.from(document.querySelector('#live-local-model-select')?.options || []).some(option => option.value === 'existing-Q4.gguf'));
   await page.locator('#live-local-catalog-status').getByText(process.env.B21_MODEL_DIRECTORY, {exact:false}).waitFor();
   const selectedCatalog = await api('local_models');
   assert.equal(selectedCatalog.models_directory, process.env.B21_MODEL_DIRECTORY);
   assert.deepEqual(selectedCatalog.models.map(item => item.name), ['existing-Q4.gguf']);
   assert.equal(selectedCatalog.projectors[0]?.name, 'mmproj-existing-F16.gguf');
   assert.equal(selectedCatalog.read_only, true);
   const syntheticPlannerCalls = [];
   await page.route('**/api/b1', async route => {
    const request = route.request().postDataJSON();
    if (request.action === 'local_models') {
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,directory_exists:true,
      models:[{name:'fixture-ui-only.gguf',size_bytes:1024,gguf_version:3,metadata_supported:false,
       description:'Synthetic UI fixture only.',has_matching_projector:false,default_context_tokens:8192}],
      projectors:[],ignored:[],ignored_count:0,scanned_entries:1,truncated:false,
      last_selected_name:'fixture-ui-only.gguf',scope:'local_models_directory',read_only:true}});
    } else if (request.action === 'plan_local_model') {
     syntheticPlannerCalls.push({name:request.name,context_tokens:request.context_tokens});
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,model:request.name,context_tokens:request.context_tokens,
      plan:{memory_verdict:'synthetic UI fixture; hardware not measured',gpu_layers_auto:0,gpu_blocks_auto:0,gpu_blocks_total:0,
       gpu_vram_gib:null,cpu_ram_gib:null,ram_required_with_reserve_gib:null,ram_available_gib:null,vram_available_gib:null,
       kv_cache_gib:null,kv_vram_gib:null,kv_ram_gib:null,vram_reserve_gib:null,vram_measured:false,ram_measured:false,
       exact_weight_profile:false,vision_projector_in_ram:false},read_only:true,
      note:'Mocked UI response only; no model or hardware was tested.'}});
    } else await route.continue();
   });
   await page.locator('#live-local-catalog-refresh').click();
   await page.locator('#live-local-model-select').selectOption('fixture-ui-only.gguf');
   await page.locator('#live-local-context').fill('4096');
   await page.locator('#live-local-catalog-refresh').scrollIntoViewIfNeeded();
   const catalogScroll = await page.evaluate(() => {
    const content = document.querySelector('#content');
    const maximum = content.scrollHeight - content.clientHeight;
    content.scrollTop = Math.min(120, maximum);
    return {top:content.scrollTop, maximum};
   });
   assert(catalogScroll.maximum > 0, 'local catalog page must be scrollable for refresh retention coverage');
   await page.locator('#live-local-catalog-refresh').click();
   await waitForCspCompatibleFunction(page, top => {
    const content = document.querySelector('#content');
    return document.querySelector('#live-local-model-select')?.value === 'fixture-ui-only.gguf'
      && Math.abs(content.scrollTop - top) < 2;
   }, catalogScroll.top, {timeout:10000});
   assert.equal(await page.locator('#live-local-model-select').inputValue(), 'fixture-ui-only.gguf',
    'refresh retains the current model selection');
   assert.equal(await page.locator('#live-local-context').inputValue(), '4096',
    'refresh retains the current context value for the selected model');
   await page.locator('#live-local-plan-submit').click();
   await page.locator('#live-local-plan-result').getByText('synthetic UI fixture; hardware not measured', {exact:true}).waitFor();
   await page.locator('#live-local-plan-result').getByText('не измерена', {exact:false}).first().waitFor();
   assert.deepEqual(syntheticPlannerCalls, [{name:'fixture-ui-only.gguf',context_tokens:4096}]);
   await page.unroute('**/api/b1');
   const beforeVoiceMessages = (await api('snapshot')).state.messages;
   await nav('voice');
   await page.locator('#live-voice-capability-status').getByText('Ответ локального API получен; реальная работа не проверена.', {exact:true}).waitFor();
   await page.locator('.voice-experimental-note').getByText('Экспериментальная функция · работа пока не подтверждена.', {exact:true}).waitFor();
   assert.match(await page.locator('#live-voice-capability-detail').textContent(), /заявлено сервером/);
   await page.locator('#live-voice-speaker').selectOption('synthetic-voice');
   await page.locator('#live-voice-text').fill('Synthetic local speech.');
   await page.locator('#live-voice-transcript').fill('Older editable draft');
   await page.evaluate(() => { window.__voicePermissionDenied = true; });
   await page.locator('#live-voice-record').click();
   await page.locator('#live-voice-record-status').getByText('Нет разрешения на микрофон.', {exact:false}).waitFor();
   assert.equal(await page.locator('#live-voice-record-status').evaluate(node => node.classList.contains('error')), true);
   await page.evaluate(() => { window.__voicePermissionDenied = false; });
   await page.locator('#live-voice-record').click();
   await page.locator('#live-voice-record-status').getByText('Запись…', {exact:false}).waitFor();
   assert.equal(await page.locator('#live-voice-speak').isDisabled(), true, 'TTS must stay disabled while recording is active');
   assert.equal(await page.locator('#live-voice-use-transcript').isDisabled(), true, 'transcript insertion must stay disabled while recording');
   await page.locator('#live-voice-record').click();
   await waitForCspCompatibleFunction(page, () => document.querySelector('#live-voice-transcript')?.value === 'synthetic spoken query');
   assert.equal(await page.evaluate(() => window.__voiceTrackStops), 1, 'microphone tracks were not released after recording');
   await page.locator('#live-voice-use-transcript').click();
   assert.equal(await page.locator('#b1-prompt').inputValue(), 'synthetic spoken query');
   const afterVoiceMessages = (await api('snapshot')).state.messages;
   assert.deepEqual(afterVoiceMessages.map(({role,content}) => ({role,content})),
                    beforeVoiceMessages.map(({role,content}) => ({role,content})),
                    'recognized text must enter only the draft and must not be sent to chat automatically');
   await nav('voice');
   await page.locator('#live-voice-capability-status').getByText('Ответ локального API получен; реальная работа не проверена.', {exact:true}).waitFor();
   assert.equal(await page.locator('#live-voice-speaker').inputValue(), 'synthetic-voice', 'speaker selection was lost before TTS');
   await page.locator('#live-voice-text').fill('Synthetic local speech.');
   await page.locator('#live-voice-speak').click();
   await page.locator('#live-voice-audio').waitFor({state:'visible'});
   await page.locator('#live-voice-speech-status').getByText(/Аудио готово/).waitFor();
   assert.match(await page.locator('#live-voice-audio').getAttribute('src'), /^blob:/);
   await waitForCspCompatibleFunction(page, () => !document.querySelector('#live-voice-speak').disabled);
   await nav('chat');
   const memoryBefore = await api('snapshot');
   const memorySession = memoryBefore.state.session_id;
   const contextSnapshot = await api('context', {session_id:memorySession});
   assert.equal(contextSnapshot.context.session_id, memorySession);
   assert.equal(contextSnapshot.context.method, 'existing_core_character_estimate_with_usage_calibration');
   const messagesBeforeCompaction = memoryBefore.state.messages.length;
   await nav('memory');
   await page.locator('#live-context-data').getByText('Использовано по оценке ядра', {exact:true}).waitFor();
   await page.locator('#live-context-data').getByText('Порог автоматического compaction', {exact:true}).waitFor();
   assert.equal(await page.locator('#live-context-data progress').count(), 1);
   assert.ok((await page.locator('.live-memory').innerText()).includes('MY_NOTES.md'));
   let compactRequests = 0;
   await page.route('**/api/b1', async route => {
    const request = route.request().postDataJSON();
    if (request.action === 'compact') {
     compactRequests++;
     assert.equal(request.session_id, memorySession);
     await route.fulfill({json:{api_version:'1.0-experimental',ok:true,session_id:memorySession,
      status:'[synthetic UI compaction acknowledgement; no model call]',changed:true,
      context:contextSnapshot.context,compaction:'existing_core_manual_auto_compact',automatic_retry:false}});
    } else await route.continue();
   });
   page.once('dialog', dialog => dialog.accept());
   await page.locator('#live-context-compact').click();
   await page.locator('#live-context-status').getByText('synthetic UI compaction acknowledgement', {exact:false}).waitFor();
   assert.equal(compactRequests, 1, 'the UI must send exactly one explicit compaction request');
   assert.equal((await api('snapshot')).state.messages.length, messagesBeforeCompaction,
                'the synthetic UI acknowledgement must not change history');
   await page.unroute('**/api/b1');
   await nav('blender');
   await waitForCspCompatibleFunction(page, () => document.querySelector('#live-blender-status')?.textContent.includes('Компонент: доступен'));
   const blenderStatus = await api('blender_status', {session_id:memorySession});
   assert.equal(blenderStatus.blender.component_available, true);
   assert.equal(blenderStatus.blender.executable_exists, false, 'no Blender binary is part of the synthetic test');
   assert.equal(await page.locator('#live-blender-action-form').count(), 0,
                'manual Blender operations must not be exposed on the module settings page');
   assert.equal(await page.locator('#live-blender-confirm').count(), 0,
                'operation confirmation stays in the current chat, not in a second module UI');
   const renderSettings = {
    preview:{width:640,height:360,resolution_percentage:80,samples:24,denoise:true,device:'CPU',time_limit_seconds:345},
    final:{width:1280,height:720,resolution_percentage:100,samples:80,denoise:false,device:'CPU',time_limit_seconds:900},
   };
   if (process.env.B21_PHASE === 'first') {
    for (const mode of ['preview','final']) {
     for (const key of ['width','height','resolution_percentage','samples','time_limit_seconds'])
      await page.locator(`#live-blender-settings-form [name=\"${mode}.${key}\"]`).fill(String(renderSettings[mode][key]));
     await page.locator(`#live-blender-settings-form [name=\"${mode}.device\"]`).selectOption(renderSettings[mode].device);
     if (renderSettings[mode].denoise) await page.locator(`#live-blender-settings-form [name=\"${mode}.denoise\"]`).check();
     else await page.locator(`#live-blender-settings-form [name=\"${mode}.denoise\"]`).uncheck();
    }
    await page.locator('#live-blender-settings-save').click();
    await page.locator('#live-blender-settings-status').getByText('сохранены отдельно', {exact:false}).waitFor();
   }
   const savedBlenderSettings = (await api('blender_status', {session_id:memorySession})).blender;
   assert.deepEqual(savedBlenderSettings.render_settings, renderSettings,
                    'separate per-mode settings must persist in disposable Desktop data');
   assert.equal(savedBlenderSettings.job, null, 'saving settings must never launch Blender');
   for (const mode of ['preview','final']) {
    for (const [key,value] of Object.entries(renderSettings[mode])) {
     const field = page.locator(`#live-blender-settings-form [name=\"${mode}.${key}\"]`);
     if (key === 'denoise') assert.equal(await field.isChecked(), value);
     else assert.equal(await field.inputValue(), String(value));
    }
   }
   const chatModeCapabilities = await api('capabilities');
   assert.ok(!chatModeCapabilities.tools.includes('blender'), 'Chat mode must not expose Blender to the model');
   await api('set_interaction_mode', {session_id:memorySession,mode:'Agent'});
   const agentCapabilities = await api('capabilities');
   const blenderCapability = agentCapabilities.capabilities.find(item => item.id === 'blender' && item.available);
   assert.ok(blenderCapability, 'Desktop Agent mode should receive the installed Blender tool');
   const blenderSchema = blenderCapability.schema.function.parameters.properties;
   assert.ok(blenderSchema.action.enum.includes('final_render'));
   for (const userSetting of ['width','height','resolution_percentage','samples','denoise','device','time_limit_seconds'])
    assert.equal(Object.hasOwn(blenderSchema,userSetting), false, `${userSetting} is user-owned and must not enter the model schema`);
   await api('set_interaction_mode', {session_id:memorySession,mode:'Chat'});
   const searchSnapshot = await api('search_diagnostics', {session_id:memorySession});
   assert.equal(searchSnapshot.probes_network, false, 'diagnostics snapshot must not make a network probe');
   assert.ok(!JSON.stringify(searchSnapshot).includes('PRIVATE-SEARCH-QUERY'));
   let searchDiagnosticRequests = 0;
   await page.route('**/api/b1', async route => {
    const request = route.request().postDataJSON();
    if (request.action === 'search_diagnostics') searchDiagnosticRequests++;
    await route.continue();
   });
   let logRequests = 0;
   await page.route(/\/api\/logs\?/, async route => { logRequests++; await route.continue(); });
   await nav('diagnostics');
   await page.locator('#live-search-diagnostics-data').getByText('поиск ещё не выполнялся', {exact:false}).waitFor();
   await page.locator('#live-search-diagnostics-refresh').click();
   assert.ok(searchDiagnosticRequests >= 2, 'opening and refreshing diagnostics should only read the local snapshot');
   assert.equal(await page.locator('#live-reviewer-status').count(), 0, 'retired Reviewer controls must not be exposed');
   assert.equal(logRequests, 0, 'logs must not be loaded automatically');
   await page.locator('#live-log-load').click();
   await page.locator('#live-log-text').getByText('<img src=x onerror=alert(1)> synthetic log', {exact:true}).waitFor();
   assert.equal(await page.locator('#live-log-text').evaluate(node => getComputedStyle(node).userSelect), 'text',
    'diagnostic logs remain selectable');
   await page.locator('#live-log-text').selectText();
   assert.ok((await page.evaluate(() => window.getSelection()?.toString() || '')).includes('synthetic log'),
    'log content can be selected for copying');
   await page.evaluate(() => window.getSelection()?.removeAllRanges());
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
   const beforeNewFromHistory = (await api('snapshot')).state.session_id;
   await page.locator('#b1-new').click();
   await waitForCspCompatibleFunction(page, previous => {
    const button=document.querySelector('#b1-new'), prompt=document.querySelector('#b1-prompt');
    return button && !button.disabled && prompt?.dataset.sessionId && prompt.dataset.sessionId !== previous;
   }, beforeNewFromHistory, {timeout:10000});
   const b = (await api('snapshot')).state.session_id; assert.notEqual(a,b);
   await page.locator('#b1-interaction-mode').selectOption('Agent');
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-interaction-mode')?.value === 'Agent'
    && document.querySelector('#b1-interaction-mode')?.disabled === false);
   const newChatMode = await api('snapshot');
   assert.equal(newChatMode.state.interaction_mode, 'Agent');
   assert.ok(!(await api('capabilities')).tools.includes('run_agent'), 'retired delegation must never be offered in Agent mode');
   await history(); await rename(b, 'Бета проект');
   await page.locator('#live-history-search').fill('Альфа');
   assert.equal(await page.locator('.history-entry').count(), 1);
   await open(a);
   await page.locator('#b1-file').setInputFiles({name:'browser-image.png',mimeType:'image/png',buffer:png});
   await page.locator('#b1-files').getByText('browser-image.png ·', {exact:false}).waitFor();
   await page.locator('#b1-files').getByText('изображение доступно модели', {exact:false}).waitFor();
   assert.equal(await page.locator('#b1-new').isDisabled(), true);
   await history();
   await page.locator(`[data-history-action=open][data-session-id="${b}"]`).click();
   await page.getByText('Уберите вложения из очереди', {exact:false}).waitFor();
   assert.equal((await api('snapshot')).state.session_id,a);
   await api('set_generation_options', {options:{stream:false}});
   await nav('chat');
   await page.locator('#b1-interaction-mode').selectOption('Agent');
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-interaction-mode')?.value === 'Agent'
    && document.querySelector('#b1-interaction-mode')?.disabled === false);
   await send('vision browser request', 'settings synthetic response');
   assert.equal(await page.locator('#b1-history .b1-message-details').last().getByText(/Reviewer/).count(), 0,
                'a fresh answer must not start the retired Reviewer');
   await nav('cost');
   await page.locator('#live-cost-prompt').getByText('4', {exact:true}).waitFor();
   await page.locator('#live-cost-completion').getByText('3', {exact:true}).waitFor();
   await page.locator('#live-cost-total').getByText('7', {exact:true}).waitFor();
   await page.getByText('Денежная стоимость: не рассчитана в сводке текущего чата.', {exact:false}).waitFor();
   await page.getByText('Отдельный журнал Arena находится в настройках облачного провайдера', {exact:false}).waitFor();
   await api('set_generation_options', {options:{stream:true}});
   const aState = (await api('snapshot')).state;
   assert.ok(aState.uploaded_files.some(f=>f.name === 'browser-image.png'));
   await nav('chat');
   await page.locator('#b1-file').setInputFiles({name:'browser-note.txt',mimeType:'text/plain',buffer:Buffer.from('WORKSPACE-PREVIEW-SENTINEL')});
   await page.locator('#b1-files button').waitFor();
   await page.locator('#b1-files button').click(); // keep the uploaded file, remove it only from the next-send queue
   await page.locator('.topbar [data-action=toggle-right]').click();
   await page.locator('.panel-tabs [data-tab=files]').click();
   await page.locator('#live-files-list [data-workspace-file-path="browser-note.txt"]').waitFor();
   await page.locator('#live-files-list [data-workspace-file-path="browser-note.txt"]').click();
   await page.locator('#live-file-preview pre').getByText('WORKSPACE-PREVIEW-SENTINEL', {exact:true}).waitFor();
   await history(); await open(b);
   const reopenedB = await api('snapshot');
   assert.equal(reopenedB.state.interaction_mode, 'Agent', 'the per-chat mode must survive reopening');
   assert.ok(!(await reopenedB.state.uploaded_files).some(f=>f.name === 'browser-image.png'));
   await page.locator('#b1-migration-note').waitFor({state:'hidden'});
   await waitForCspCompatibleFunction(page, id => document.querySelector('#live-files-list')?.dataset.sessionId === id, b);
   await page.locator('#live-files-refresh').click();
   assert.equal(await page.locator('#live-files-list [data-workspace-file-path="browser-note.txt"]').count(), 0,
                'a chat must not list another chat workspace');
   await nav('modules');
   assert.equal(await page.locator('.desktop-nav [data-page=tools],.desktop-nav [data-page=skills],.desktop-nav [data-page=tasks]').count(), 0,
                'Tools, Skills, and Background Tasks must not be separate navigation sections');
   const webTool = page.locator('#live-module-capabilities .module-tool-card').filter({has:page.getByRole('heading',{name:'web_search',exact:true})});
   await webTool.getByText('Доступен сейчас', {exact:true}).waitFor();
   await webTool.locator('small').getByText('Модуль: Сеть и поиск', {exact:false}).waitFor();
   await page.locator('#live-module-permissions').getByRole('heading', {name:'Разрешения и безопасность',exact:true}).waitFor();
   await nav('projects'); await page.locator('#live-project-create').waitFor();
   await page.locator('#live-project-create [name=web]').check();
   await page.locator('#live-project-create [name=coding]').check();
   await page.locator('#live-project-create button[type=submit]').click();
   await page.locator('.live-project-form').waitFor();
   const projectId = await page.locator('.live-project-form').getAttribute('data-project-id');
   await page.locator(`[data-project-assign="${projectId}"]`).click();
   await page.getByText(`Текущая политика: ${projectId}`, {exact:true}).waitFor();
   await nav('modules');
   const disabledWebTool = page.locator('#live-module-capabilities .module-tool-card').filter({has:page.getByRole('heading',{name:'web_search',exact:true})});
   await disabledWebTool.getByText('выключен политикой проекта', {exact:true}).waitFor();
   assert.equal(await disabledWebTool.count(), 1, 'the unified module registry shows policy-disabled tools as unavailable');
   const capabilities = await api('capabilities');
   assert.ok(!capabilities.tools.includes('web_search') && !capabilities.tools.includes('run_command'));
   const moduleSessionBefore = await api('snapshot');
   const moduleDisableStart = observedApiActions.length;
   const moduleDisableResponse = page.waitForResponse(response => response.url().endsWith('/api/b1')
    && response.request().postDataJSON().action === 'modules_set_enabled');
   await page.locator('.runtime-module-card[data-runtime-module=vision] [data-live-module-toggle]').click();
   const moduleDisableResult = await (await moduleDisableResponse).json();
   assert.equal(moduleDisableResult.ok, true);
   assert.equal(moduleDisableResult.chats_touched, false);
   assert.equal(moduleDisableResult.workspace_touched, false);
   assert.ok(observedApiActions.slice(moduleDisableStart).includes('modules_set_enabled'),
    'the module card switches global availability through the Desktop API');
   await page.locator('.runtime-module-card[data-runtime-module=vision] .module-state-badge').getByText('ВЫКЛЮЧЕН', {exact:true}).waitFor();
   const globallyDisabledCapabilities = await api('capabilities');
   assert.ok(!globallyDisabledCapabilities.tools.includes('read_image'));
   const disabledVision = globallyDisabledCapabilities.capabilities.find(item => item.id === 'read_image');
   assert.equal(disabledVision.unavailable_reason, 'disabled_globally');
   assert.equal(Object.hasOwn(disabledVision, 'schema'), false);
   assert.equal(Object.hasOwn(disabledVision, 'instructions'), false);
   assert.equal((await api('skills')).skills.some(skill => skill.id === 'read_image'), false,
    'globally-disabled modules do not expose their skill inventory');
   const blockedSkillRead = await page.evaluate(async () => {
    const csrf = document.querySelector('meta[name=b1-csrf]').content;
    const response = await fetch('/api/b1', {method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
     body:JSON.stringify({action:'skill_document',skill_id:'read_image'})});
    return response.json();
   });
   assert.equal(blockedSkillRead.ok, false);
   assert.equal(Object.hasOwn(blockedSkillRead, 'document'), false,
    'the server refuses direct reads of a globally-disabled skill');
   await nav('chat'); await nav('modules');
   const disabledVisionCard = page.locator('#live-module-capabilities .module-tool-card').filter({
    has:page.getByRole('heading',{name:'read_image',exact:true})
   });
   await disabledVisionCard.getByText('выключен в центре модулей', {exact:true}).waitFor();
   assert.equal(await page.locator('#live-module-capabilities .skill-card[data-skill-card=read_image]').count(), 0);
   const moduleSessionAfter = await api('snapshot');
   assert.deepEqual(moduleSessionAfter.state.messages, moduleSessionBefore.state.messages,
    'module toggle leaves the selected chat history untouched');
   const moduleEnableResponse = page.waitForResponse(response => response.url().endsWith('/api/b1')
    && response.request().postDataJSON().action === 'modules_set_enabled');
   await page.locator('.runtime-module-card[data-runtime-module=vision] [data-live-module-toggle]').click();
   const moduleEnableResult = await (await moduleEnableResponse).json();
   assert.equal(moduleEnableResult.ok, true);
   assert.equal(moduleEnableResult.chats_touched, false);
   assert.equal(moduleEnableResult.workspace_touched, false);
   await page.locator('.runtime-module-card[data-runtime-module=vision] .module-state-badge').getByText('ВКЛЮЧЁН', {exact:true}).waitFor();
   const restoredVision = (await api('modules_status')).modules.find(item => item.id === 'vision');
   assert.equal(restoredVision.enabled, true, 'the module manager can re-enable a built-in component');
   assert.notEqual((await api('capabilities')).capabilities.find(item => item.id === 'read_image').unavailable_reason,
    'disabled_globally', 'the restored module is no longer blocked by its global state');
   assert.deepEqual((await api('snapshot')).state.messages, moduleSessionBefore.state.messages,
    'restoring the module also preserves history');
   await nav('chat'); await send('project policy check');
   const activeTaskSession = (await api('snapshot')).state.session_id;
   await page.locator('#b1-prompt').fill('background browser stop');
   await page.locator('#b1-composer button[type=submit]').click();
   await page.getByText('slow synthetic stream fragment', {exact:false}).last().waitFor();
   await page.locator(`#b1-sessions [data-b1-session="${a}"]`).click();
   await waitForCspCompatibleFunction(page, id => document.querySelector('#b1-sessions [aria-current=true]')?.dataset.b1Session === id, a);
   const switchedTaskDock = page.locator('#b1-task-dock:not([hidden])');
   await switchedTaskDock.waitFor();
   assert.equal(await switchedTaskDock.locator('[data-b1-task-open]').getAttribute('data-session-id'), activeTaskSession,
                'an in-flight request remains addressable after selecting another chat');
   assert.equal(await page.locator('.desktop-nav [data-page=tasks]').count(), 0, 'long operations have no permanent Background Tasks section');
   await switchedTaskDock.locator('[data-b1-task-open]').click();
   await waitForCspCompatibleFunction(page, id => document.querySelector('#b1-sessions [aria-current=true]')?.dataset.b1Session === id,
    activeTaskSession);
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-task-dock')?.hidden === true);
   assert.equal(await page.locator('#b1-stop').isEnabled(), true, 'the originating chat retains Stop for its active operation');
   await page.locator('#b1-stop').click();
   await waitForCspCompatibleFunction(page, () => document.querySelector('#b1-stop')?.disabled === true, null, {timeout:15000});
   assert.equal(await page.locator('#b1-task-dock').evaluate(node => node.hidden), true,
                'the task tray disappears in the originating chat, where inline activity and Stop remain visible');
   await history();
   page.once('dialog', d=>d.accept());
   await page.locator(`[data-history-action=delete][data-session-id="${a}"]`).click();
   await page.locator(`[data-history-action=delete][data-session-id="${a}"]`).waitFor({state:'detached'});
   await page.evaluate(state => localStorage.setItem('migration-e2e-fixture',JSON.stringify(state)), {a,b,projectId});
  } else {
   const state = await page.evaluate(() => JSON.parse(localStorage.getItem('migration-e2e-fixture')));
   assert.ok(state);
   await nav('voice');
   await page.locator('#live-voice-capability-status').getByText('Ответ локального API получен; реальная работа не проверена.', {exact:true}).waitFor();
   assert.equal(await page.locator('#live-voice-speaker').inputValue(), 'synthetic-voice', 'selected speaker did not survive the browser/backend restart');
   await nav('chat');
   const restartedSession = await api('snapshot');
   assert.equal(restartedSession.state.interaction_mode, 'Agent', 'per-chat Agent mode must survive the backend restart');
   // Chat and settings retain independent geometry after backend/browser restart.
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '248px');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--right-width').trim()), '320px');
   await nav('settings');
   assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--sidebar-width').trim()), '228px');
   await history();
   assert.equal(await page.locator(`[data-history-action=open][data-session-id="${state.a}"]`).count(), 0);
   await page.locator('.history-entry h3').getByText('Бета проект', {exact:true}).waitFor();
   await open(state.b);
   assert.ok(!(await api('snapshot')).state.uploaded_files.some(f=>f.name === 'browser-image.png'));
   await nav('settings'); await page.locator('[data-settings-tab=workspace]').click();
   await page.locator('.live-policy-list code').getByText('class:net', {exact:true}).waitFor();
   await nav('projects');
   await page.getByText(`Текущая политика: ${state.projectId}`, {exact:true}).waitFor();
   const caps = await api('capabilities'); assert.ok(!caps.tools.includes('web_search') && !caps.tools.includes('run_command'));
  }
  assertNoBrowserErrors('after migration browser assertions');
  console.log(`Desktop migration browser ${process.env.B21_PHASE}: OK`);
 } finally { await context.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
