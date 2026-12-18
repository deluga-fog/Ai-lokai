import { renderMessageText } from '../components/ui.js';
import { state } from '../state/store.js';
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
let lastError = '', permissionInFlight = false, mutation = 0;
let readinessTimer = null, resourceTimer = null, resourceEpoch = 0, resourcesStarted = false;
let providerInfo = null, resourceInfo = null, contextSize = null;
const generationHistory = [];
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
  if (snapshot?.state) snapshot.state.connection = result.connection;
  await checkProvider(); notifyTelemetry();
}
export async function refreshLocalProvider() { await checkProvider(); return providerInfo; }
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
async function refreshSnapshot() { snapshot = await api('snapshot'); notifyTelemetry(); }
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
  if (!online || actionBusy || snapshot?.active || auxiliaryBusy() || uncertain() || stagedFiles.length) throw new Error('Уберите вложения из очереди и проверьте активный запрос и историю.');
  actionBusy = true; mutation++; render();
  try {
    const result = await api(action, fields);
    if (result.state && snapshot) { snapshot.state = result.state; snapshot.active = null; snapshot.terminal = null; }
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
  return Boolean(snapshot?.state?.translation_busy || snapshot?.state?.voice_busy || snapshot?.state?.blender_busy);
}
function statusText() {
  if (!online) return 'Нет связи с ядром. Восстанавливаем состояние без повторной отправки.';
  if (uncertain()) return 'Неизвестен результат отправки или загрузки. Проверьте историю и сохранённые файлы; автоматического повтора не будет.';
  if (lastError) return lastError;
  if (snapshot?.active) return 'Запрос выполняется · восстановление состояния включено';
  if (snapshot?.state?.translation_busy) return 'Операция локального Web-перевода выполняется.';
  if (snapshot?.state?.voice_busy) return 'Выполняется операция голосового сервиса.';
  if (snapshot?.state?.blender_busy) return 'Выполняется подтверждённая операция Blender.';
  const terminal = snapshot?.terminal;
  if (terminal && terminal.session_id === snapshot.state.session_id)
    return `Завершение: ${terminal.status} · ${terminal.finish_reason}`;
  return 'Локальное ядро подключено · готовность модели проверяется при отправке';
}
export function liveChatPage() {
  return `<div class="chat-screen" id="b1-chat">
    <div class="chat-header"><div><span class="page-kicker">РАБОЧЕЕ ПРОСТРАНСТВО</span><h1>Чат</h1><p id="b1-mode-description">Выберите Chat или Agent для этого чата.</p></div>
    <div class="chat-actions"><div class="b1-mode-switch" role="group" aria-label="Режим чата"><button type="button" data-chat-mode="Chat" aria-pressed="false">Chat</button><button type="button" data-chat-mode="Agent" aria-pressed="false">Agent</button></div><button type="button" class="button-quiet" id="b1-new">Новый чат</button></div></div>
    <p class="b1-migration-note" id="b1-migration-note" hidden>Старые вызовы субагента и Reviewer сохранены только как история; автоматическое продолжение отменено владельцем.</p>
    <div class="demo-banner"><strong>Подключено к ядру</strong><span>Команды и инструменты могут изменять файлы. Workspace не является песочницей ОС.</span></div>
    <div class="b1-live-status" id="b1-provider" role="status">Проверка KoboldCpp…</div>
    <div class="b1-live-status" id="b1-status" role="status">Подключение…</div>
    <button type="button" class="button-quiet b1-live-warning" id="b1-ack" hidden>Я проверил историю и файлы; очистить очередь</button>
    <nav class="b1-live-history" id="b1-sessions" aria-label="История чатов"></nav>
    <div class="message-list" id="b1-history" aria-live="polite"></div>
    <div id="b1-active-details"></div>
    <details class="thinking b1-private-thinking" id="b1-thought" hidden data-activity-status="idle"><summary><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#i-thinking-brain"></use></svg><span>Активность запроса</span><span id="b1-activity-status" role="status" aria-live="polite"></span><span id="b1-activity-marker" aria-hidden="true"></span><span id="b1-activity-spinner" aria-hidden="true"></span></summary><p class="b1-activity-disclaimer">Внутренние рассуждения модели не отображаются. Статус и действия показываются только по событиям текущего хода.</p><div class="b1-activity-items"></div></details>
    <div class="composer-wrap"><form id="b1-composer" class="interactive-composer">
      <textarea id="b1-prompt" rows="2" maxlength="30000" placeholder="Напишите сообщение…" aria-label="Текст сообщения"></textarea>
      <div class="b1-file-controls">
        <input type="file" id="b1-file" multiple hidden aria-label="Выбрать файлы для вложения">
        <div id="b1-files" aria-live="polite"></div>
        <details><summary>Файлы, сохранённые в этом чате</summary><div id="b1-saved-files"></div></details>
      </div>
      <div class="b1-live-actions"><button type="button" id="b1-attach" class="button-quiet b1-attach-button" aria-label="Прикрепить файлы" title="Прикрепить файлы"><svg aria-hidden="true"><use href="#i-attachment"></use></svg><span>Прикрепить</span></button><button type="button" id="b1-stop" class="button-quiet" disabled>Остановить</button>
      <button type="submit" id="b1-send" class="send-button" aria-label="Отправить сообщение">➜</button></div>
    </form><div class="composer-note">Ответы и разрешения обрабатываются локальным ядром</div></div>
    <dialog class="b1-live-dialog" id="b1-permission"><h2>Подтвердите действие</h2><p id="b1-why"></p><pre id="b1-command"></pre><pre id="b1-risk"></pre><p>Проверьте действие. Разрешённое выполнение не изолировано операционной системой.</p><button type="button" id="b1-deny" class="button-quiet">Отклонить</button><button type="button" id="b1-allow" class="button-quiet">Разрешить один раз</button></dialog>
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

function activityIconId(name) {
  if (['run_command', 'run_tests'].includes(name)) return '#i-terminal';
  if (['read_image', 'read_file', 'workspace_file', 'inspect'].includes(name)) return '#i-file-view';
  if (['web_search', 'web_fetch', 'download_file'].includes(name)) return '#i-search';
  return '#i-spark';
}
function activityToolLabel(name) {
  const labels = {
    run_command:'Команда', run_tests:'Проверка', read_image:'Просмотр изображения',
    read_file:'Чтение файла', workspace_file:'Чтение файла', inspect:'Просмотр сцены',
    web_search:'Поиск', web_fetch:'Чтение страницы', download_file:'Загрузка файла',
    write_file:'Запись файла', blender:'Blender', run_agent:'Архивный вызов субагента',
  };
  return labels[name] || String(name || 'Инструмент');
}
function redactActivityText(value) {
  let text = String(value || '');
  // Tool traces are useful diagnostics, but never print likely credential values.
  text = text
    .replace(/\b(Bearer|Basic)\s+[A-Za-z0-9._~+/-]+=*/gi, '$1 [СКРЫТО]')
    .replace(/(["']?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|password|passwd|authorization|cookie|private[_-]?key|credential|token)["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;}\]]+)/gi, '$1"[СКРЫТО]"')
    .replace(/(--(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|password|passwd|token)(?:\s+|=))(?:"[^"]*"|'[^']*'|[^\s]+)/gi, '$1[СКРЫТО]')
    .replace(/\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b/g, '[СКРЫТО: JWT]')
    .replace(/\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9_]{12,}|github_pat_[A-Za-z0-9_]{12,}|AKIA[A-Z0-9]{16}|AIza[0-9A-Za-z_-]{20,}|xox[baprs]-[A-Za-z0-9-]{12,})\b/g, '[СКРЫТЫЙ КЛЮЧ]')
    .replace(/-----BEGIN [A-Z ]*(?:PRIVATE KEY|SECRET)[A-Z ]*-----[\s\S]*?-----END [A-Z ]*(?:PRIVATE KEY|SECRET)[A-Z ]*-----/g, '[СКРЫТЫЙ СЕКРЕТНЫЙ КЛЮЧ]');
  return text;
}
function activityStatus(raw) {
  const value = String(raw || '').toLowerCase();
  if (['done','completed','success'].includes(value)) return 'done';
  if (['error','failed'].includes(value)) return 'error';
  if (['blocked','denied'].includes(value)) return 'blocked';
  if (['stopped','cancelled','canceled','owner-cancelled'].includes(value)) return 'stopped';
  if (value === 'running') return 'running';
  return 'unknown';
}
function activityStatusLabel(status) {
  return ({done:'Успешно', error:'Ошибка', blocked:'Заблокировано',
           stopped:'Остановлено', running:'Выполняется', unknown:'Статус неизвестен'})[status] || 'Статус неизвестен';
}
function activityElapsed(tool) {
  const raw = tool?.elapsed ?? tool?.elapsed_seconds;
  if (typeof raw !== 'number' || !Number.isFinite(raw) || raw < 0) return '';
  return raw < 1 ? `${Math.round(raw * 1000)} мс` : `${raw.toFixed(2)} с`;
}
function activityGroups(tools) {
  const groups = [];
  for (const tool of Array.isArray(tools) ? tools : []) {
    const name = String(tool?.name || 'Инструмент');
    const status = activityStatus(tool?.status);
    const segment = Number.isInteger(tool?.activity_segment) ? tool.activity_segment
      : Number.isInteger(tool?.group_segment) ? tool.group_segment : 0;
    const groupable = status === 'done' && tool?.confirmed !== true && tool?.approval_required !== true;
    const previous = groups.at(-1);
    if (groupable && previous?.groupable && previous.name === name && previous.segment === segment) {
      previous.items.push(tool);
    } else {
      groups.push({name, segment, groupable, items:[tool]});
    }
  }
  return groups;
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
    if (byId('b1-provider')) setPlainText(byId('b1-provider'), data.ready
      ? `KoboldCpp доступен${data.model_id ? ' · модель: ' + data.model_id : ' · модель не сообщила имя'}`
      : 'KoboldCpp недоступен. Запустите сервер и дождитесь загрузки модели.');
  } catch (_) {
    providerInfo = {ready:false}; notifyTelemetry();
    if (byId('b1-provider')) setPlainText(byId('b1-provider'), 'Не удалось проверить KoboldCpp.');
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
  const nearBottom = history.scrollHeight - history.scrollTop - history.clientHeight < 80;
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
    if (nearBottom) history.scrollTop = history.scrollHeight;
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
  if (nearBottom) history.scrollTop = history.scrollHeight;
}

function reconcileSessions(container, sessions, selected, locked) {
  if (container._sessions === sessions && container._selected === selected && container._locked === locked) return;
  container._sessions = sessions; container._selected = selected; container._locked = locked;
  const existing = new Map(Array.from(container.children, node => [node.dataset.b1Session, node]));
  for (let i = 0; i < sessions.length; i++) {
    const item = sessions[i];
    let button = existing.get(item.id);
    if (!button) {
      button = document.createElement('button'); button.className = 'button-quiet'; button.dataset.b1Session = item.id;
    }
    const title = item.preview || 'Новый чат';
    if (button.textContent !== title) button.textContent = title;
    const current = String(item.id === selected);
    if (button.getAttribute('aria-current') !== current) button.setAttribute('aria-current', current);
    if (button.disabled !== locked) button.disabled = locked;
    if (container.children[i] !== button) container.insertBefore(button, container.children[i] || null);
    existing.delete(item.id);
  }
  for (const button of existing.values()) button.remove();
}

function render() {
  notifyTelemetry();
  if (!byId('b1-chat')) return;
  setPlainText(byId('b1-status'), statusText());
  const selectedMode = snapshot?.state?.interaction_mode === 'Agent' ? 'Agent' : 'Chat';
  document.querySelectorAll('[data-chat-mode]').forEach(button => {
    const active = button.dataset.chatMode === selectedMode;
    if (button.getAttribute('aria-pressed') !== String(active)) button.setAttribute('aria-pressed', String(active));
    button.disabled = !online || actionBusy || auxiliaryBusy() || uncertain();
  });
  setPlainText(byId('b1-mode-description'), selectedMode === 'Chat'
    ? 'Chat: только переписка и поддерживаемые вложения; инструменты и фоновые задачи выключены.'
    : 'Agent: разрешены только включённые для этого чата инструменты и навыки.');
  byId('b1-migration-note').hidden = snapshot?.state?.agent_migration?.delegation_reviewer !== 'owner-cancelled';
  const locked = !online || actionBusy || Boolean(snapshot?.active) || auxiliaryBusy() || uncertain();
  byId('b1-send').disabled = locked;
  byId('b1-new').disabled = locked || stagedFiles.length > 0;
  byId('b1-file').disabled = locked;
  byId('b1-attach').disabled = locked;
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
  byId('b1-stop').disabled = !online || !snapshot?.active;
  byId('b1-ack').hidden = !uncertain();
  byId('b1-ack').disabled = !online || actionBusy || Boolean(snapshot?.active) || auxiliaryBusy();
  if (!snapshot) return;
  const savedFiles = byId('b1-saved-files');
  const savedKey = JSON.stringify([snapshot.state.session_id, snapshot.state.uploaded_files || []]);
  if (savedFiles._savedKey !== savedKey) {
    savedFiles._savedKey = savedKey; savedFiles.replaceChildren();
    for (const file of snapshot.state.uploaded_files || []) {
      const row = document.createElement('div'); row.textContent = `${file.name || 'Файл'} — ${file.full_path || ''}`; savedFiles.append(row);
    }
    if (!savedFiles.children.length) savedFiles.textContent = 'Нет сохранённых файлов.';
  }
  const history = byId('b1-history');
  reconcileHistory(history, snapshot.state.messages || [], snapshot.active, snapshot.state.session_id);
  reconcileSessions(byId('b1-sessions'), snapshot.state.sessions || [], snapshot.state.session_id, locked || stagedFiles.length > 0);
  let warning = byId('b1-truncated');
  if (snapshot.active?.answer_truncated && !warning) {
    warning = document.createElement('p'); warning.id = 'b1-truncated'; warning.className = 'b1-live-warning';
    warning.textContent = 'Ранний фрагмент потока недоступен. После завершения проверьте историю.';
    byId('b1-status').after(warning);
  } else if (!snapshot.active?.answer_truncated && warning) warning.remove();
  renderDetails(byId('b1-active-details'), {tools:snapshot.active?.tools || [], usage:snapshot.active?.usage || {}});
  const thought = byId('b1-thought');
  const active = snapshot.active;
  const terminal = snapshot.terminal?.session_id === snapshot.state?.session_id ? snapshot.terminal : null;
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
  thought.hidden = !active && !terminal;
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
  const dialog = byId('b1-permission'), permission = snapshot.active?.permission;
  if (permission) {
    setPlainText(byId('b1-why'), redactActivityText(permission.why || ''));
    setPlainText(byId('b1-command'), redactActivityText(permission.command || ''));
    const analysis = permission.analysis || {};
    setPlainText(byId('b1-risk'), redactActivityText([analysis.klass && `Тип: ${analysis.klass}`,
      ...(analysis.danger || []).map(x => `Опасность: ${x}`),
      ...(analysis.sensitive || []).map(x => `Чувствительный путь: ${x}`),
      ...(analysis.external_targets || []).map(x => `Внешний путь: ${x}`)].filter(Boolean).join('\n')));
    byId('b1-allow').disabled = permissionInFlight || !online || !(permission.choices || []).includes('y');
    byId('b1-deny').disabled = permissionInFlight || !online || !(permission.choices || []).includes('n');
    if (!dialog.open) dialog.showModal();
  } else if (dialog.open) dialog.close();
}
function applyEvents(events) {
  const active = snapshot.active;
  for (const event of events) {
    if (event.type === 'assistant_delta') {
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
      const messages = snapshot.state.messages || [];
      if (event.history_recovery || !Array.isArray(event.turn_messages) ||
          event.turn_messages[0]?.role !== 'user' || messages.at(-1)?.role !== 'user') return false;
      snapshot.state.messages = [...messages.slice(0, -1), ...event.turn_messages];
      snapshot.state.busy = false;
      snapshot.terminal = {session_id:event.session_id, request_id:event.request_id,
                           status:event.status, finish_reason:event.finish_reason};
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
      next = await api('snapshot');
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
          Boolean(result.translation_busy) !== Boolean(snapshot.state.translation_busy) ||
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
  checkProvider();
  if (!readinessTimer) readinessTimer = setInterval(checkProvider, 10000);
  if (!resourcesStarted) { resourcesStarted = true; checkResources(); scheduleResources(resourceEpoch); }
  if (!polling && !timer) poll();
}
async function operation(action, fields = {}) {
  if (!online || actionBusy || snapshot?.active || auxiliaryBusy() || uncertain() || stagedFiles.length) return;
  actionBusy = true; mutation++; lastError = ''; render();
  let completed = false;
  try {
    const result = await api(action, fields);
    if (result.state) {
      snapshot.state = result.state;
      snapshot.active = null;
      snapshot.terminal = null;
      completed = true;
    }
  } catch (error) { lastError = error.message; }
  finally { mutation++; online = completed; actionBusy = false; render(); }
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
      sessionStorage.removeItem(uncertaintyKey); stagedFiles = []; prompt.value = '';
      snapshot.state.messages = [...(snapshot.state.messages || []), {role:'user', content:text}];
      snapshot.state.busy = true;
      snapshot.active = {session_id:result.session_id, request_id:result.request_id,
                         answer:'', reasoning:'', permission:null, elapsed_seconds:0, _observed:performance.now()};
      snapshot.cursor = result.event_cursor;
      snapshot.terminal = null;
      const session = (snapshot.state.sessions || []).find(item => item.id === result.session_id);
      if (session) session.preview = text.replace(/\s+/g, ' ').trim().slice(0, 30);
      // The list changed in place; reconcile only its changed text on next render.
      const sessions = byId('b1-sessions'); if (sessions) sessions._sessions = null;
      completed = true;
    } catch (_) { /* Unknown outcome: only a read-only snapshot can recover it. */ }
    finally { mutation++; online = completed; actionBusy = false; render(); }
  });
  document.addEventListener('change', event => {
    if (event.target.id !== 'b1-file') return;
    const chosen = Array.from(event.target.files || []); event.target.value = '';
    void uploadChatFiles(chosen);
  });
  document.addEventListener('click', event => {
    if (event.target.closest('#b1-attach') && !actionBusy) byId('b1-file')?.click();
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
    const items = Array.from(event.clipboardData?.items || []).filter(item => item.kind === 'file');
    const files = items.map(item => item.getAsFile()).filter(Boolean);
    if (!files.length) return; // Preserve ordinary text paste.
    event.preventDefault(); void uploadChatFiles(files);
  });
  document.addEventListener('click', async (event) => {
    if (event.target.dataset.removeAttachment !== undefined && !actionBusy) { stagedFiles.splice(Number(event.target.dataset.removeAttachment), 1); render(); return; }
    const modeButton = event.target.closest('[data-chat-mode]');
    const id = event.target.id;
    if (modeButton && !modeButton.disabled) {
      try { await setLiveInteractionMode(modeButton.dataset.chatMode); }
      catch (_) { /* status text is refreshed in render() */ }
    } else if (id === 'b1-new') await newLiveChat();
    else if (event.target.dataset.b1Session) await operation('select', {session_id:event.target.dataset.b1Session});
    else if (id === 'b1-ack' && online && !actionBusy && !snapshot?.active) {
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
  document.addEventListener('cancel', event => {
    if (event.target.id === 'b1-permission') { event.preventDefault(); byId('b1-deny')?.click(); }
  }, true);
  // Continue read-only polling while navigating demo pages; no generation is started here.
  poll();
}
