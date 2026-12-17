/* Approved Desktop shell -> local B1 adapter. Recovery is read-only; send is never retried. */
const csrf = document.querySelector('meta[name="b1-csrf"]')?.content;
export const desktopLive = Boolean(csrf);
const byId = (id) => document.getElementById(id);
const uncertaintyKey = 'b1-main-uncertain-send';
let snapshot = null, online = false, actionBusy = false, timer = null, polling = false;
let view = '', lastError = '', permissionInFlight = false, mutation = 0;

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
function statusText() {
  if (!online) return 'Нет связи с ядром. Восстанавливаем состояние без повторной отправки.';
  if (uncertain()) return 'Неизвестно, была ли принята отправка. Проверьте историю и текущий запрос; повтора не будет.';
  if (lastError) return lastError;
  if (snapshot?.active) return 'Запрос выполняется · восстановление состояния включено';
  const terminal = snapshot?.terminal;
  if (terminal && terminal.session_id === snapshot.state.session_id)
    return `Завершение: ${terminal.status} · ${terminal.finish_reason}`;
  return 'Локальное ядро подключено · готовность модели проверяется при отправке';
}
export function liveChatPage() {
  return `<div class="chat-screen" id="b1-chat">
    <div class="chat-header"><div><span class="page-kicker">РАБОЧЕЕ ПРОСТРАНСТВО</span><h1>Чат</h1><p>Локальный агент · работа с реальными данными</p></div>
    <div class="chat-actions"><button type="button" class="button-quiet" id="b1-new">Новый чат</button></div></div>
    <div class="demo-banner"><strong>Подключено к ядру</strong><span>Команды и инструменты могут изменять файлы. Workspace не является песочницей ОС.</span></div>
    <div class="b1-live-status" id="b1-status" role="status">Подключение…</div>
    <button type="button" class="button-quiet b1-live-warning" id="b1-ack" hidden>Я проверил историю; разрешить новую отправку</button>
    <nav class="b1-live-history" id="b1-sessions" aria-label="История чатов"></nav>
    <div class="message-list" id="b1-history" aria-live="polite"></div>
    <details class="thinking" id="b1-thought" hidden><summary>Размышление</summary><pre class="b1-live-pre"></pre></details>
    <div class="composer-wrap"><form id="b1-composer" class="interactive-composer">
      <textarea id="b1-prompt" rows="2" maxlength="30000" placeholder="Напишите сообщение…" aria-label="Текст сообщения"></textarea>
      <div class="b1-live-actions"><button type="button" id="b1-stop" class="button-quiet" disabled>Остановить</button>
      <button type="submit" id="b1-send" class="send-button" aria-label="Отправить сообщение">➜</button></div>
    </form><div class="composer-note">Ответы и разрешения обрабатываются локальным ядром</div></div>
    <dialog class="b1-live-dialog" id="b1-permission"><h2>Подтвердите действие</h2><p id="b1-why"></p><pre id="b1-command"></pre><pre id="b1-risk"></pre><p>Проверьте действие. Разрешённое выполнение не изолировано операционной системой.</p><button type="button" id="b1-deny" class="button-quiet">Отклонить</button><button type="button" id="b1-allow" class="button-quiet">Разрешить один раз</button></dialog>
  </div>`;
}
function article(role, text) {
  const node = document.createElement('article'); node.className = `message ${role === 'user' ? 'user' : 'assistant'}`;
  const avatar = document.createElement('div'); avatar.className = 'message-avatar'; avatar.textContent = role === 'user' ? 'В' : 'A';
  const body = document.createElement('div'); body.className = 'message-body';
  const heading = document.createElement('div'); heading.className = 'message-top';
  const title = document.createElement('strong'); title.textContent = role === 'user' ? 'Вы' : 'Ai-lokai'; heading.append(title);
  const content = document.createElement('pre'); content.className = 'message-text b1-live-pre'; content.textContent = String(text || '');
  body.append(heading, content); node.append(avatar, body); return node;
}
function render() {
  if (!byId('b1-chat')) return;
  byId('b1-status').textContent = statusText();
  const locked = !online || actionBusy || Boolean(snapshot?.active) || uncertain();
  byId('b1-send').disabled = locked;
  byId('b1-new').disabled = locked;
  byId('b1-stop').disabled = !online || !snapshot?.active;
  byId('b1-ack').hidden = !uncertain();
  byId('b1-ack').disabled = !online || actionBusy || Boolean(snapshot?.active);
  if (!snapshot) return;
  const history = byId('b1-history');
  const messages = snapshot.state.messages || [];
  const answer = snapshot.active?.answer || '';
  const signature = JSON.stringify([snapshot.state.session_id, messages, answer, snapshot.active?.answer_truncated]);
  if (signature !== view) {
    const wasNearBottom = history.scrollHeight - history.scrollTop - history.clientHeight < 80;
    history.replaceChildren();
    for (const message of messages) {
      if (message.role === 'user' || message.role === 'assistant') history.append(article(message.role, message.content));
    }
    if (answer) history.append(article('assistant', answer));
    if (snapshot.active?.answer_truncated) {
      const warning = document.createElement('p'); warning.className = 'b1-live-warning';
      warning.textContent = 'Ранний фрагмент потока недоступен. После завершения проверьте историю.'; history.append(warning);
    }
    if (!history.childNodes.length) {
      const empty = document.createElement('div'); empty.className = 'b1-live-empty'; empty.textContent = 'Новый чат. Напишите сообщение.'; history.append(empty);
    }
    if (wasNearBottom) history.scrollTop = history.scrollHeight;
    view = signature;
  }
  const sessions = byId('b1-sessions'); sessions.replaceChildren();
  for (const item of snapshot.state.sessions || []) {
    const button = document.createElement('button'); button.className = 'button-quiet';
    button.textContent = item.preview || 'Новый чат'; button.dataset.b1Session = item.id;
    button.setAttribute('aria-current', String(item.id === snapshot.state.session_id)); button.disabled = locked; sessions.append(button);
  }
  const thought = byId('b1-thought'); thought.hidden = !snapshot.active?.reasoning;
  thought.querySelector('pre').textContent = snapshot.active?.reasoning || '';
  const dialog = byId('b1-permission'), permission = snapshot.active?.permission;
  if (permission) {
    byId('b1-why').textContent = permission.why || '';
    byId('b1-command').textContent = permission.command || '';
    const analysis = permission.analysis || {};
    byId('b1-risk').textContent = [analysis.klass && `Тип: ${analysis.klass}`,
      ...(analysis.danger || []).map(x => `Опасность: ${x}`),
      ...(analysis.sensitive || []).map(x => `Чувствительный путь: ${x}`),
      ...(analysis.external_targets || []).map(x => `Внешний путь: ${x}`)].filter(Boolean).join('\n');
    byId('b1-allow').disabled = permissionInFlight || !online || !(permission.choices || []).includes('y');
    byId('b1-deny').disabled = permissionInFlight || !online || !(permission.choices || []).includes('n');
    if (!dialog.open) dialog.showModal();
  } else if (dialog.open) dialog.close();
}
async function poll() {
  if (polling) return;
  polling = true;
  const version = mutation;
  try {
    const next = await api('snapshot');
    if (version === mutation && !actionBusy) { snapshot = next; online = true; }
  } catch (_) { online = false; }
  finally { polling = false; render(); timer = setTimeout(poll, online ? 350 : 1000); }
}
export function mountLiveChat() {
  if (!desktopLive) return;
  view = ''; render();
  if (!polling && !timer) poll();
}
async function operation(action, fields = {}) {
  if (!online || actionBusy || snapshot?.active || uncertain()) return;
  actionBusy = true; mutation++; lastError = ''; render();
  try { await api(action, fields); }
  catch (error) { lastError = error.message; }
  finally { mutation++; online = false; actionBusy = false; render(); }
}
export async function newLiveChat() { await operation('create'); }

if (desktopLive) {
  document.addEventListener('submit', async (event) => {
    if (event.target.id !== 'b1-composer') return;
    event.preventDefault();
    const prompt = byId('b1-prompt'), text = prompt.value.trim();
    if (!text || !online || actionBusy || snapshot?.active || uncertain() || !snapshot?.state?.session_id) return;
    actionBusy = true; mutation++; lastError = ''; render();
    try {
      // Persist before issuing the request. If the response is lost, never send again.
      sessionStorage.setItem(uncertaintyKey, '1');
      await api('send', {session_id:snapshot.state.session_id, text});
      sessionStorage.removeItem(uncertaintyKey); prompt.value = '';
    } catch (_) { online = false; }
    finally { mutation++; online = false; actionBusy = false; render(); }
  });
  document.addEventListener('click', async (event) => {
    const id = event.target.id;
    if (id === 'b1-new') await newLiveChat();
    else if (event.target.dataset.b1Session) await operation('select', {session_id:event.target.dataset.b1Session});
    else if (id === 'b1-ack' && online && !actionBusy && !snapshot?.active) {
      sessionStorage.removeItem(uncertaintyKey); lastError = ''; render();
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
