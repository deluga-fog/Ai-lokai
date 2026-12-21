import { renderMessageText } from '../components/ui.js';
import { state, saveSettings } from '../state/store.js';
import { activityIconId, activityToolLabel, activityStatus, activityStatusLabel, activityElapsed, activityGroups, redactActivityText } from './activity.mjs';
/* Approved Desktop shell -> local B1 adapter. Recovery is read-only; send is never retried. */
const csrf = document.querySelector('meta[name="b1-csrf"]')?.content;
export const desktopLive = Boolean(csrf);
const byId = (id) => document.getElementById(id);
function formatFileSize(value) {
  if (!Number.isFinite(value) || value < 0) return 'размер неизвестен';
  if (value < 1024) return `${value} Б`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} КиБ`;
  return `${(value / (1024 * 1024)).toFixed(1)} МиБ`;
}
const uncertaintyKey = 'b1-main-uncertain-send';
let stagedFiles = []; // File objects stay in memory, scoped to the chat that received each upload.
let snapshot = null, online = false, actionBusy = false, timer = null, polling = false;
let snapshotRead = null;
let lastError = '', permissionInFlight = false, mutation = 0;
let readinessTimer = null, resourceTimer = null, resourceEpoch = 0, resourcesStarted = false;
let providerInfo = null, resourceInfo = null, contextSize = null;
const generationHistory = [];
const chatScrollStorageKey = 'b1-chat-scroll-v1';
const chatScrollLimit = 80;
const composerDraftLimit = 80;
let chatScrollPositions = null;
let draftSaveTimer = null;
let promptWidthObserver = null;
function savePromptDraft(sessionId, value, flush = false) {
  if (!sessionId) return;
  const drafts = state.settings.drafts && typeof state.settings.drafts === 'object' && !Array.isArray(state.settings.drafts)
    ? state.settings.drafts : (state.settings.drafts = {});
  const text = String(value || '').slice(0, 30000);
  delete drafts[sessionId];
  if (text) drafts[sessionId] = text;
  while (Object.keys(drafts).length > composerDraftLimit) delete drafts[Object.keys(drafts)[0]];
  if (draftSaveTimer) clearTimeout(draftSaveTimer);
  if (flush) saveSettings();
  else draftSaveTimer = setTimeout(() => { draftSaveTimer = null; saveSettings(); }, 250);
}
export function persistLiveChatDraft() {
  const prompt = byId('b1-prompt');
  const sessionId = prompt?.dataset.sessionId || snapshot?.state?.session_id;
  if (prompt && sessionId) savePromptDraft(sessionId, prompt.value, true);
}
function restorePromptDraft(prompt, sessionId, previousSessionId = '') {
  if (!prompt || !sessionId || prompt.dataset.sessionId === sessionId) return;
  const previous = previousSessionId || prompt.dataset.sessionId || '';
  if (previous && previous !== sessionId) savePromptDraft(previous, prompt.value, true);
  const drafts = state.settings.drafts || {};
  prompt.value = typeof drafts[sessionId] === 'string' ? drafts[sessionId].slice(0, 30000) : '';
  prompt.dataset.sessionId = sessionId;
  resizePromptField(prompt);
}
function getChatScrollPositions() {
  if (chatScrollPositions) return chatScrollPositions;
  chatScrollPositions = new Map();
  try {
    const stored = JSON.parse(sessionStorage.getItem(chatScrollStorageKey) || '{}');
    for (const [sessionId, position] of Object.entries(stored).slice(-chatScrollLimit)) {
      if (position && Number.isFinite(position.top) && position.top >= 0 && typeof position.atBottom === 'boolean')
        chatScrollPositions.set(sessionId, {top:position.top, atBottom:position.atBottom});
    }
  } catch (_) { /* Scroll restoration is optional; never block the chat. */ }
  return chatScrollPositions;
}
function saveChatScroll(sessionId, top, atBottom) {
  if (!sessionId || !Number.isFinite(top) || top < 0) return;
  const positions = getChatScrollPositions();
  positions.delete(sessionId);
  positions.set(sessionId, {top, atBottom:Boolean(atBottom)});
  while (positions.size > chatScrollLimit) positions.delete(positions.keys().next().value);
  try { sessionStorage.setItem(chatScrollStorageKey, JSON.stringify(Object.fromEntries(positions))); }
  catch (_) { /* In-memory chat positions remain available if sessionStorage is full. */ }
}
function conversationGap(conversation) {
  return Math.max(0, conversation.scrollHeight - conversation.clientHeight - conversation.scrollTop);
}
function conversationAtBottom(conversation) { return conversationGap(conversation) <= 2; }
function visibleConversationAnchor(conversation) {
  const viewport = conversation.getBoundingClientRect();
  const selector = [
    '#b1-history .message-text > *', '#b1-active-details > *',
    '#b1-thought > summary', '#b1-private-thinking > .b1-activity-items',
    '#b1-permission > h2', '#b1-permission > p', '#b1-permission > pre',
    '#b1-permission > .b1-live-permission-actions',
    '.b1-activity-tool > summary', '.b1-activity-tool .b1-live-pre', '.b1-activity-group > summary',
  ].join(',');
  for (const node of conversation.querySelectorAll(selector)) {
    if (node.closest('[hidden]')) continue;
    const rect = node.getBoundingClientRect();
    if (rect.height > 0 && rect.bottom > viewport.top + 1 && rect.top < viewport.bottom - 1)
      return {node, offset:rect.top - viewport.top};
  }
  return null;
}
function rememberConversationAnchor(conversation) {
  conversation._b1ViewAnchor = visibleConversationAnchor(conversation);
}
function preserveConversationAnchor(conversation) {
  const anchor = conversation._b1ViewAnchor;
  if (!anchor?.node?.isConnected) {
    rememberConversationAnchor(conversation);
    return;
  }
  const viewport = conversation.getBoundingClientRect();
  const currentOffset = anchor.node.getBoundingClientRect().top - viewport.top;
  const delta = currentOffset - anchor.offset;
  if (Math.abs(delta) > 1) {
    const zoom = Number.parseFloat(getComputedStyle(document.body).zoom) || 1;
    conversation.scrollTop += delta / zoom;
  }
  rememberConversationAnchor(conversation);
}
function syncReturnToBottom(conversation) {
  const button = byId('b1-return-bottom');
  if (button?.isConnected) button.hidden = conversationAtBottom(conversation);
}
function pinConversationToBottom(conversation) {
  conversation.scrollTop = conversation.scrollHeight;
  conversation._b1LastScrollTop = conversation.scrollTop;
  const sessionId = conversation.dataset.sessionId;
  if (sessionId) saveChatScroll(sessionId, conversation.scrollTop, true);
  rememberConversationAnchor(conversation);
  syncReturnToBottom(conversation);
}
function bindConversationScroll(conversation) {
  if (!conversation || conversation._b1ScrollBound) return;
  conversation._b1ScrollBound = true;
  conversation._b1LastScrollTop = conversation.scrollTop;
  conversation.addEventListener('scroll', () => {
    const sessionId = conversation.dataset.sessionId;
    if (!sessionId) return;
    const top = conversation.scrollTop;
    const moved = Math.abs(top - (Number(conversation._b1LastScrollTop) || 0)) > 1;
    conversation._b1LastScrollTop = top;
    const atBottom = conversationAtBottom(conversation);
    const saved = getChatScrollPositions().get(sessionId);
    saveChatScroll(sessionId, top, !atBottom && saved?.atBottom && !moved ? true : atBottom);
    rememberConversationAnchor(conversation);
    syncReturnToBottom(conversation);
  }, {passive:true});
  if (typeof ResizeObserver !== 'function') return;
  const observer = new ResizeObserver(() => {
    const sessionId = conversation.dataset.sessionId;
    if (!sessionId) return;
    const saved = getChatScrollPositions().get(sessionId);
    if (saved?.atBottom) {
      requestAnimationFrame(() => {
        if (conversation.isConnected && conversation.dataset.sessionId === sessionId
            && getChatScrollPositions().get(sessionId)?.atBottom) pinConversationToBottom(conversation);
      });
    } else {
      preserveConversationAnchor(conversation);
      saveChatScroll(sessionId, conversation.scrollTop, false);
      syncReturnToBottom(conversation);
    }
  });
  observer.observe(conversation);
  const composer = byId('b1-composer');
  const content = byId('content');
  if (composer) observer.observe(composer);
  if (content) observer.observe(content);
  conversation._b1ResizeObserver = observer;
}
function beginConversationUpdate(conversation, sessionId) {
  const previousSession = conversation.dataset.sessionId || '';
  const sameSession = previousSession === sessionId;
  if (previousSession && !sameSession)
    saveChatScroll(previousSession, conversation.scrollTop, conversationAtBottom(conversation));
  const top = conversation.scrollTop;
  const savedPosition = getChatScrollPositions().get(sessionId);
  const movedSinceScroll = Math.abs(top - (Number(conversation._b1LastScrollTop) || 0)) > 1;
  const follow = sameSession ? conversationAtBottom(conversation)
    || (savedPosition?.atBottom === true && !movedSinceScroll) : savedPosition?.atBottom === true;
  conversation.dataset.sessionId = sessionId;
  return {sameSession, top, follow};
}
function finishConversationUpdate(conversation, sessionId, update) {
  const saved = getChatScrollPositions().get(sessionId);
  if (update.sameSession) {
    if (update.follow) pinConversationToBottom(conversation);
    else conversation.scrollTop = update.top;
  } else if (saved) {
    if (saved.atBottom) pinConversationToBottom(conversation);
    else conversation.scrollTop = saved.top;
  } else pinConversationToBottom(conversation);
  conversation._b1LastScrollTop = conversation.scrollTop;
  const atBottom = conversationAtBottom(conversation);
  saveChatScroll(sessionId, conversation.scrollTop, atBottom);
  rememberConversationAnchor(conversation);
  syncReturnToBottom(conversation);
}
export function liveTelemetry() {
  const active = snapshot?.active;
  if (active && Number.isFinite(active.elapsed_seconds) && !Number.isFinite(active._observed)) active._observed = performance.now();
  const elapsed = active && Number.isFinite(active._observed) ? active.elapsed_seconds + (performance.now()-active._observed)/1000 : null;
  return {provider:providerInfo, resources:resourceInfo, snapshot, elapsed, contextSize, generationHistory};
}
export async function saveGenerationOptions(options) {
  const result = await api('set_generation_options', {options});
  if (snapshot?.state) {
    snapshot.state.generation_options = result.generation_options;
    snapshot.state.generation_limit = result.generation_options.max_tokens;
  }
  notifyTelemetry();
}
export async function saveLocalConnection(base_url, model) {
  const result = await api('set_connection', {base_url, model});
  if (snapshot?.state) snapshot.state.connection = {...snapshot.state.connection,
    local_base_url:result.connection.base_url, local_model:result.connection.model};
  await checkProvider(); notifyTelemetry();
}
export async function refreshLocalProvider() { await checkProvider(); return providerInfo; }
export async function getLiveArenaStatus() { return (await api('arena_status')).arena; }
export async function saveLiveArenaKey(secret) {
  return api('arena_save_key', {secret, confirmed:true});
}
export async function deleteLiveArenaKey() {
  return api('arena_delete_key', {confirmed:true});
}
export async function configureLiveArena(options) {
  return api('arena_configure', {...options});
}
export async function restoreLiveArenaDefaults() {
  return api('arena_restore_defaults', {confirmed:true});
}
export async function getLiveDesktopModules() { return api('modules_status'); }
export async function setLiveDesktopModule(module_id, enabled) {
  return api('modules_set_enabled', {module_id, enabled, confirmed:true});
}
export async function restoreLiveDesktopModules() {
  return api('modules_restore_defaults', {confirmed:true});
}
export async function stopLiveTurn() {
  const active = snapshot?.active;
  if (!online || actionBusy || !active?.request_id) throw new Error('Нет доступного активного хода.');
  await api('stop', {request_id:active.request_id});
}
export async function saveWorkspaceRoot(root) {
  const result = await api('set_workspace_root', {root});
  if (snapshot?.state) snapshot.state.default_workspace_root = result.root;
  notifyTelemetry();
}
export async function updatePermissionPolicy(operation, effect = '', rule = '') {
  const result = await api('update_permission_policy', {operation, effect, rule});
  if (snapshot?.state) snapshot.state.permission_policy = result.permission_policy;
  notifyTelemetry();
  return result.permission_policy;
}
export async function saveSessionComponents(disabled) {
  const result = await api('set_session_components', {session_id:snapshot?.state?.session_id, disabled});
  snapshot.state.disabled_components = result.disabled_components;
  await refreshSnapshot();
}
export async function setLiveInteractionMode(mode) {
  if (!['Chat', 'Agent'].includes(mode)) throw new Error('Допустимы только режимы Chat и Agent.');
  if (!online || !snapshot?.state?.session_id || actionBusy || auxiliaryBusy() || uncertain())
    throw new Error('Режим чата сейчас нельзя изменить.');
  const session_id = snapshot.state.session_id;
  actionBusy = true; mutation++; lastError = ''; render();
  try {
    const result = await api('set_interaction_mode', {session_id, mode});
    if (snapshot?.state?.session_id === session_id) snapshot.state.interaction_mode = result.interaction_mode;
    return result.interaction_mode;
  } catch (error) { lastError = error.message; throw error; }
  finally { mutation++; actionBusy = false; render(); }
}
export async function setDefaultLiveInteractionMode(mode) {
  if (!['Chat', 'Agent'].includes(mode)) throw new Error('Допустимы только режимы Chat и Agent.');
  const result = await api('set_default_interaction_mode', {mode});
  if (snapshot?.state) snapshot.state.default_interaction_mode = result.default_interaction_mode;
  notifyTelemetry();
  return result.default_interaction_mode;
}
function readSnapshot() {
  if (!snapshotRead) snapshotRead = api('snapshot').finally(() => { snapshotRead = null; });
  return snapshotRead;
}
async function refreshSnapshot() { snapshot = await readSnapshot(); notifyTelemetry(); }
export function resetResourceTimer() {
  resourceEpoch++;
  if (resourceTimer) clearTimeout(resourceTimer);
  resourceTimer = null;
  if (resourcesStarted) scheduleResources(resourceEpoch);
}
function scheduleResources(epoch) {
  resourceTimer = setTimeout(async () => {
    resourceTimer = null;
    await checkResources();
    if (epoch === resourceEpoch) scheduleResources(epoch);
  }, (Number(state.settings.resourceInterval) || 1) * 1000);
}
export async function setGenerationLimit(value) {
  const result = await api('set_generation_limit', {max_tokens:value});
  if (snapshot?.state) snapshot.state.generation_limit = result.max_tokens;
  notifyTelemetry();
}
function notifyTelemetry() { window.dispatchEvent(new Event('b2-telemetry')); }
function notifyWorkspaceChanged(session_id) {
  window.dispatchEvent(new CustomEvent('b1-workspace-changed', {detail:{session_id}}));
}

export async function listLiveProjects() { return api('projects'); }
export async function getLiveContext() {
  if (!online || !snapshot?.state?.session_id) throw new Error('Нет выбранного чата или связи с ядром.');
  return (await api('context', {session_id:snapshot.state.session_id})).context;
}
export async function compactLiveContext() {
  const session_id = snapshot?.state?.session_id;
  if (!online || !session_id) throw new Error('Нет выбранного чата или связи с ядром.');
  if (actionBusy || snapshot?.active || auxiliaryBusy() || uncertain())
    throw new Error('Сжатие недоступно во время операции или пока не проверен неопределённый результат.');
  actionBusy = true; mutation++; render();
  try {
    const result = await api('compact', {session_id});
    await refreshSnapshot();
    return result;
  } finally { mutation++; actionBusy = false; render(); }
}
export async function getLiveSearchDiagnostics() {
  if (!online || !snapshot?.state?.session_id) throw new Error('Нет выбранного чата или связи с ядром.');
  return api('search_diagnostics', {session_id:snapshot.state.session_id});
}
export async function mutateLiveProject(action, fields = {}) {
  if (!online || actionBusy || snapshot?.active || auxiliaryBusy() || uncertain()) throw new Error('Операция сейчас недоступна.');
  actionBusy = true; mutation++; render();
  try { const result = await api(action, fields); await refreshSnapshot(); return result; }
  finally { mutation++; actionBusy = false; render(); }
}
export async function listLiveSessions() { return api('sessions'); }
export async function mutateLiveSession(action, fields = {}) {
  const switchesChat = action === 'select' || action === 'create_history';
  if (!online || actionBusy || (snapshot?.active && !switchesChat) || auxiliaryBusy() || uncertain() || stagedFiles.length)
    throw new Error('Уберите вложения из очереди и проверьте активный запрос и историю.');
  const activeBefore = snapshot?.active || null;
  actionBusy = true; mutation++; render();
  try {
    const result = await api(action, fields);
    if (result.state && snapshot) {
      snapshot.state = result.state;
      snapshot.active = activeBefore;
      if (!activeBefore || !switchesChat) snapshot.terminal = null;
      if (activeBefore && switchesChat) {
        try { snapshot = await api('snapshot'); }
        catch (_) { snapshot.active = activeBefore; }
      }
    }
    return result;
  } finally { mutation++; actionBusy = false; render(); }
}
export async function listLiveCapabilities() { return (await api('capabilities')).capabilities; }
export async function listLiveLocalModels() { return api('local_models'); }
export async function planLiveLocalModel(name, context_tokens) {
  return api('plan_local_model', {name, context_tokens});
}
export async function setLiveModelDirectory(path) {
  return api('set_local_models_directory', {path});
}
export async function getLiveModelServerStatus() {
  return api('local_model_server_status');
}
export async function startLiveLocalModel(name, options) {
  return api('start_local_model', {name, options});
}
export async function stopLiveLocalModel() {
  return api('stop_local_model');
}
export async function getLiveBlenderStatus(session_id = snapshot?.state?.session_id) {
  if (!session_id) {
    await refreshSnapshot();
    session_id = snapshot?.state?.session_id;
  }
  if (!session_id) throw new Error('Нет выбранного чата.');
  const result = await api('blender_status', {session_id});
  if (snapshot?.state?.session_id === session_id)
    snapshot.state.blender_busy = Boolean(result.blender?.busy);
  notifyTelemetry();
  return result.blender;
}
export async function setLiveBlenderExecutable(session_id, path) {
  return (await api('set_blender_executable', {session_id, path})).blender;
}
export async function setLiveBlenderRenderSettings(session_id, settings) {
  return (await api('set_blender_render_settings', {session_id, settings})).render_settings;
}
export async function getLiveVoiceStatus() {
  const response = await fetch('/api/voice/status', {cache:'no-store'});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
  return result;
}
export async function transcribeLiveVoice(audioData) {
  const response = await fetch('/api/voice/transcribe', {
    method:'POST', headers:{'Content-Type':'application/json', 'X-CSRF-Token':csrf},
    body:JSON.stringify({audio_data:audioData}),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
  return result;
}
export async function synthesizeLiveSpeech(text, voice = '') {
  const response = await fetch('/api/voice/speech', {
    method:'POST', headers:{'Content-Type':'application/json', 'X-CSRF-Token':csrf},
    body:JSON.stringify({text, voice}),
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result.error || `HTTP ${response.status}`);
  }
  const blob = await response.blob();
  if (!blob.size || blob.size > 32 * 1024 * 1024) throw new Error('Локальная модель вернула пустой или слишком большой аудиофайл.');
  return blob;
}
export async function listLiveSkills() { return (await api('skills')).skills; }
export async function getLiveSkillDocument(skill_id) { return (await api('skill_document', {skill_id})).document; }
export async function getLiveDictionaryStatus() { return (await api('dictionary_status')).dictionary; }
async function dictionaryMutation(action, fields = {}) {
  if (!online || actionBusy || snapshot?.active || auxiliaryBusy() || uncertain())
    throw new Error('Дождитесь завершения текущего действия и проверки состояния чата.');
  actionBusy = true; mutation++; render();
  try {
    const result = await api(action, fields);
    await refreshSnapshot();
    return result.dictionary;
  } finally { mutation++; actionBusy = false; render(); }
}
export async function installLiveDictionary(restore = false) {
  return dictionaryMutation('dictionary_install', {confirmed:true, restore});
}
export async function setLiveDictionaryEnabled(enabled) {
  return dictionaryMutation('dictionary_set_enabled', {enabled});
}
export async function uninstallLiveDictionary() {
  return dictionaryMutation('dictionary_uninstall', {confirmed:true});
}
export async function lookupLiveDictionary(query) {
  return (await api('dictionary_lookup', {query})).result;
}
export async function listLiveWorkspaceFiles(session_id = snapshot?.state?.session_id) {
  return api('workspace_files', {session_id});
}
export async function readLiveWorkspaceFile(session_id, path) {
  return (await api('workspace_file', {session_id, path})).file;
}
async function api(action, fields = {}) {
  const response = await fetch('/api/b1', {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
    body: JSON.stringify({action, ...fields}),
  });
  const result = await response.json();
  if (!response.ok || !result.ok) throw new Error(result.error?.message || result.error || 'Ошибка сервера');
  return result;
}
function uncertain() { return Boolean(sessionStorage.getItem(uncertaintyKey)); }
function auxiliaryBusy() {
  return Boolean(snapshot?.state?.voice_busy || snapshot?.state?.blender_busy);
}
function statusText() {
  if (!online) return 'Нет связи с ядром. Восстанавливаем состояние без повторной отправки.';
  if (uncertain()) return 'Неизвестен результат отправки или загрузки. Проверьте историю и сохранённые файлы; автоматического повтора не будет.';
  if (lastError) return lastError;
  if (snapshot?.active) return 'Запрос выполняется · восстановление состояния включено';
  if (snapshot?.state?.voice_busy) return 'Выполняется операция голосового сервиса.';
  if (snapshot?.state?.blender_busy) return 'Выполняется подтверждённая операция Blender.';
  const terminal = snapshot?.terminal;
  if (terminal && terminal.session_id === snapshot.state.session_id)
    return `Завершение: ${terminal.status} · ${terminal.finish_reason}`;
  return 'Локальное ядро подключено · готовность модели проверяется при отправке';
}
function renderActiveTaskDock(elapsed) {
  const dock = byId('b1-task-dock');
  if (!dock) return;
  const active = snapshot?.active;
  const selectedSessionId = snapshot?.state?.session_id;
  const visibleOutsideSource = state.page !== 'chat' || active?.session_id !== selectedSessionId;
  if (!active?.request_id || !visibleOutsideSource) {
    if (!dock.hidden || dock.childElementCount) {
      dock.hidden = true;
      dock.replaceChildren();
      delete dock.dataset.requestId;
    }
    return;
  }
  dock.hidden = false;
  if (dock.dataset.requestId !== active.request_id) {
    dock.dataset.requestId = active.request_id;
    const session = (snapshot?.state?.sessions || []).find(item => item.id === active.session_id);
    const article = document.createElement('section'); article.className = 'b1-task-card';
    const header = document.createElement('div'); header.className = 'b1-task-header';
    const heading = document.createElement('div');
    const kicker = document.createElement('span'); kicker.className = 'b1-task-kicker'; kicker.textContent = 'АКТИВНАЯ ЗАДАЧА';
    const title = document.createElement('strong'); title.className = 'b1-task-title';
    title.textContent = session?.title || `Чат · ${String(active.session_id || '').slice(0, 8)}`;
    heading.append(kicker, title);
    const stateBlock = document.createElement('div'); stateBlock.className = 'b1-task-state-block';
    const status = document.createElement('span'); status.className = 'b1-task-status'; status.setAttribute('role', 'status');
    const elapsedNode = document.createElement('small'); elapsedNode.className = 'b1-task-elapsed'; elapsedNode.setAttribute('aria-live', 'off');
    stateBlock.append(status, elapsedNode);
    const actions = document.createElement('div'); actions.className = 'b1-task-actions';
    const open = document.createElement('button'); open.type = 'button'; open.className = 'button-quiet';
    open.dataset.b1TaskOpen = 'true'; open.dataset.sessionId = active.session_id; open.dataset.requestId = active.request_id;
    open.textContent = 'Открыть исходный чат';
    const stop = document.createElement('button'); stop.type = 'button'; stop.className = 'button-quiet b1-task-stop';
    stop.dataset.b1TaskStop = 'true'; stop.dataset.requestId = active.request_id; stop.textContent = 'Остановить задачу';
    actions.append(open, stop);
    header.append(heading, stateBlock, actions);
    const details = document.createElement('details'); details.className = 'b1-task-details';
    const summary = document.createElement('summary'); summary.textContent = 'Список действий, reasoning и вывод';
    const tools = document.createElement('div'); tools.className = 'b1-task-tools';
    const reasoningBlock = document.createElement('section'); reasoningBlock.className = 'b1-task-reasoning'; reasoningBlock.hidden = true;
    const reasoningTitle = document.createElement('h3'); reasoningTitle.textContent = 'Текст reasoning от провайдера';
    const reasoning = document.createElement('pre'); reasoning.className = 'b1-task-reasoning-text';
    reasoningBlock.append(reasoningTitle, reasoning);
    const answerBlock = document.createElement('div'); answerBlock.className = 'b1-task-answer-block'; answerBlock.hidden = true;
    const answerTitle = document.createElement('h3'); answerTitle.textContent = 'Текущий ответ';
    const answer = document.createElement('pre'); answer.className = 'b1-task-answer';
    answerBlock.append(answerTitle, answer);
    const empty = document.createElement('p'); empty.className = 'b1-task-empty';
    empty.textContent = 'Ожидание событий ядра. Проценты выполнения не оцениваются.';
    details.append(summary, tools, reasoningBlock, answerBlock, empty);
    article.append(header, details);
    dock.replaceChildren(article);
    dock._taskSessionTitle = title;
    dock._taskStatus = status;
    dock._taskElapsed = elapsedNode;
    dock._taskOpen = open;
    dock._taskStop = stop;
    dock._taskDetails = details;
    dock._taskTools = tools;
    dock._taskReasoningBlock = reasoningBlock;
    dock._taskReasoning = reasoning;
    dock._taskAnswerBlock = answerBlock;
    dock._taskAnswer = answer;
    dock._taskEmpty = empty;
    dock.dataset.detailKey = '';
  }
  const currentSession = (snapshot?.state?.sessions || []).find(item => item.id === active.session_id);
  if (dock._taskSessionTitle) dock._taskSessionTitle.textContent = currentSession?.title || `Чат · ${String(active.session_id || '').slice(0, 8)}`;
  const reasoningText = typeof active.reasoning === 'string' ? active.reasoning.slice(0, 24000) : '';
  if (dock._taskReasoningBlock) dock._taskReasoningBlock.hidden = !reasoningText.trim();
  if (dock._taskReasoning && dock._taskReasoning.textContent !== reasoningText)
    dock._taskReasoning.textContent = reasoningText;
  const answerText = active.answer ? redactActivityText(String(active.answer).slice(-3000))
    : String(dock._taskAnswer?.textContent || '');
  const currentTool = (active.tools || []).slice().reverse().find(item => item.status === 'running');
  const taskStatus = active.interrupted ? 'Останавливается…'
    : active.permission ? 'Ожидается подтверждение в исходном чате'
    : currentTool ? `${activityToolLabel(currentTool.name)} выполняется`
    : active.model_error ? 'Запрос завершился с ошибкой'
    : answerText ? 'Модель формирует ответ' : 'Модель обрабатывает запрос';
  if (dock._taskStatus && dock._taskStatus.textContent !== taskStatus) dock._taskStatus.textContent = taskStatus;
  if (dock._taskElapsed) dock._taskElapsed.textContent = Number.isFinite(elapsed) ? `${Math.floor(elapsed)} с` : 'время неизвестно';
  const sameChat = snapshot?.state?.session_id === active.session_id;
  if (dock._taskOpen) {
    dock._taskOpen.disabled = !online;
    dock._taskOpen.textContent = sameChat ? 'Перейти в чат' : 'Открыть исходный чат';
    dock._taskOpen.setAttribute('aria-label', sameChat ? 'Перейти в чат с этой задачей' : 'Открыть исходный чат с задачей');
  }
  if (dock._taskStop) {
    dock._taskStop.disabled = !online || active.interrupted === true;
    dock._taskStop.setAttribute('aria-label', `Остановить задачу ${active.request_id}`);
  }
  const tools = (Array.isArray(active.tools) ? active.tools : []).slice(-8);
  const detailKey = JSON.stringify([tools.map(item => [item.id, item.name, item.status, item.result,
    item.elapsed, item.confirmed, item.approval_required, item.activity_segment]), active.permission?.id || '', active.interrupted]);
  if (dock.dataset.detailKey !== detailKey) {
    dock.dataset.detailKey = detailKey;
    const opened = new Set(Array.from(dock._taskTools.querySelectorAll('details[open]'), node => node.dataset.key));
    dock._taskTools.replaceChildren();
    activityGroups(tools).forEach((group, index) => dock._taskTools.append(createActivityGroup(group, index, opened)));
  }
  dock._taskAnswerBlock.hidden = !answerText;
  setPlainText(dock._taskAnswer, answerText);
  dock._taskEmpty.hidden = Boolean(tools.length || reasoningText.trim() || answerText || active.permission);
}
export function liveChatPage() {
  return `<div class="chat-screen" id="b1-chat">
    <div class="chat-header"><div><span class="page-kicker">РАБОЧЕЕ ПРОСТРАНСТВО</span><h1>Чат</h1><p id="b1-mode-description">Выберите Chat или Agent для этого чата.</p></div></div>
    <p class="b1-migration-note" id="b1-migration-note" hidden>Старые вызовы субагента и Reviewer сохранены только как история; автоматическое продолжение отменено владельцем.</p>
    <div class="demo-banner" id="b1-core-warning"><strong>Подключено к ядру</strong><span>Команды и инструменты могут изменять файлы. Workspace не является песочницей ОС.</span></div>
    <div class="b1-live-status" id="b1-provider" role="status">Проверка KoboldCpp…</div>
    <div class="b1-live-status" id="b1-status" role="status">Подключение…</div>
    <button type="button" class="button-quiet b1-live-warning" id="b1-ack" hidden>Я проверил историю и файлы; очистить очередь</button>
    <div class="b1-conversation-frame">
      <div class="b1-conversation-scroll" id="b1-conversation-scroll" role="region" aria-label="Сообщения, действия и подтверждения этого чата" tabindex="0">
        <div class="message-list" id="b1-history" aria-live="polite"></div>
        <div id="b1-active-details"></div>
        <details class="thinking b1-private-thinking" id="b1-thought" hidden data-activity-status="idle">
          <summary>
            <svg viewBox="0 0 24 24" aria-hidden="true"><use href="#i-thinking-brain"></use></svg>
            <span>Активность запроса</span>
            <span id="b1-activity-status" role="status" aria-live="polite"></span>
            <span id="b1-activity-marker" aria-hidden="true"></span>
            <span id="b1-activity-spinner" aria-hidden="true"></span>
          </summary>
          <p class="b1-activity-disclaimer">Здесь показан только текст reasoning, фактически полученный от провайдера в текущем ходе.</p>
          <section class="b1-reasoning-block" id="b1-reasoning-block" hidden aria-label="Текст reasoning от провайдера">
            <h3>Текст reasoning от провайдера</h3>
            <pre class="b1-live-pre" id="b1-reasoning-text"></pre>
          </section>
          <div class="b1-activity-items"></div>
        </details>
        <section class="b1-live-permission" id="b1-permission" hidden aria-live="assertive" aria-labelledby="b1-permission-title">
          <h2 id="b1-permission-title">Требуется подтверждение действия</h2><p id="b1-why"></p><pre id="b1-command"></pre><pre id="b1-risk"></pre>
          <p>Ничего не выполнено до вашего решения. Разрешённое действие не изолировано операционной системой.</p>
          <div class="b1-live-permission-actions"><button type="button" id="b1-deny" class="button-quiet">Отклонить</button><button type="button" id="b1-allow" class="button-quiet">Разрешить один раз</button></div>
        </section>
      </div>
      <button type="button" class="b1-return-bottom" id="b1-return-bottom" hidden aria-label="Перейти к последнему сообщению и действиям" title="К последнему сообщению"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v16m-7-7 7 7 7-7"/></svg></button>
    </div>
    <div class="composer-wrap"><form id="b1-composer" class="interactive-composer" aria-label="Сообщение в чат">
      <div class="b1-editor-row">
        <textarea id="b1-prompt" rows="2" maxlength="30000" placeholder="Напишите сообщение…" aria-label="Текст сообщения"></textarea>
        <div class="b1-editor-submit">
          <button type="submit" id="b1-send" class="send-button" aria-label="Отправить сообщение" title="Отправить"><svg aria-hidden="true"><use href="#i-arrow"></use></svg></button>
          <button type="button" id="b1-stop" class="button-quiet" disabled hidden aria-label="Остановить текущий запрос">Остановить</button>
        </div>
      </div>
      <div class="b1-editor-tools" role="group" aria-label="Параметры редактора">
        <button type="button" id="b1-editor-wrap" aria-pressed="true" title="Переключить перенос строк в редакторе">Перенос строк: включён</button>
        <button type="button" id="b1-editor-expand" aria-pressed="false" title="Развернуть редактор (Ctrl+Shift+F)">Развернуть редактор</button>
      </div>
      <div class="b1-file-controls">
        <input type="file" id="b1-file" multiple hidden aria-label="Выбрать файлы для вложения">
        <div id="b1-files" aria-live="polite"></div>
        <details><summary>Файлы, сохранённые в этом чате</summary><div id="b1-saved-files"></div></details>
      </div>
      <div class="b1-composer-footer">
        <div class="b1-composer-left">
          <button type="button" id="b1-attach" class="b1-attach-button" aria-label="Прикрепить файлы" title="Прикрепить файлы"><svg aria-hidden="true"><use href="#i-paperclip"></use></svg></button>
          <select id="b1-interaction-mode" aria-label="Режим чата"><option value="Chat">Chat</option><option value="Agent">Agent</option></select>
        </div>
        <div class="b1-composer-right">
          <select id="b1-model-select" aria-label="Модель" disabled><option value="">Проверяем модели…</option></select>
        </div>
      </div>
    </form><div class="composer-note">Enter отправляет · Shift+Enter переносит · Ctrl+Shift+F — развернуть редактор</div></div>
  </div>`;
}
function setPlainText(node, text) {
  text = String(text || '');
  if (node.textContent === text) return;
  const selection = window.getSelection();
  if (selection && !selection.isCollapsed &&
      (node.contains(selection.anchorNode) || node.contains(selection.focusNode))) return;
  node.textContent = text;
}
let editorExpanded = false;
let promptComposing = false;
function resizePromptField(prompt) {
  if (!prompt?.isConnected) return;
  const composer = byId('b1-composer');
  if (composer?.classList.contains('is-expanded')) {
    prompt.style.height = '';
    prompt.style.overflowY = 'auto';
    return;
  }
  prompt.style.height = 'auto';
  const style = getComputedStyle(prompt);
  const borders = (parseFloat(style.borderTopWidth) || 0) + (parseFloat(style.borderBottomWidth) || 0);
  const viewportMaxHeight = Math.max(80, Math.min((window.innerHeight || 600) * 0.6, 720));
  const configuredMaxHeight = Number.parseFloat(style.maxHeight);
  const maxHeight = Number.isFinite(configuredMaxHeight) && configuredMaxHeight > 0
    ? Math.min(viewportMaxHeight, configuredMaxHeight) : viewportMaxHeight;
  const contentHeight = prompt.scrollHeight + borders;
  prompt.style.height = `${Math.min(contentHeight, maxHeight)}px`;
  prompt.style.overflowY = contentHeight > maxHeight ? 'auto' : 'hidden';
}
function observePromptWidth() {
  promptWidthObserver?.disconnect();
  promptWidthObserver = null;
  const wrapper = document.querySelector('#b1-chat .composer-wrap');
  if (!wrapper || typeof ResizeObserver !== 'function') return;
  let lastWidth = wrapper.getBoundingClientRect().width;
  promptWidthObserver = new ResizeObserver(entries => {
    const width = entries[0]?.contentRect.width;
    if (!Number.isFinite(width) || Math.abs(width - lastWidth) < 0.5) return;
    lastWidth = width;
    requestAnimationFrame(() => resizePromptField(byId('b1-prompt')));
  });
  promptWidthObserver.observe(wrapper);
}
function syncEditorControls() {
  const prompt = byId('b1-prompt');
  const wrap = state.settings.editorWrap !== false;
  const wrapButton = byId('b1-editor-wrap');
  const expandButton = byId('b1-editor-expand');
  const composer = byId('b1-composer');
  prompt?.classList.toggle('editor-no-wrap', !wrap);
  if (wrapButton) {
    wrapButton.setAttribute('aria-pressed', String(wrap));
    wrapButton.textContent = `Перенос строк: ${wrap ? 'включён' : 'выключен'}`;
  }
  if (expandButton) {
    expandButton.setAttribute('aria-pressed', String(editorExpanded));
    expandButton.textContent = editorExpanded ? 'Свернуть редактор' : 'Развернуть редактор';
    expandButton.title = editorExpanded ? 'Свернуть редактор (Esc)' : 'Развернуть редактор (Ctrl+Shift+F)';
  }
  composer?.classList.toggle('is-expanded', editorExpanded);
  resizePromptField(prompt);
}
function setEditorExpanded(expanded, focus = true) {
  const composer = byId('b1-composer');
  const prompt = byId('b1-prompt');
  if (!composer?.isConnected || !prompt?.isConnected) return;
  editorExpanded = Boolean(expanded);
  syncEditorControls();
  if (focus) prompt.focus({preventScroll:true});
}

function createActivityIcon(name) {
  const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const href = activityIconId(name);
  icon.classList.add('b1-activity-icon'); icon.setAttribute('aria-hidden', 'true');
  icon.setAttribute('viewBox', '0 0 24 24');
  icon.setAttribute('fill', 'none'); icon.setAttribute('stroke', 'currentColor');
  icon.setAttribute('stroke-width', href === '#i-terminal' ? '1.9' : href === '#i-file-view' ? '1.75' : '1.55');
  icon.setAttribute('stroke-linecap', 'round'); icon.setAttribute('stroke-linejoin', 'round');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', href); icon.append(use);
  return icon;
}
function createActivityStatus(status) {
  const badge = document.createElement('span');
  badge.className = `b1-activity-result b1-activity-result--${status}`;
  badge.dataset.status = status;
  const marker = status === 'done' ? '✓ ' : status === 'error' ? '! '
    : status === 'blocked' ? '⊘ ' : status === 'stopped' ? '— ' : '';
  badge.textContent = marker + activityStatusLabel(status);
  return badge;
}
function createActivityTool(tool, key, opened = new Set()) {
  const name = String(tool?.name || 'Инструмент');
  const status = activityStatus(tool?.status);
  const detail = document.createElement('details');
  detail.className = 'b1-activity-tool'; detail.dataset.key = key; detail.dataset.status = status;
  detail.open = opened.has(key);
  const summary = document.createElement('summary');
  summary.append(createActivityIcon(name), document.createTextNode(activityToolLabel(name)));
  summary.append(createActivityStatus(status));
  if (tool?.approval_required === true || tool?.confirmed === true) {
    const confirmed = document.createElement('small'); confirmed.className = 'b1-activity-confirmed';
    confirmed.textContent = tool.confirmed === true ? 'подтверждено в чате' : 'требуется подтверждение в чате';
    summary.append(confirmed);
  }
  const elapsed = activityElapsed(tool);
  if (elapsed) { const time = document.createElement('small'); time.className = 'b1-activity-time'; time.textContent = elapsed; summary.append(time); }
  detail.append(summary);
  const input = name === 'run_agent'
    ? `ЗАДАЧА\n${String(tool?.args?.task || 'Не указана')}`
    : tool?.args && Object.keys(tool.args).length ? JSON.stringify(tool.args, null, 2) : '';
  const output = name === 'run_agent' && tool?.result
    ? `ИСТОРИЧЕСКИЙ РЕЗУЛЬТАТ (не возобновляется)\n${String(tool.result)}` : String(tool?.result || '');
  const changes = (Array.isArray(tool?.fileChanges) ? tool.fileChanges : []).map(change => {
    const title = `${change.action === 'edit' ? 'Изменён' : 'Создан'}: ${String(change.path || 'файл')}`;
    const body = change.action === 'edit' ? String(change.diff || '') : String(change.content || '');
    return `${title}\n${body}${change.truncated ? '\n[содержимое сокращено]' : ''}`;
  });
  const parts = [input, ...changes, String(tool?.streamText || ''), output]
    .filter(Boolean).map(redactActivityText);
  if (parts.length) {
    const pre = document.createElement('pre'); pre.className = 'b1-live-pre';
    setPlainText(pre, parts.join('\n\n')); detail.append(pre);
  }
  return detail;
}
function createActivityGroup(group, groupIndex, opened = new Set()) {
  if (group.items.length === 1) {
    return createActivityTool(group.items[0], `tool-${group.items[0]?.id || groupIndex}`, opened);
  }
  const key = `group-${group.name}-${group.segment}-${groupIndex}`;
  const box = document.createElement('details'); box.className = 'b1-activity-group';
  box.dataset.key = key; box.open = opened.has(key);
  const summary = document.createElement('summary');
  summary.append(createActivityIcon(group.name));
  const plural = group.name === 'run_command' ? 'Выполнены команды'
    : group.name === 'run_tests' ? 'Выполнены проверки'
    : group.name === 'read_file' || group.name === 'workspace_file' ? 'Прочитаны файлы'
    : group.name === 'write_file' ? 'Записаны файлы'
    : group.name === 'web_search' ? 'Выполнены поиски'
    : group.name === 'web_fetch' ? 'Прочитаны страницы'
    : group.name === 'download_file' ? 'Загружены файлы' : 'Выполнено действий';
  summary.append(document.createTextNode(`${plural}: ${group.items.length}`));
  summary.append(createActivityStatus('done'));
  box.append(summary);
  group.items.forEach((tool, index) => box.append(createActivityTool(tool,
    `tool-${tool?.id || `${groupIndex}-${index}`}`, opened)));
  return box;
}
function renderDetails(node, details = {}) {
  const key = JSON.stringify(details || {});
  if (node._detailKey === key) return;
  const opened = new Set(Array.from(node.querySelectorAll('details[open]'), d => d.dataset.key));
  node.replaceChildren(); node._detailKey = key;
  // Model-provided hidden reasoning is intentionally never rendered in Desktop.
  if (details.review) {
    const box = document.createElement('details'); box.dataset.key = 'review'; box.open = opened.has('review');
    const summary = document.createElement('summary'); summary.textContent = 'Архивный результат Reviewer · миграция отменена';
    const pre = document.createElement('pre'); pre.className = 'b1-live-pre'; pre.textContent = redactActivityText(details.review);
    box.append(summary, pre); node.append(box);
  }
  activityGroups(details.tools || []).forEach((group, index) => node.append(createActivityGroup(group, index, opened)));
  const u = details.usage || {};
  const parts = [['prompt_tokens', 'промпт'], ['completion_tokens', 'ответ'], ['total_tokens', 'всего'], ['reasoning_tokens', 'thinking']]
    .filter(([name]) => Number.isInteger(u[name]) && u[name] >= 0).map(([name, label]) => `${label}: ${u[name]}`);
  if (parts.length) {
    const stat = document.createElement('small'); stat.textContent = `Токены провайдера — ${parts.join(' · ')}`;
    node.append(stat);
  }
  const m = details.metrics || {};
  const timing = [];
  if (Number.isFinite(m.elapsed_seconds)) timing.push(`всего ${m.elapsed_seconds.toFixed(2)} с`);
  if (Number.isFinite(m.first_chunk_seconds)) timing.push(`первый фрагмент ${m.first_chunk_seconds.toFixed(2)} с (не TTFT)`);
  if (Number.isFinite(m.approx_generation_tps)) timing.push(`~${m.approx_generation_tps.toFixed(1)} ток/с после первого фрагмента`);
  if (details.finish_reason) timing.push(`завершение: ${details.finish_reason}`);
  if (timing.length) { const p = document.createElement('p'); p.textContent = timing.join(' · '); node.append(p); }
}
async function checkProvider() {
  try {
    const response = await fetch('/api/ready', {cache:'no-store'});
    const data = await response.json();
    providerInfo = data;
    if (data.ready) {
      try { const ctx = await fetch('/api/local-context', {cache:'no-store'}); contextSize = (await ctx.json()).context_size; }
      catch (_) { contextSize = null; }
    } else contextSize = null;
    notifyTelemetry();
    if (byId('b1-provider')) {
      const name = data.provider === 'arena' ? 'Arena' : 'KoboldCpp';
      setPlainText(byId('b1-provider'), data.ready
        ? `${name} доступен${data.model_id ? ' · модель: ' + data.model_id : ''}`
        : (data.message || `${name} недоступен.`));
    }
  } catch (_) {
    providerInfo = {ready:false}; notifyTelemetry();
    if (byId('b1-provider')) setPlainText(byId('b1-provider'), 'Не удалось проверить выбранного провайдера.');
  }
}

function renderChatModelSelector() {
  const select = byId('b1-model-select');
  if (!select) return;
  const models = Array.isArray(providerInfo?.models)
    ? Array.from(new Set(providerInfo.models
        .filter(item => typeof item === 'string' && item.trim() && !/[\u0000-\u001f\u007f]/.test(item))
        .map(item => item.trim().slice(0, 300)))).slice(0, 100)
    : [];
  const connection = snapshot?.state?.connection || {};
  const provider = providerInfo?.provider || connection.provider || 'koboldcpp';
  const current = String(provider === 'arena' ? connection.model : (connection.local_model || connection.model) || '').slice(0, 300);
  const signature = JSON.stringify([Boolean(providerInfo?.ready), provider, current, models]);
  if (select.dataset.modelsKey !== signature) {
    const hadFocus = document.activeElement === select;
    select.dataset.modelsKey = signature;
    select.replaceChildren();
    const addOption = (value, label, {disabled = false, selected = false} = {}) => {
      const option = document.createElement('option');
      option.value = value; option.textContent = label; option.disabled = disabled; option.selected = selected;
      select.append(option);
    };
    if (!models.length) {
      addOption('', providerInfo?.ready ? 'Сервер не сообщил модели' : 'Модель недоступна', {disabled:true, selected:true});
    } else {
      const currentAdvertised = models.includes(current);
      if (!currentAdvertised)
        addOption(current, current ? `${current} · текущая настройка` : 'Выберите модель…', {disabled:!current, selected:true});
      for (const model of models) addOption(model, model, {selected:currentAdvertised && model === current});
    }
    if (hadFocus) select.focus({preventScroll:true});
  }
  select.dataset.currentModel = current;
  select.disabled = !providerInfo?.ready || !models.length || !online || actionBusy
    || Boolean(snapshot?.active) || auxiliaryBusy() || uncertain();
  select.title = provider === 'arena'
    ? 'Реальные модели из Arena API. Изменение будущих запросов требует отдельного подтверждения.'
    : 'Реальные модели выбранного локального API. Выбор изменит только ID будущего запроса после подтверждения; сервер не перезапускается.';
}
async function changeChatModel(select) {
  const model = String(select?.value || '').slice(0, 300);
  const previous = String(select?.dataset.currentModel || '').slice(0, 300);
  if (!select || !model || model === previous) return;
  const models = Array.isArray(providerInfo?.models) ? providerInfo.models : [];
  if (!models.includes(model)) { select.value = previous; return; }
  if (!online || actionBusy || snapshot?.active || auxiliaryBusy() || uncertain() || !snapshot?.state?.connection) {
    select.value = previous; return;
  }
  const connection = snapshot.state.connection;
  const provider = providerInfo?.provider || connection.provider || 'koboldcpp';
  let arenaStatus = null;
  if (provider === 'arena') {
    try {
      arenaStatus = (await api('arena_status')).arena;
      if (arenaStatus?.selected !== true || arenaStatus?.module_enabled !== true)
        throw new Error('Облачный маршрут больше не выбран или отключён.');
    } catch (error) {
      lastError = error?.message || 'Не удалось проверить настройки Arena.';
      select.value = previous; render(); return;
    }
  }
  const message = provider === 'arena'
    ? `Выбрать модель «${model}» для будущих запросов Arena? Следующий запрос может передать текст и контекст внешнему сервису и быть платным. Это действие не отправляет текущий черновик.`
    : `Сохранить model ID «${model}» для будущих локальных запросов? Это не загружает и не заменяет модель, не останавливает и не перезапускает KoboldCpp; неверный ID может быть отклонён сервером. Текущий черновик не отправляется.`;
  if (!window.confirm(message)) { select.value = previous; return; }
  actionBusy = true; mutation++; lastError = ''; render();
  let completed = false;
  const previousSessionId = snapshot.state.session_id;
  try {
    if (provider === 'arena') {
      await api('arena_configure', {
        enabled:true, model,
        max_requests_per_day:arenaStatus.max_requests_per_day,
        max_output_tokens_per_request:arenaStatus.max_output_tokens_per_request,
        max_output_tokens_per_day:arenaStatus.max_output_tokens_per_day,
        usd_reservation_per_request:arenaStatus.usd_reservation_per_request,
        usd_limit_per_turn:arenaStatus.usd_limit_per_turn,
        usd_limit_per_day:arenaStatus.usd_limit_per_day,
        consent_to_external_data:true,
      });
    } else {
      const base_url = String(connection.local_base_url || connection.base_url || '').trim();
      if (!base_url) throw new Error('Не задан адрес локального KoboldCpp.');
      await api('set_connection', {base_url, model});
      if (snapshot?.state?.session_id === previousSessionId)
        snapshot.state.connection = {...connection, local_model:model};
    }
    if (provider === 'arena') await refreshSnapshot();
    await checkProvider();
    completed = true;
    lastError = provider === 'arena'
      ? `Модель Arena сохранена для будущих запросов: ${model}. Черновик не отправлен.`
      : `Model ID сохранён для будущих локальных запросов: ${model}. KoboldCpp не перезапущен.`;
  } catch (error) {
    lastError = error?.message || 'Не удалось изменить модель.';
  } finally {
    if (!completed && select.isConnected) select.value = previous;
    mutation++; actionBusy = false; render();
  }
}

async function checkResources() {
  const live = snapshot?.active?.live_metrics;
  const rate = live && Number.isFinite(live.current_tps) && performance.now() - live._receivedAt < 3000 ? live.current_tps : null;
  generationHistory.push(rate); if (generationHistory.length > 120) generationHistory.shift();
  try {
    const response = await fetch('/api/resources', {cache:'no-store'});
    resourceInfo = await response.json(); notifyTelemetry();
  } catch (_) { resourceInfo = null; notifyTelemetry(); }
}
function setMessageText(node, text) {
  const content = node.querySelector('.message-text');
  text = String(text || '');
  if (content._b1Text === text) return;
  const selection = window.getSelection();
  if (selection && !selection.isCollapsed &&
      (content.contains(selection.anchorNode) || content.contains(selection.focusNode))) return;
  // This is the existing locally bundled, sanitised Markdown renderer from stage A.
  content.innerHTML = renderMessageText(text);
  content._b1Text = text;
}
function article(role, text) {
  const node = document.createElement('article'); node.className = `message ${role === 'user' ? 'user' : 'assistant'}`;
  node.dataset.role = role;
  const avatar = document.createElement('div'); avatar.className = 'message-avatar'; avatar.textContent = role === 'user' ? 'В' : 'A';
  const body = document.createElement('div'); body.className = 'message-body';
  const heading = document.createElement('div'); heading.className = 'message-top';
  const title = document.createElement('strong'); title.textContent = role === 'user' ? 'Вы' : 'Ai-lokai'; heading.append(title);
  const content = document.createElement('div'); content.className = 'message-text';
  const details = document.createElement('div'); details.className = 'b1-message-details';
  body.append(heading, content, details); node.append(avatar, body); setMessageText(node, text); return node;
}
function reconcileHistory(history, messages, active, sessionId) {
  if (history.dataset.session !== sessionId) {
    history.replaceChildren(); history.dataset.session = sessionId; history._messages = null; history._stream = null;
  }
  // During a stream the checkpoint's immutable message array does not change.
  // Update just the live answer instead of walking the entire dialogue.
  if (history._messages === messages) {
    if (active?.answer) {
      if (!history._stream) {
        history.querySelector('.b1-live-empty')?.remove();
        history._stream = article('assistant', active.answer); history._stream.classList.add('b1-message-streaming'); history.append(history._stream);
      } else setMessageText(history._stream, active.answer);
      history._stream?.classList.add('b1-message-streaming');
    } else if (history._stream) { history._stream.remove(); history._stream = null; }
    return;
  }
  const visible = messages.filter(m => m.role === 'user' || m.role === 'assistant');
  const baseCount = visible.length;
  if (active?.answer) visible.push({role:'assistant', content:active.answer});
  for (let i = 0; i < visible.length; i++) {
    const message = visible[i];
    let node = history.children[i];
    if (!node || node.dataset.role !== message.role) {
      const replacement = article(message.role, message.content);
      if (node) history.replaceChild(replacement, node); else history.append(replacement);
      node = replacement;
    } else setMessageText(node, message.content);
    node.classList.toggle('b1-message-streaming', Boolean(active?.answer && i >= baseCount && message.role === 'assistant'));
    renderDetails(node.querySelector('.b1-message-details'), message.details || {});
  }
  while (history.children.length > visible.length) history.lastElementChild.remove();
  history._messages = messages;
  history._stream = active?.answer ? history.children[baseCount] : null;
  if (!visible.length) {
    const empty = document.createElement('div'); empty.className = 'b1-live-empty';
    empty.textContent = 'Новый чат. Напишите сообщение.'; history.append(empty);
  }
}

function reconcileSessions(container, sessions, selected, locked, archiveLocked = locked) {
  if (!container) return;
  const available = Array.isArray(sessions) ? sessions.filter(item => item.archived !== true) : [];
  const recent = available.slice(0, 8);
  if (selected && !recent.some(item => item.id === selected)) {
    const current = available.find(item => item.id === selected);
    if (current) recent.push(current);
  }
  const key = JSON.stringify(recent.map(item => [item.id, item.preview, item.title]));
  if (container._sessionsKey === key && container._selected === selected
      && container._locked === locked && container._archiveLocked === archiveLocked) return;
  container._sessionsKey = key; container._selected = selected;
  container._locked = locked; container._archiveLocked = archiveLocked;
  const existing = new Map(Array.from(container.children, node => [node.dataset.b1SessionRow, node]));
  for (let i = 0; i < recent.length; i++) {
    const item = recent[i];
    let row = existing.get(item.id);
    if (!row) {
      row = document.createElement('div'); row.className = 'b1-session-row';
      row.dataset.b1SessionRow = item.id;
      const button = document.createElement('button'); button.type = 'button';
      button.className = 'button-quiet'; button.dataset.b1Session = item.id;
      const menu = document.createElement('details'); menu.className = 'b1-session-menu';
      const summary = document.createElement('summary'); summary.textContent = '⋯';
      summary.setAttribute('aria-label', `Меню чата: ${item.title || item.preview || 'Новый чат'}`);
      const menuContent = document.createElement('div'); menuContent.className = 'b1-session-menu-content';
      const archive = document.createElement('button'); archive.type = 'button';
      archive.dataset.historyAction = 'archive'; archive.dataset.sessionId = item.id;
      archive.textContent = 'Архивировать';
      menuContent.append(archive); menu.append(summary, menuContent); row.append(button, menu);
    }
    const button = row.querySelector('[data-b1-session]');
    const archive = row.querySelector('[data-history-action="archive"]');
    const title = item.title || item.preview || 'Новый чат';
    if (button.textContent !== title) button.textContent = title;
    button.title = title;
    button.setAttribute('aria-label', `Открыть чат: ${title}`);
    const current = String(item.id === selected);
    if (button.getAttribute('aria-current') !== current) button.setAttribute('aria-current', current);
    if (button.disabled !== locked) button.disabled = locked;
    row.querySelector('.b1-session-menu > summary')?.setAttribute('aria-label', `Меню чата: ${title}`);
    if (archive) {
      archive.dataset.sessionId = item.id;
      archive.setAttribute('aria-label', `Архивировать чат: ${title}`);
      archive.disabled = archiveLocked;
    }
    if (container.children[i] !== row) container.insertBefore(row, container.children[i] || null);
    existing.delete(item.id);
  }
  for (const row of existing.values()) row.remove();
  if (!container.children.length) {
    const empty = document.createElement('span');
    empty.className = 'sidebar-recent-empty';
    empty.textContent = 'Пока нет чатов';
    container.append(empty);
  } else container.querySelector('.sidebar-recent-empty')?.remove();
}
function renderPermissionPanel(permission) {
  const panel = byId('b1-permission');
  if (!panel) return;
  panel.hidden = !permission;
  if (!permission) return;
  setPlainText(byId('b1-why'), redactActivityText(permission.why || ''));
  setPlainText(byId('b1-command'), redactActivityText(permission.command || ''));
  const analysis = permission.analysis || {};
  const values = [analysis.klass && `Тип: ${analysis.klass}`,
    ...(Array.isArray(analysis.danger) ? analysis.danger.map(x => `Опасность: ${x}`) : []),
    ...(Array.isArray(analysis.sensitive) ? analysis.sensitive.map(x => `Чувствительный путь: ${x}`) : []),
    ...(Array.isArray(analysis.external_targets) ? analysis.external_targets.map(x => `Внешний путь: ${x}`) : [])];
  setPlainText(byId('b1-risk'), redactActivityText(values.filter(Boolean).join('\n')));
  byId('b1-allow').disabled = permissionInFlight || !online || !(permission.choices || []).includes('y');
  byId('b1-deny').disabled = permissionInFlight || !online || !(permission.choices || []).includes('n');
}
function render() {
  notifyTelemetry();
  renderActiveTaskDock(liveTelemetry().elapsed);
  const sessionSwitchLocked = !online || actionBusy || auxiliaryBusy() || uncertain() || stagedFiles.length > 0;
  const newChatButton = document.querySelector('.desktop-sidebar .new-chat');
  if (newChatButton) newChatButton.disabled = sessionSwitchLocked;
  reconcileSessions(byId('b1-sessions'), snapshot?.state?.sessions || [], snapshot?.state?.session_id || '',
    sessionSwitchLocked, sessionSwitchLocked || Boolean(snapshot?.active));
  if (!byId('b1-chat')) return;
  const conversation = byId('b1-conversation-scroll');
  bindConversationScroll(conversation);
  const sessionId = snapshot?.state?.session_id || '';
  restorePromptDraft(byId('b1-prompt'), sessionId, conversation.dataset.sessionId || '');
  syncEditorControls();
  setPlainText(byId('b1-status'), statusText());
  const selectedMode = snapshot?.state?.interaction_mode === 'Agent' ? 'Agent' : 'Chat';
  const modeSelect = byId('b1-interaction-mode');
  if (modeSelect) {
    if (modeSelect.value !== selectedMode) modeSelect.value = selectedMode;
    modeSelect.disabled = !online || actionBusy || auxiliaryBusy() || uncertain();
  }
  setPlainText(byId('b1-mode-description'), selectedMode === 'Chat'
    ? 'Chat: только переписка и поддерживаемые вложения; внешние инструменты не запускаются.'
    : 'Agent: разрешены только включённые для этого чата инструменты и навыки.');
  byId('b1-migration-note').hidden = snapshot?.state?.agent_migration?.delegation_reviewer !== 'owner-cancelled';
  const activeForSelected = snapshot?.active && snapshot.active.session_id === snapshot.state?.session_id
    ? snapshot.active : null;
  const visibleMessages = snapshot?.state?.messages || [];
  const hasConversation = Boolean(activeForSelected || visibleMessages.some(message =>
    message && (message.role === 'user' || message.role === 'assistant')));
  const chat = byId('b1-chat');
  chat.classList.toggle('has-conversation', hasConversation);
  chat.classList.toggle('has-status-alert', !online || Boolean(lastError) || uncertain());
  chat.classList.toggle('has-provider-alert', Boolean(providerInfo && !providerInfo.ready));
  const locked = !online || actionBusy || Boolean(snapshot?.active) || auxiliaryBusy() || uncertain();
  byId('b1-send').disabled = locked;
  byId('b1-send').hidden = Boolean(activeForSelected);
  byId('b1-file').disabled = locked;
  byId('b1-attach').disabled = locked;
  renderChatModelSelector();
  const files = byId('b1-files');
  const fileKey = JSON.stringify(stagedFiles.map(f => [f.full_path, f.vision, f.file.size]));
  if (files._fileKey !== fileKey) {
    files._fileKey = fileKey; files.replaceChildren();
    stagedFiles.forEach((file, index) => {
      const row = document.createElement('div'); row.className = 'b1-file-card';
      const label = document.createElement('span'); label.className = 'b1-file-name';
      label.textContent = `${file.name} · ${formatFileSize(file.file.size)} · ${file.vision ? 'изображение доступно модели' : 'путь к файлу'}`;
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'button-quiet';
      remove.dataset.removeAttachment = String(index); remove.textContent = 'Убрать из сообщения';
      remove.setAttribute('aria-label', `Убрать «${file.name}» из очереди сообщения`);
      row.append(label, remove); files.append(row);
    });
  }
  files.querySelectorAll('button').forEach(button => { button.disabled = actionBusy; });
  const stop = byId('b1-stop');
  stop.disabled = !online || !activeForSelected;
  stop.hidden = !activeForSelected;
  byId('b1-ack').hidden = !uncertain();
  byId('b1-ack').disabled = !online || actionBusy || Boolean(snapshot?.active) || auxiliaryBusy();
  if (!snapshot) return;
  const coreWarning = byId('b1-core-warning');
  coreWarning.hidden = (snapshot.state.messages || []).some(message =>
    message && (message.role === 'user' || message.role === 'assistant'));
  const savedFiles = byId('b1-saved-files');
  const savedKey = JSON.stringify([snapshot.state.session_id, snapshot.state.uploaded_files || []]);
  if (savedFiles._savedKey !== savedKey) {
    savedFiles._savedKey = savedKey; savedFiles.replaceChildren();
    for (const file of snapshot.state.uploaded_files || []) {
      const row = document.createElement('div'); row.textContent = `${file.name || 'Файл'} — ${file.full_path || ''}`; savedFiles.append(row);
    }
    if (!savedFiles.children.length) savedFiles.textContent = 'Нет сохранённых файлов.';
  }
  const scrollUpdate = beginConversationUpdate(conversation, sessionId);
  const history = byId('b1-history');
  reconcileHistory(history, snapshot.state.messages || [], activeForSelected, sessionId);
  let warning = byId('b1-truncated');
  if (activeForSelected?.answer_truncated && !warning) {
    warning = document.createElement('p'); warning.id = 'b1-truncated'; warning.className = 'b1-live-warning';
    warning.textContent = 'Ранний фрагмент потока недоступен. После завершения проверьте историю.';
    byId('b1-status').after(warning);
  } else if (!activeForSelected?.answer_truncated && warning) warning.remove();
  renderDetails(byId('b1-active-details'), {tools:activeForSelected?.tools || [], usage:activeForSelected?.usage || {}});
  const thought = byId('b1-thought');
  const active = activeForSelected;
  const terminal = snapshot.terminal?.session_id === snapshot.state?.session_id ? snapshot.terminal : null;
  const reasoningText = typeof (active ? active.reasoning : terminal?.reasoning) === 'string'
    ? (active ? active.reasoning : terminal.reasoning).slice(0, 24000) : '';
  const hasReasoningText = Boolean(reasoningText.trim());
  const reasoningBlock = byId('b1-reasoning-block');
  const reasoningNode = byId('b1-reasoning-text');
  if (reasoningBlock) reasoningBlock.hidden = !hasReasoningText;
  if (reasoningNode && reasoningNode.textContent !== reasoningText) reasoningNode.textContent = reasoningText;
  const statusNode = byId('b1-activity-status');
  const marker = byId('b1-activity-marker');
  const spinner = byId('b1-activity-spinner');
  let activityStatus = 'idle', activityText = '', markerText = '';
  if (active) {
    if (active.model_error) { activityStatus = 'error'; activityText = 'Ошибка запроса'; markerText = '!'; }
    else if (active.interrupted) { activityStatus = 'stopped'; activityText = 'Ход остановлен'; markerText = '—'; }
    else if (active.permission) { activityStatus = 'waiting'; activityText = 'Ожидается подтверждение в чате'; }
    else {
      activityStatus = 'running';
      const current = (active.tools || []).at(-1);
      if (current?.status === 'running') activityText = `${activityToolLabel(current.name)} выполняется`;
      else if (active.answer) activityText = 'Формируется ответ';
      else activityText = 'Модель обрабатывает запрос';
    }
  } else if (terminal) {
    if (terminal.status === 'completed') { activityStatus = 'success'; activityText = 'Ход завершён успешно'; markerText = '✓'; }
    else if (terminal.status === 'cancelled') { activityStatus = 'stopped'; activityText = 'Ход остановлен'; markerText = '—'; }
    else if (terminal.status === 'failed') { activityStatus = 'error'; activityText = 'Ход завершился с ошибкой'; markerText = '!'; }
    else if (terminal.status === 'incomplete') { activityStatus = 'incomplete'; activityText = 'Ответ завершён не полностью'; markerText = '!'; }
  }
  thought.hidden = !hasReasoningText && !(active && !active.permission) && !terminal;
  const reasoningDisclaimer = thought.querySelector('.b1-activity-disclaimer');
  if (reasoningDisclaimer) reasoningDisclaimer.hidden = !hasReasoningText;
  thought.dataset.activityStatus = activityStatus;
  thought.classList.toggle('is-active', activityStatus === 'running');
  thought.classList.toggle('is-waiting', activityStatus === 'waiting');
  thought.classList.toggle('is-success', activityStatus === 'success');
  thought.classList.toggle('is-error', activityStatus === 'error');
  thought.classList.toggle('is-stopped', activityStatus === 'stopped');
  thought.classList.toggle('is-incomplete', activityStatus === 'incomplete');
  if (statusNode) statusNode.textContent = activityText;
  if (marker) { marker.textContent = markerText; marker.setAttribute('aria-label', activityText); }
  if (spinner) spinner.hidden = activityStatus !== 'running';
  const entries = thought.querySelector('.b1-activity-items');
  if (entries) {
    const opened = new Set(Array.from(entries.querySelectorAll('details[open]'), item => item.dataset.key));
    entries.replaceChildren();
    activityGroups(active?.tools || []).forEach((group, index) => entries.append(createActivityGroup(group, index, opened)));
    if (active?.permission) {
      const approval = document.createElement('p'); approval.className = 'b1-activity-approval';
      approval.textContent = redactActivityText(`Ожидается ваше решение: ${active.permission.why || 'требуется подтверждение операции.'}`);
      entries.append(approval);
    }
    if (active?.model_error) {
      const error = document.createElement('p'); error.className = 'b1-activity-error';
      error.textContent = redactActivityText(active.model_error); entries.append(error);
    }
    if (active?.interrupted) {
      const stopped = document.createElement('p'); stopped.className = 'b1-activity-stopped';
      stopped.textContent = 'Ход остановлен.'; entries.append(stopped);
    }
  }
  renderPermissionPanel(active?.permission);
  finishConversationUpdate(conversation, sessionId, scrollUpdate);
}
function applyEvents(events) {
  const active = snapshot.active;
  for (const event of events) {
    if (event.type === 'reasoning_delta' || event.type === 'reasoning_full') {
      if (typeof event.text === 'string' && event.text) {
        const current = typeof active.reasoning === 'string' ? active.reasoning : '';
        active.reasoning = (current + event.text).slice(0, 24000);
        active.reasoning_available = Boolean(active.reasoning.trim());
      }
    } else if (event.type === 'assistant_delta') {
      const answer = (active.answer || '') + (event.text || '');
      if (answer.length > 1000000) active.answer_truncated = true;
      active.answer = answer.slice(-1000000);
    } else if (event.type === 'generation_usage') {
      active.usage = {...(active.usage || {}), ...Object.fromEntries(['prompt_tokens','completion_tokens','total_tokens','reasoning_tokens']
        .filter(key => Number.isInteger(event[key]) && event[key] >= 0).map(key => [key,event[key]]))};
    } else if (event.type === 'generation_live_metrics') {
      active.live_metrics = {completion_tokens:event.completion_tokens, current_tps:event.current_tps, _receivedAt:performance.now()};
    } else if (event.type === 'tool_start') {
      active.tools = [...(active.tools || []), {id:event.id, name:event.name, args:event.args, status:'running',
        started_at:performance.now(), activity_segment:Number.isInteger(active.activity_segment) ? active.activity_segment : 0}];
    } else if (event.type === 'tool_end') {
      const tool = (active.tools || []).find(item => item.id === event.id);
      if (tool) {
        tool.status = event.status || 'unknown'; tool.result = event.result || '';
        if (Number.isFinite(event.elapsed) && event.elapsed >= 0) tool.elapsed = event.elapsed;
      }
    } else if (event.type === 'permission_request') {
      const pending = (active.tools || []).at(-1);
      if (pending?.status === 'running') pending.approval_required = true;
      active.activity_segment = (Number.isInteger(active.activity_segment) ? active.activity_segment : 0) + 1;
      active.permission = event;
    } else if (event.type === 'permission_closed' && active.permission?.id === event.id) {
      const pending = (active.tools || []).at(-1);
      if (pending?.approval_required) {
        pending.confirmed = event.approved === true;
        pending.approval_required = false;
      }
      active.permission = null;
    } else if (event.type === 'turn_done') {
      if (event.session_id !== active?.session_id || event.request_id !== active?.request_id) return false;
      if (event.session_id === snapshot.state?.session_id) {
        const messages = snapshot.state.messages || [];
        if (event.history_recovery || !Array.isArray(event.turn_messages) ||
            event.turn_messages[0]?.role !== 'user' || messages.at(-1)?.role !== 'user') return false;
        snapshot.state.messages = [...messages.slice(0, -1), ...event.turn_messages];
      }
      snapshot.state.busy = false;
      const terminalReasoning = typeof event.reasoning === 'string' ? event.reasoning.slice(0, 24000)
        : typeof active?.reasoning === 'string' ? active.reasoning.slice(0, 24000) : '';
      snapshot.terminal = {session_id:event.session_id, request_id:event.request_id,
                           status:event.status, finish_reason:event.finish_reason,
                           reasoning:terminalReasoning,
                           reasoning_available:Boolean(terminalReasoning.trim())};
      snapshot.active = null;
      notifyWorkspaceChanged(event.session_id);
      return true;
    }
  }
  return true;
}
async function poll() {
  if (polling) return;
  timer = null;
  polling = true;
  const version = mutation;
  try {
    let next = null;
    if (!online || !snapshot) {
      next = await readSnapshot();
    } else if (snapshot.active) {
      const result = await api('events', {session_id:snapshot.active.session_id,
        request_id:snapshot.active.request_id, after:snapshot.cursor});
      if (version === mutation && !actionBusy) {
        if (applyEvents(result.events)) snapshot.cursor = result.cursor;
        else next = await api('snapshot');
      }
    } else {
      const result = await api('watch');
      if (result.session_id !== snapshot.state.session_id || result.active || result.cursor !== snapshot.cursor ||
          Boolean(result.voice_busy) !== Boolean(snapshot.state.voice_busy) ||
          Boolean(result.blender_busy) !== Boolean(snapshot.state.blender_busy)) next = await api('snapshot');
    }
    if (version === mutation && !actionBusy) {
      if (next) snapshot = next;
      online = true;
    }
  } catch (_) {
    if (version === mutation) online = false;
  } finally {
    polling = false; render(); timer = setTimeout(poll, online ? (snapshot?.active ? 250 : 1000) : 1000);
  }
}

export function mountLiveChat() {
  if (!desktopLive) return;
  render();
  observePromptWidth();
  checkProvider();
  if (!readinessTimer) readinessTimer = setInterval(checkProvider, 10000);
  if (!resourcesStarted) { resourcesStarted = true; checkResources(); scheduleResources(resourceEpoch); }
  if (!polling && !timer) poll();
}
async function operation(action, fields = {}) {
  const switchesChat = action === 'create' || action === 'select';
  if (!online || actionBusy || (snapshot?.active && !switchesChat) || auxiliaryBusy() || uncertain() || stagedFiles.length) return false;
  const activeBefore = snapshot?.active || null;
  actionBusy = true; mutation++; lastError = ''; render();
  let completed = false;
  try {
    const result = await api(action, fields);
    if (result.state) {
      snapshot.state = result.state;
      snapshot.active = activeBefore;
      if (!activeBefore || !switchesChat) snapshot.terminal = null;
      if (activeBefore && switchesChat) {
        try { snapshot = await api('snapshot'); }
        catch (_) { snapshot.active = activeBefore; }
      }
      completed = true;
    }
  } catch (error) { lastError = error.message; }
  finally { mutation++; online = completed; actionBusy = false; render(); }
  return completed;
}
export async function newLiveChat() { await operation('create'); }

async function uploadChatFiles(fileList) {
  const chosen = Array.from(fileList || []);
  if (!chosen.length || !online || actionBusy || snapshot?.active || auxiliaryBusy() || uncertain() || !snapshot?.state?.session_id) return;
  const queuedBytes = stagedFiles.reduce((total, item) => total + (Number(item.file?.size) || 0), 0);
  const chosenBytes = chosen.reduce((total, file) => total + (Number(file.size) || 0), 0);
  if (chosen.length + stagedFiles.length > 20 || chosen.some(file => file.size > 25 * 1024 * 1024)
      || chosenBytes + queuedBytes > 100 * 1024 * 1024) {
    lastError = 'Лимит вложений в сообщении: 20 файлов, 25 МБ на файл, 100 МБ всего.'; render(); return;
  }
  const sid = snapshot.state.session_id;
  if (stagedFiles.some(file => file.session_id !== sid)) {
    lastError = 'Очередь относится к другому чату. Уберите вложения перед переключением.'; render(); return;
  }
  actionBusy = true; mutation++; lastError = ''; render();
  let requestSent = false;
  try {
    const form = new FormData(); chosen.forEach(file => form.append('files', file, file.name));
    // A write is never retried after its outcome becomes ambiguous.
    sessionStorage.setItem(uncertaintyKey, 'upload');
    requestSent = true;
    const response = await fetch('/api/b1-upload', {
      method:'POST', headers:{'X-CSRF-Token':csrf, 'X-Desktop-Session':sid}, body:form,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      // These responses are issued before the server writes any selected file.
      if ([400, 403, 409].includes(response.status)) {
        sessionStorage.removeItem(uncertaintyKey);
        lastError = data.error || `Загрузка не выполнена (HTTP ${response.status}).`;
        online = true;
        return;
      }
      throw new Error('Неизвестный результат загрузки. Проверьте сохранённые файлы; повтора не будет.');
    }
    if (data.session_id !== sid || !Array.isArray(data.files))
      throw new Error('Неизвестный результат загрузки. Проверьте сохранённые файлы; повтора не будет.');
    sessionStorage.removeItem(uncertaintyKey);
    for (const record of data.files) {
      const file = chosen[record.index]; if (!file || !record.full_path) continue;
      const existingImages = stagedFiles.filter(item => item.vision);
      const vision = !!record.mime_type && snapshot?.state?.vision_enabled && snapshot?.state?.allow_images !== false
        && file.size <= 12 * 1024 * 1024 && existingImages.length < 10
        && existingImages.reduce((total, item) => total + item.file.size, 0) + file.size <= 40 * 1024 * 1024;
      stagedFiles.push({session_id:sid, file, name:record.actual_name, full_path:record.full_path,
        mime_type:record.mime_type, vision});
    }
    lastError = data.failed?.length
      ? `Не удалось сохранить файлов: ${data.failed.length}.`
      : data.session_metadata_saved === false
        ? 'Файлы записаны, но список не удалось сохранить в истории чата.' : '';
    await refreshSnapshot();
    if (data.files.length) notifyWorkspaceChanged(sid);
  } catch (error) {
    if (requestSent && uncertain()) {
      online = false;
      lastError = 'Неизвестен результат загрузки. Проверьте историю и папку этого чата; автоматически повторять запрос нельзя.';
    } else {
      online = false;
      lastError = error?.message || 'Не удалось загрузить файлы. Проверьте соединение с ядром.';
    }
  } finally { mutation++; actionBusy = false; render(); }
}
if (desktopLive) {
  document.addEventListener('selectionchange', () => { if (snapshot) render(); });
  document.addEventListener('submit', async (event) => {
    if (event.target.id !== 'b1-composer') return;
    event.preventDefault();
    const prompt = byId('b1-prompt'), text = prompt.value.trim();
    if ((!text && !stagedFiles.length) || !online || actionBusy || snapshot?.active || auxiliaryBusy() || uncertain() || !snapshot?.state?.session_id) return;
    const sessionId = snapshot.state.session_id;
    if (stagedFiles.some(file => file.session_id !== sessionId)) { lastError = 'Очередь относится к другому чату. Уберите вложения, прежде чем продолжить.'; render(); return; }
    snapshot.terminal = null;
    actionBusy = true; mutation++; lastError = ''; render();
    let completed = false;
    try {
      const attachments = stagedFiles.map(file => ({name:file.name, full_path:file.full_path}));
      const images = [];
      for (const item of stagedFiles.filter(file => file.vision)) {
        const data = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.onerror = () => reject(new Error('Ошибка чтения изображения')); reader.readAsDataURL(item.file); });
        const comma = data.indexOf(','); if (comma < 0) throw new Error('Ошибка чтения изображения');
        images.push({name:item.name, full_path:item.full_path, type:item.mime_type, data:data.slice(comma + 1)});
      }
      // Persist before issuing the request. If the response is lost, never send again.
      sessionStorage.setItem(uncertaintyKey, 'send');
      const result = await api('send', {session_id:sessionId, text, attachments, images});
      sessionStorage.removeItem(uncertaintyKey); stagedFiles = []; savePromptDraft(sessionId, '', true); prompt.value = ''; resizePromptField(prompt);
      snapshot.state.messages = [...(snapshot.state.messages || []), {role:'user', content:text}];
      snapshot.state.busy = true;
      snapshot.active = {session_id:result.session_id, request_id:result.request_id,
                         answer:'', reasoning_available:false, permission:null, elapsed_seconds:0, _observed:performance.now()};
      snapshot.cursor = result.event_cursor;
      snapshot.terminal = null;
      const session = (snapshot.state.sessions || []).find(item => item.id === result.session_id);
      if (session) session.preview = text.replace(/\s+/g, ' ').trim().slice(0, 30);
      // The list changed in place; reconcile only its changed text on next render.
      const sessions = byId('b1-sessions'); if (sessions) sessions._sessionsKey = null;
      completed = true;
    } catch (_) { /* Unknown outcome: only a read-only snapshot can recover it. */ }
    finally { mutation++; online = completed; actionBusy = false; render(); }
  });
  document.addEventListener('change', event => {
    const target = event.target;
    if (target.id === 'b1-interaction-mode') {
      const mode = target.value;
      if (['Chat', 'Agent'].includes(mode)) void setLiveInteractionMode(mode).catch(() => {});
      return;
    }
    if (target.id === 'b1-model-select') { void changeChatModel(target); return; }
    if (target.id !== 'b1-file') return;
    const chosen = Array.from(target.files || []); target.value = '';
    void uploadChatFiles(chosen);
  });
  document.addEventListener('input', event => {
    if (event.target.id !== 'b1-prompt') return;
    const conversation = byId('b1-conversation-scroll');
    const sessionId = event.target.dataset.sessionId || snapshot?.state?.session_id || '';
    const follow = conversation?.isConnected && conversationAtBottom(conversation);
    if (follow && sessionId) saveChatScroll(sessionId, conversation.scrollTop, true);
    resizePromptField(event.target);
    savePromptDraft(sessionId, event.target.value);
    if (follow && conversation && sessionId) requestAnimationFrame(() => {
      if (conversation.isConnected && conversation.dataset.sessionId === sessionId
          && getChatScrollPositions().get(sessionId)?.atBottom) pinConversationToBottom(conversation);
    });
  });
  document.addEventListener('compositionstart', event => {
    if (event.target.id === 'b1-prompt') promptComposing = true;
  });
  document.addEventListener('compositionend', event => {
    if (event.target.id === 'b1-prompt') promptComposing = false;
  });
  document.addEventListener('focusout', event => {
    if (event.target.id === 'b1-prompt') persistLiveChatDraft();
  });
  window.addEventListener('pagehide', persistLiveChatDraft);
  window.addEventListener('resize', () => resizePromptField(byId('b1-prompt')), {passive:true});
  document.addEventListener('keydown', event => {
    const form = byId('b1-composer');
    if (event.key === 'Escape' && editorExpanded && form?.isConnected) {
      event.preventDefault(); setEditorExpanded(false); return;
    }
    if (event.ctrlKey && event.shiftKey && (event.code === 'KeyF' || event.key.toLowerCase() === 'f')
        && form?.isConnected) {
      event.preventDefault(); setEditorExpanded(!editorExpanded); return;
    }
    if (event.target.id !== 'b1-prompt' || event.key !== 'Enter'
        || promptComposing || event.isComposing || event.keyCode === 229) return;
    const expanded = form?.classList.contains('is-expanded');
    if (expanded ? event.ctrlKey && !event.shiftKey : !event.shiftKey) {
      event.preventDefault(); form?.requestSubmit();
    }
  });
  document.addEventListener('click', event => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    if (target.closest('#b1-attach') && !actionBusy) byId('b1-file')?.click();
    else if (target.closest('#b1-editor-wrap')) {
      state.settings.editorWrap = state.settings.editorWrap === false;
      saveSettings(); syncEditorControls();
    } else if (target.closest('#b1-editor-expand')) setEditorExpanded(!editorExpanded);
  });
  document.addEventListener('dragover', event => {
    if (!event.target.closest('#b1-composer') || !Array.from(event.dataTransfer?.types || []).includes('Files')) return;
    event.preventDefault(); byId('b1-composer')?.classList.add('drag-over');
  });
  document.addEventListener('dragleave', event => {
    const composer = byId('b1-composer');
    if (composer && !composer.contains(event.relatedTarget)) composer.classList.remove('drag-over');
  });
  document.addEventListener('drop', event => {
    if (!event.target.closest('#b1-composer')) return;
    byId('b1-composer')?.classList.remove('drag-over');
    const files = Array.from(event.dataTransfer?.files || []);
    if (!files.length) return;
    event.preventDefault(); void uploadChatFiles(files);
  });
  document.addEventListener('paste', event => {
    if (event.target.id !== 'b1-prompt') return;
    const clipboard = event.clipboardData;
    const items = Array.from(clipboard?.items || []).filter(item => item.kind === 'file');
    const files = items.map(item => item.getAsFile()).filter(Boolean);
    if (!files.length) files.push(...Array.from(clipboard?.files || []));
    if (!files.length) return; // Leave ordinary text paste to the browser.
    event.preventDefault();
    const prompt = event.target;
    const pastedText = clipboard?.getData('text/plain') || '';
    if (pastedText) {
      const start = Number.isInteger(prompt.selectionStart) ? prompt.selectionStart : prompt.value.length;
      const end = Number.isInteger(prompt.selectionEnd) ? prompt.selectionEnd : prompt.value.length;
      prompt.setRangeText(pastedText, start, end, 'end');
      prompt.dispatchEvent(new Event('input', {bubbles:true}));
    }
    void uploadChatFiles(files);
  });
  document.addEventListener('click', async (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const attachment = target.closest('[data-remove-attachment]');
    if (attachment && !actionBusy) { stagedFiles.splice(Number(attachment.dataset.removeAttachment), 1); render(); return; }
    const session = target.closest('[data-b1-session]');
    const id = target.id;
    if (session && !session.disabled) await operation('select', {session_id:session.dataset.b1Session});
    else if (id === 'b1-return-bottom') {
      const conversation = byId('b1-conversation-scroll');
      if (conversation) pinConversationToBottom(conversation);
    } else if (id === 'b1-ack' && online && !actionBusy && !snapshot?.active) {
      sessionStorage.removeItem(uncertaintyKey); stagedFiles = []; lastError = ''; render();
    } else if (id === 'b1-stop' && online && snapshot?.active) {
      try { await api('stop', {request_id:snapshot.active.request_id}); }
      catch (error) { lastError = error.message; render(); }
    } else if ((id === 'b1-allow' || id === 'b1-deny') && online && snapshot?.active?.permission && !permissionInFlight) {
      const active = snapshot.active, permission = active.permission;
      permissionInFlight = true; render();
      try { await api('permission', {request_id:active.request_id, permission_id:permission.id, choice:id === 'b1-allow' ? 'y' : 'n'}); }
      catch (error) { lastError = error.message; }
      finally { permissionInFlight = false; render(); }
    }
  });
  // Continue read-only polling while navigating demo pages; no generation is started here.
  poll();
}
