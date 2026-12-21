import { state } from "../state/store.js";
import { icon, escapeHtml, renderMessageText } from "../components/ui.js";

function renderActivity(groups) {
  if (!groups) return "";
  return `<div class="activity-label">ЛЕНТА ДЕЙСТВИЙ · ДЕМОНСТРАЦИЯ</div><div class="activity-list">${groups.map((group) => `<details><summary>${icon("task")} <strong>${escapeHtml(group.title)}</strong><span>${escapeHtml(group.time)}</span></summary><ul>${group.items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></details>`).join("")}</div>`;
}

function message(item, index) {
  const assistant = item.role === "assistant";
  return `<article class="message ${assistant ? "assistant" : "user"}" data-message="${index}"><div class="message-avatar">${assistant ? "A" : "В"}</div><div class="message-body"><div class="message-top"><strong>${assistant ? "Ai-lokai" : "Вы"}</strong><span>${assistant ? "Демонстрационный ответ" : "Демо-чат"}</span>${!assistant ? `<button data-action="edit-message" data-index="${index}">Изменить</button>` : `<button data-action="retry-demo" title="Повторить вымышленный ответ">Повторить · демо</button>`}<button data-action="copy-message" data-index="${index}">Копировать</button></div>${item.status ? `<div class="demo-status" role="status">${escapeHtml(item.status)}${item.attempt ? ` · попытка ${item.attempt}` : ""}</div>` : ""}${item.thinking ? `<details class="thinking"><summary>${icon("spark")} Размышление · пример <span>4,2 с</span></summary><p>${escapeHtml(item.thinking)}</p></details>` : ""}<div class="message-text">${renderMessageText(item.text)}</div>${renderActivity(item.activity)}${assistant ? `<details class="response-stats"><summary>Статистика ответа</summary><dl><dt>Модель</dt><dd>Неизвестно</dd><dt>Входные токены</dt><dd>Неизвестно</dd><dt>Выходные токены</dt><dd>Неизвестно</dd><dt>Причина завершения</dt><dd>Неизвестно</dd></dl></details>` : ""}</div></article>`;
}

export function chatPage() {
  const messages = state.messages.filter(
    (m) =>
      !state.search ||
      m.text.toLowerCase().includes(state.search.toLowerCase()),
  );
  return `<div class="chat-screen"><div class="chat-header"><div><span class="page-kicker">РАБОЧЕЕ ПРОСТРАНСТВО</span><h1>Демо-чат</h1><p>Примеры содержимого · ядро не подключено</p></div><div class="chat-actions"><label class="search-field">${icon("search")}<input id="chat-search" aria-label="Поиск в чате" placeholder="Поиск" value="${escapeHtml(state.search)}"></label><button class="button-quiet" data-action="load-demo">Показать пример</button><button class="button-quiet" data-action="start-demo-stream">Поток · демо</button></div></div>
    <div class="demo-banner"><strong>Демонстрационный режим</strong><span>Все действия и файлы в примере вымышлены. Сообщения не отправляются модели.</span></div>
    <div class="message-list" id="message-list">${messages.length ? messages.map((item) => message(item, state.messages.indexOf(item))).join("") : '<div class="empty-state"><strong>Сообщений нет</strong>Введите черновик или откройте демонстрационный диалог.</div>'}</div>
    ${state.demoStreamRunning ? `<div class="stream-controls"><span>Генерация примера…</span><button data-action="stop-demo-stream">Остановить</button><button data-action="break-demo-stream">Имитировать обрыв</button></div>` : ""}
    <button type="button" class="jump-button" data-action="jump-bottom" aria-label="Перейти к последнему сообщению" title="К последнему сообщению"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v16m-7-7 7 7 7-7"/></svg></button>
    <div class="composer-wrap"><div class="attachments" id="attachments">${state.attachments.map((name, index) => `<span>${escapeHtml(name)} <button data-action="remove-attachment" data-index="${index}" aria-label="Удалить вложение">×</button></span>`).join("")}</div><form id="composer" class="interactive-composer"><textarea id="prompt" rows="2" placeholder="Напишите сообщение…" aria-label="Текст сообщения">${escapeHtml(state.settings.drafts[state.chatId] || "")}</textarea><div class="composer-bottom"><div class="compose-options"><label class="attach-label" title="Добавить файлы в демонстрационный список">${icon("plus")}<input id="file-input" type="file" multiple hidden></label><button type="button" class="composer-tag" data-page="local">${icon("chip")} Модель не выбрана ${icon("down")}</button><button type="button" class="composer-tag" data-page="modules">${icon("tool")} Модули</button></div><button class="send-button" title="Добавить в демо-чат" aria-label="Добавить в демо-чат">${icon("arrow")}</button></div></form><div class="composer-note">${icon("shield")} Демо: вложения не загружаются, запросы к моделям не выполняются</div></div></div>`;
}
