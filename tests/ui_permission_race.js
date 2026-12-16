// Optional Node-only test: compile the UI script and exercise
// the actual permission UI functions with a minimal DOM stub.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const markup = fs.readFileSync(path.join(__dirname, '..', 'web_ui.html'), 'utf8');
const script = fs.readFileSync(path.join(__dirname, '..', 'web', 'static', 'app.js'), 'utf8');
const html = markup + '\n' + script;
assert(markup.includes('/static/app.js'), 'UI script not linked');
new vm.Script(script, {filename: 'app.js'});
assert(html.includes("case 'permission_closed': if(closePermission(e.id)"), 'close events must match IDs');
assert(html.includes('id="imageFile" type="file" multiple'), 'file picker must accept multiple files');
assert(html.includes('id="dropOverlay"'), 'file-drop overlay should be present');
assert(html.includes("api('/api/upload'"), 'browser files should be uploaded to the active chat workspace');
assert(html.includes('record.full_path'), 'uploaded file response paths must be retained');
assert(html.includes('id="savedFilesList"'), 'saved file names and full paths must be shown');
assert(html.includes('full_path:item.full_path'), 'each submitted image must include its full workspace path');
assert(html.includes('attachments:attachmentMetadata'), 'chat submit should send all queued file paths');
assert(html.includes('JSON.stringify({text:effectiveText,images,attachments:attachmentMetadata})'), 'chat submit should send images and all attachments');

const savedStart = html.indexOf('function renderSavedFiles()');
const savedEnd = html.indexOf('function renderSelectedImages()', savedStart);
assert(savedStart >= 0 && savedEnd > savedStart, 'saved-files renderer not found');
const savedNodes = {};
function makeNode(){return {children:[],textContent:'',hidden:false,disabled:false,className:'',append(...items){this.children.push(...items)},replaceChildren(){this.children=[]}}}
for (const id of ['savedFilesArea','savedFilesList','savedFilesCount']) savedNodes[id]=makeNode();
let toggledRecord = null;
const savedContext = vm.createContext({
  state: {uploaded_files:[{name:'report final.pdf',full_path:'C:\\AI Workspace\\chat\\report final.pdf'}]},
  selectedAttachments:[],submitting:false,busy:false,translationBusy:false,uploadingFiles:false,
  $: id => savedNodes[id],document:{createElement:()=>makeNode()},toggleSavedFile:record=>{toggledRecord=record},
});
vm.runInContext(html.slice(savedStart, savedEnd), savedContext);
savedContext.renderSavedFiles();
assert(!savedNodes.savedFilesArea.hidden && savedNodes.savedFilesList.children.length===1, 'all saved uploads should appear in the persistent path list');
const savedRow=savedNodes.savedFilesList.children[0],savedPath=savedRow.children[0].children[1];
assert.strictEqual(savedPath.textContent,'C:\\AI Workspace\\chat\\report final.pdf', 'full path must be visible to the user');
savedRow.children[1].children[1].onclick();
assert.strictEqual(toggledRecord.name,'report final.pdf');

