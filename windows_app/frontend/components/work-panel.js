import { state } from "../state/store.js";
import { icon, escapeHtml } from "./ui.js";
import { desktopLive, liveTelemetry } from "../services/desktop-live.js";
import { demoFiles } from "../services/demo-data.js";
import {
  activityElapsed,
  activityStatus,
  activityStatusLabel,
  activityToolLabel,
  redactActivityText,
} from "../services/activity.mjs";

const tabs = [
  ["context", "Обзор"],
  ["files", "Файлы"],
  ["changes", "Изменения"],
  ["preview", "Просмотр"],
  ["resources", "Ресурсы"],
  ["logs", "Логи"],
];
const CHAT_LOG_LIMIT = 100;
const CHAT_LOG_TEXT_LIMIT = 12000;

function chatLogText(tool) {
  const parts = [];
  if (tool?.args && typeof tool.args === "object" && Object.keys(tool.args).length) {
    try { parts.push(`ВХОД\n${JSON.stringify(tool.args, null, 2)}`); }
    catch (_) { parts.push("Входные данные недоступны для отображения."); }
  }
  for (const change of (Array.isArray(tool?.fileChanges) ? tool.fileChanges : []).slice(0, 20)) {
    const action = change?.action === "edit" ? "Изменён" : "Создан";
    const body = change?.action === "edit" ? change?.diff : change?.content;
    parts.push(`${action}: ${String(change?.path || "файл")}\n${String(body || "")}${change?.truncated ? "\n[содержимое сокращено]" : ""}`);
  }
  if (tool?.streamText) parts.push(`ВЫВОД В ПРОЦЕССЕ\n${String(tool.streamText)}`);
  if (tool?.result) parts.push(`РЕЗУЛЬТАТ\n${String(tool.result)}`);
  const text = parts.map(redactActivityText).join("\n\n");
  if (!text) return "Подробности для этой записи не переданы.";
  return text.length > CHAT_LOG_TEXT_LIMIT
    ? `${text.slice(0, CHAT_LOG_TEXT_LIMIT)}\n… [запись сокращена]`
    : text;
}

function chatLogEntries(snapshot) {
  const messages = Array.isArray(snapshot?.state?.messages) ? snapshot.state.messages : [];
  const entries = [];
  let turn = 0;
  for (const message of messages) {
    if (message?.role === "user") turn++;
    if (message?.role !== "assistant") continue;
    const tools = Array.isArray(message?.details?.tools) ? message.details.tools : [];
    for (const tool of tools) entries.push({tool, turn:Math.max(1, turn)});
  }
  const sessionId = String(snapshot?.state?.session_id || "");
  const active = snapshot?.active;
  if (sessionId && active?.session_id === sessionId) {
    for (const tool of (Array.isArray(active.tools) ? active.tools : []))
      entries.push({tool, turn:turn + 1, active:true});
  }
  return entries;
}

function logEntryMarkup({tool, turn, active = false}) {
  const status = activityStatus(tool?.status);
  let elapsed = activityElapsed(tool);
  if (!elapsed && active && status === "running" && Number.isFinite(tool?.started_at))
    elapsed = activityElapsed({elapsed:Math.max(0, (performance.now() - tool.started_at) / 1000)});
  const approval = tool?.confirmed === true ? " · подтверждено"
    : tool?.approval_required === true ? " · ожидает подтверждения" : "";
  const key = String(tool?.id || `${turn}-${tool?.name || "tool"}`);
  return `<details class="chat-log-entry" data-key="chat-log-${escapeHtml(key)}" data-log-entry data-status="${status}" data-log-id="${escapeHtml(tool?.id || "")}" data-active="${active ? "true" : "false"}"><summary><span class="chat-log-title">Ход ${turn} · ${escapeHtml(activityToolLabel(tool?.name))}</span><span class="chat-log-status chat-log-status--${status}">${escapeHtml(activityStatusLabel(status))}</span>${elapsed ? `<small class="chat-log-elapsed">${escapeHtml(elapsed)}</small>` : ""}${approval ? `<small class="chat-log-approval">${approval.slice(3)}</small>` : ""}</summary><pre>${escapeHtml(chatLogText(tool))}</pre></details>`;
}

function liveLogsBody(snapshot) {
  const allEntries = chatLogEntries(snapshot);
  const visibleEntries = allEntries.slice(-CHAT_LOG_LIMIT);
  const active = snapshot?.active?.session_id === snapshot?.state?.session_id ? snapshot.active : null;
  const terminal = snapshot?.terminal?.session_id === snapshot?.state?.session_id ? snapshot.terminal : null;
  const status = active
    ? active.permission ? "Ход ожидает подтверждения в исходном чате."
      : active.interrupted ? "Ход останавливается."
        : active.model_error ? "В запросе произошла ошибка."
          : "Ход выполняется; новые события появятся здесь автоматически."
    : terminal?.status === "completed" ? "Последний ход завершён."
      : terminal?.status === "cancelled" ? "Последний ход остановлен."
        : terminal?.status === "failed" ? "Последний ход завершился с ошибкой."
          : terminal?.status === "incomplete" ? "Последний ответ завершён не полностью." : "";
  const omitted = allEntries.length - visibleEntries.length;
  return `<section class="panel-block chat-logs" aria-label="Логи текущего чата"><p class="chat-log-note">Журнал вызовов инструментов этого чата. Данные остаются на этом устройстве; известные форматы секретов маскируются, но проверьте содержимое перед тем, как делиться логами.</p>${status ? `<p class="chat-log-live-status" role="status">${escapeHtml(status)}</p>` : ""}${visibleEntries.length ? `<p class="chat-log-count">${omitted ? `Показаны последние ${visibleEntries.length} из ${allEntries.length} записей.` : `Записей: ${allEntries.length}.`}</p><div class="chat-log-list">${visibleEntries.map(logEntryMarkup).join("")}</div>` : `<p class="muted" data-chat-log-empty>Записей об инструментах пока нет.</p>`}</section>`;
}

function demoLogsBody() {
  const activities = state.messages.flatMap((message, turnIndex) =>
    (Array.isArray(message?.activity) ? message.activity : []).map(item => ({...item, turn:turnIndex + 1})));
  const entries = activities.slice(-CHAT_LOG_LIMIT).map(item =>
    `<details class="chat-log-entry" data-log-entry data-status="unknown"><summary><span class="chat-log-title">${escapeHtml(item.title || "Действие")}</span><span class="chat-log-status chat-log-status--unknown">Пример</span>${item.time ? `<small class="chat-log-elapsed">${escapeHtml(item.time)}</small>` : ""}</summary><pre>${escapeHtml((Array.isArray(item.items) ? item.items : []).join("\n") || "Демо-запись без подробностей.")}</pre></details>`).join("");
  return `<section class="panel-block chat-logs"><p class="chat-log-note">Вымышленная лента действий демонстрационного чата — реальные логи не подключены.</p>${entries || `<p class="muted" data-chat-log-empty>В демо-чате пока нет записей.</p>`}</section>`;
}