const previewFrom = html.indexOf('function imagePreviewCache(sessionId)');
const previewTo = html.indexOf('async function api(', previewFrom);
assert(previewFrom >= 0 && previewTo > previewFrom, 'multi-image preview functions not found');
const previewContext = vm.createContext({
  state: {session_id: 'multi-image-session'},
  sentImagePreviews: new Map(), queuedImagePreviews: [],
});
vm.runInContext(html.slice(previewFrom, previewTo), previewContext);
const attachmentRecords = [
  {name: 'photo-one.png', full_path: 'C:\\AI Workspace\\chat\\photo-one.png'},
  {name: 'report final.pdf', full_path: 'C:\\AI Workspace\\chat\\report final.pdf'},
];
const annotatedText = previewContext.messageTextWithAttachments('Compare this photo and report', attachmentRecords);
assert(annotatedText.includes('photo-one.png') && annotatedText.includes('report final.pdf'), 'actual names of images and other files must be sent');
assert(annotatedText.includes(JSON.stringify(attachmentRecords[0].full_path)) && annotatedText.includes(JSON.stringify(attachmentRecords[1].full_path)), 'all full paths must be sent in the agent message');
const previewCandidate = previewContext.queueImagePreview(annotatedText, ['blob:first', 'blob:second'], 0);
previewContext.reconcileImagePreviews({session_id: 'multi-image-session', messages: [
  {role: 'user', content: annotatedText, has_image: true, image_count: 2},
]});
assert(previewCandidate.bound, 'image preview batch was not attached to its user message');
assert.strictEqual(JSON.stringify(previewContext.imagePreviewFor('multi-image-session', 0)),
                   JSON.stringify(['blob:first', 'blob:second']), 'both image previews must remain associated');

const from = html.indexOf('function closePermission(id)');
const to = html.indexOf('refreshModelReadiness();setInterval(refreshModelReadiness', from);
assert(from >= 0 && to > from, 'permission functions not found');
const fragment = html.slice(from, to);
const elements = {};
function element(id) {
  if (!elements[id]) {
    const active = new Set();
    elements[id] = {textContent: '', classList: {
      add: name => active.add(name), remove: name => active.delete(name), contains: name => active.has(name),
    }};
  }
  return elements[id];
}
const buttons = ['y', 'a', 'b', 'n', 'd'].map(choice => ({dataset: {choice}, hidden: false, disabled: false}));
let resolvePost;
const context = {
  permissionId: null, permissionDeadlineTimer: null,
  $: element,
  document: {
    querySelectorAll: () => buttons,
    querySelector: selector => buttons.find(button => selector.includes('"' + button.dataset.choice + '"')),
  },
  setInterval: () => 1, clearInterval: () => {},
  api: () => new Promise(resolve => {resolvePost = resolve}),
  note: () => {},
  console, assert,
};
vm.createContext(context);
vm.runInContext(fragment, context);
const ev = id => ({id, why: 'test', command: 'python script.py', analysis: {}, choices: ['y', 'n'],
                   expires_at_ms: Date.now() + 1800000});
(async () => {
  const apiStart = script.indexOf('async function api(');
  const apiEnd = script.indexOf('function setVoiceStatus(', apiStart);
  assert(apiStart >= 0 && apiEnd > apiStart);
  const apiContext = vm.createContext({
    CSRF:'test-token', FormData: class FormData {},
    fetch: async () => ({ok:false, status:409, json:async()=>({error:'устарело'})}),
  });
  vm.runInContext(script.slice(apiStart, apiEnd), apiContext);
  await assert.rejects(apiContext.api('/api/permission'), err => err.status === 409 && err.message === 'устарело');
  context.showPermission(ev('old'));
  assert.strictEqual(context.permissionId, 'old');
  const pendingClick = buttons[0].onclick();
  assert.strictEqual(typeof resolvePost, 'function');
  context.showPermission(ev('new'));
  assert.strictEqual(context.closePermission('old'), false);
  assert.strictEqual(context.permissionId, 'new');
  resolvePost({ok: true});
  await pendingClick;
  assert.strictEqual(context.permissionId, 'new', 'late old response closed a newer permission');
  assert(element('permissionOverlay').classList.contains('open'));
  assert.strictEqual(context.closePermission('new'), true);
  assert(!element('permissionOverlay').classList.contains('open'));
  context.api = async () => {const error = new Error('устарело'); error.status = 409; throw error};
  context.showPermission(ev('expired'));
  await buttons[0].onclick();
  assert.strictEqual(context.permissionId, null, '409 должен закрывать устаревшее подтверждение');
  console.log('permission UI syntax and stale-response race: OK; multi-image previews: OK');
})().catch(err => {console.error(err); process.exitCode = 1});