function realPanel() {
  const {provider, resources, snapshot, elapsed, contextSize} = liveTelemetry();
  const samples = resources?.samples || [], last = samples.at(-1) || {};
  const messages = Array.isArray(snapshot?.state?.messages) ? snapshot.state.messages : [];
  const assistant = messages.filter(message => message?.role === 'assistant');
  const lastAssistant = assistant.at(-1) || {};
  const active = snapshot?.active;
  const lastUsage = active?.usage || lastAssistant?.details?.usage || {};
  const lastMetrics = lastAssistant?.details?.metrics || active?.metrics || {};
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  const display = value => value === null || value === undefined || value === '' ? 'Неизвестно' : String(value);
  const num = (value, suffix = '') => finite(value) ? `${value.toFixed(1)}${suffix}` : 'Неизвестно';
  const gb = value => finite(value) ? `${(value / 1073741824).toFixed(1)} ГБ` : 'Неизвестно';
  const pair = (used, total) => finite(used) && finite(total)
    ? `${(used / 1073741824).toFixed(1)} / ${(total / 1073741824).toFixed(1)} ГБ` : 'Неизвестно';
  const row = (label, value) => `<div class="panel-row"><span>${escapeHtml(label)}</span><strong>${escapeHtml(display(value))}</strong></div>`;
  const usage = key => Number.isSafeInteger(lastUsage[key]) && lastUsage[key] >= 0 ? String(lastUsage[key]) : 'Не передано';
  const usageTotal = key => {
    let total = 0, found = 0;
    for (const message of assistant) {
      const value = message?.details?.usage?.[key];
      if (Number.isSafeInteger(value) && value >= 0) { total += value; found++; }
    }
    if (!found) return 'Не передано';
    return found === assistant.length ? String(total) : `Частично: ${total} из ${found} ответов`;
  };
  const path = String(snapshot?.state?.workspace_dir || '');
  const pathBlock = path
    ? `<code class="chat-workspace-path" id="live-chat-workspace-path">${escapeHtml(path)}</code><div class="chat-path-actions"><button type="button" id="live-chat-open-folder" data-session-id="${escapeHtml(snapshot?.state?.session_id || '')}">Открыть папку</button><button type="button" id="live-chat-copy-path">Копировать путь</button></div><p id="live-chat-path-status" role="status" aria-live="polite"></p>`
    : '<p class="muted">Путь текущего чата пока не передан.</p>';
  const currentTps = active?.live_metrics?.current_tps;
  const speedFresh = finite(currentTps) && performance.now() - (active.live_metrics._receivedAt || 0) < 3000;
  const speed = speedFresh ? `~${currentTps.toFixed(1)} ток/с по usage` : 'Не передана';
  const enabled = state.settings.resourceMetrics || {};
  const rows = [
    enabled.cpu && ['CPU', num(last.cpu_percent, '%')],
    enabled.ram && ['RAM', pair(last.ram_used, last.ram_total)],
    enabled.gpu && ['GPU', num(last.gpu_percent, '%')],
    enabled.vram && ['VRAM', pair(last.vram_used, last.vram_total)],
    enabled.shared && ['Shared GPU', gb(last.shared_gpu_bytes)],
    enabled.temp && ['Температура', num(last.gpu_temp_c, ' °C')],
    enabled.power && ['GPU мощность', num(last.gpu_watts, ' Вт')],
  ].filter(Boolean);
  const hasResourceSample = rows.some(([, value]) => value !== 'Неизвестно');
  let body;
  if (state.rightTab === 'files') {
    body = `<div class="panel-block live-workspace-files"><p class="muted">Файлы только рабочего каталога текущего чата. Просмотр — до 128 КиБ UTF-8 текста, без редактирования; секретные файлы и служебные каталоги скрыты. Это не песочница ОС.</p><button type="button" class="button-quiet" id="live-files-refresh">Обновить список</button><label class="search-field"><span>Поиск</span><input id="live-files-search" type="search" aria-label="Поиск файлов текущего чата" placeholder="Имя файла"></label><p id="live-files-status" role="status">Загрузка списка…</p><div id="live-files-list" class="live-file-list" aria-label="Файлы текущего чата"></div><section id="live-file-preview" class="preview-content" aria-live="polite"><strong>Предпросмотр</strong><p>Выберите UTF-8 текстовый файл.</p></section></div>`;
  } else if (state.rightTab === 'logs') {
    body = liveLogsBody(snapshot);
  } else if (state.rightTab === 'resources') {
    body = `<div class="panel-block"><h3>Последний ответ</h3>${row('Промпт-токены', usage('prompt_tokens'))}${row('Токены ответа', usage('completion_tokens'))}${row('Всего токенов', usage('total_tokens'))}${row('Thinking-токены', usage('reasoning_tokens'))}${row('Длительность', finite(lastMetrics.elapsed_seconds) ? `${lastMetrics.elapsed_seconds.toFixed(2)} с` : active && finite(elapsed) ? `${elapsed.toFixed(1)} с · выполняется` : 'Не передана')}${row('Первый фрагмент', finite(lastMetrics.first_chunk_seconds) ? `${lastMetrics.first_chunk_seconds.toFixed(2)} с · не TTFT` : 'Не передан')}<h3>Текущий чат</h3>${row('Ответов', assistant.length)}${row('Промпт-токены · сумма', usageTotal('prompt_tokens'))}${row('Токены ответа · сумма', usageTotal('completion_tokens'))}${row('Всего токенов · сумма', usageTotal('total_tokens'))}${row('Лимит контекста сервера', finite(contextSize) ? `${contextSize} токенов` : 'Не сообщён')}${row('Последняя скорость', speed)}</div>`;
  } else {
    body = `<div class="panel-block"><h3>Папка этого чата</h3>${pathBlock}<h3>Состояние</h3>${row('Модель', provider?.ready ? provider.model_id || 'Имя не сообщено' : 'Сервер недоступен')}${row('Генерация', active ? 'Выполняется' : snapshot?.terminal?.status || 'Ожидание')}${row('Сообщений', messages.length)}${row('Инструмент', active?.tools?.filter(tool => tool.status === 'running').map(tool => tool.name).join(', ') || 'Нет активных')}${row('Подтверждение', active?.permission ? 'Ожидается в чате' : 'Нет ожидающих')}</div>`;
  }
  const quick = state.rightTab === 'logs' ? '' : `<div class="chat-quick-metrics"><span>Контекст сервера <strong>${escapeHtml(finite(contextSize) ? `${contextSize} токенов` : 'неизвестно')}</strong></span><span>Скорость <strong>${escapeHtml(speed)}</strong></span>${hasResourceSample ? rows.filter(([, value]) => value !== 'Неизвестно').slice(0, 3).map(([label, value]) => `<span>${escapeHtml(label)} <strong>${escapeHtml(value)}</strong></span>`).join('') : '<span class="muted">Ресурсы пока не переданы.</span>'}</div><details class="chat-resource-details"><summary>Подробные ресурсы</summary>${hasResourceSample ? rows.map(([label,value]) => row(label,value)).join('') : '<p class="muted">Локальное ядро пока не передало показатели оборудования; отсутствующие значения не считаются нулевыми.</p>'}</details>`;
  return `<div class="panel-heading"><div><span class="eyebrow">ТЕКУЩИЙ ЧАТ</span><h2>Данные чата</h2></div><button class="icon-button" data-action="toggle-right" aria-label="Закрыть данные чата">${icon('close')}</button></div><div class="panel-tabs" role="tablist" aria-label="Данные чата">${[['context','Обзор'],['files','Файлы'],['resources','Статистика'],['logs','Логи']].map(([id,label]) => `<button role="tab" aria-selected="${state.rightTab === id}" data-tab="${id}" class="${state.rightTab === id ? 'active' : ''}">${label}</button>`).join('')}</div>${body}${quick}`;
}
export function workPanel() {
  if (desktopLive) return realPanel();
  const label = `<div class="panel-disclaimer">Демонстрация · реальные данные не подключены</div>`;
  let body = "";
  switch (state.rightTab) {
    case "context":
      body = `<div class="panel-block"><span class="section-label">${state.settings.mode === "advanced" ? "КОНТЕКСТ ЧАТА · РАСШИРЕННЫЙ" : "КОНТЕКСТ ЧАТА"}</span><div class="panel-row"><span>Модель</span><strong>Не подключена</strong></div><div class="panel-row"><span>Токены</span><strong>Неизвестно</strong></div><div class="panel-row"><span>Рабочая папка</span><strong>Не выбрана</strong></div></div><div class="safety-note">${icon("shield")}<div><strong>Контроль действий</strong><p>Существующие разрешения будут подключены на этапе B.</p></div></div>`;
      break;
    case "files":
      body = `<div class="panel-block"><label class="search-field">${icon("search")}<input id="file-search" aria-label="Поиск демонстрационных файлов" placeholder="Поиск файлов"></label><div id="demo-files">${demoFiles.map((f, i) => `<button class="file-row" data-action="preview-file" data-index="${i}">${icon("folder")} ${escapeHtml(f.name)}</button>`).join("")}</div><p class="muted">Только встроенные примеры. Доступ к диску не используется.</p></div>`;
      break;
    case "changes":
      body = `<div class="panel-block"><span class="section-label">ИЗМЕНЕНИЯ · ПРИМЕР</span><div class="file-row">demo/service.py <span class="diff-count">+12 −3</span></div><pre class="diff-view"><span>− return 0</span>\n<span>+ return len(items)</span></pre><p class="muted">Diff вымышленный. Восстановление снимков не подключено.</p></div>`;
      break;
    case "preview":
      body = `<div class="panel-block"><span class="section-label">ПРЕДПРОСМОТР</span><div id="file-preview" class="preview-content"><strong>Файл не выбран</strong><p>Откройте демонстрационный файл во вкладке «Файлы».</p></div></div>`;
      break;
    case "resources":
      body = `<div class="panel-block"><span class="section-label">РЕСУРСЫ</span>${["CPU", "RAM", "GPU", "VRAM", "Диск"].map((name) => `<div class="panel-row"><span>${name}</span><strong>Неизвестно</strong></div>`).join("")}<p class="muted">Мониторинг оборудования пока не подключён.</p></div>`;
      break;
    case "logs":
      body = demoLogsBody();
      break;
  }
  return `<div class="panel-heading"><div><span class="eyebrow">РАБОЧАЯ ОБЛАСТЬ</span><h2>Данные чата</h2></div><button class="icon-button" data-action="toggle-right" aria-label="Закрыть данные чата">${icon("close")}</button></div><div class="panel-tabs" role="tablist">${tabs.map(([id, label]) => `<button role="tab" aria-selected="${state.rightTab === id}" data-tab="${id}" class="${state.rightTab === id ? "active" : ""}">${label}</button>`).join("")}</div>${label}${body}`;
}
