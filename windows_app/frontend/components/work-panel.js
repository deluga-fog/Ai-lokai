import { state } from "../state/store.js";
import { icon, escapeHtml } from "./ui.js";
import { desktopLive, liveTelemetry } from "../services/desktop-live.js";
import { demoFiles } from "../services/demo-data.js";

const tabs = [
  ["context", "Обзор"],
  ["files", "Файлы"],
  ["changes", "Изменения"],
  ["preview", "Просмотр"],
  ["tasks", "Задачи"],
  ["resources", "Ресурсы"],
];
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
  } else if (state.rightTab === 'resources') {
    body = `<div class="panel-block"><h3>Последний ответ</h3>${row('Промпт-токены', usage('prompt_tokens'))}${row('Токены ответа', usage('completion_tokens'))}${row('Всего токенов', usage('total_tokens'))}${row('Thinking-токены', usage('reasoning_tokens'))}${row('Длительность', finite(lastMetrics.elapsed_seconds) ? `${lastMetrics.elapsed_seconds.toFixed(2)} с` : active && finite(elapsed) ? `${elapsed.toFixed(1)} с · выполняется` : 'Не передана')}${row('Первый фрагмент', finite(lastMetrics.first_chunk_seconds) ? `${lastMetrics.first_chunk_seconds.toFixed(2)} с · не TTFT` : 'Не передан')}<h3>Текущий чат</h3>${row('Ответов', assistant.length)}${row('Промпт-токены · сумма', usageTotal('prompt_tokens'))}${row('Токены ответа · сумма', usageTotal('completion_tokens'))}${row('Всего токенов · сумма', usageTotal('total_tokens'))}${row('Лимит контекста сервера', finite(contextSize) ? `${contextSize} токенов` : 'Не сообщён')}${row('Последняя скорость', speed)}</div>`;
  } else {
    body = `<div class="panel-block"><h3>Папка этого чата</h3>${pathBlock}<h3>Состояние</h3>${row('Модель', provider?.ready ? provider.model_id || 'Имя не сообщено' : 'Сервер недоступен')}${row('Генерация', active ? 'Выполняется' : snapshot?.terminal?.status || 'Ожидание')}${row('Сообщений', messages.length)}${row('Инструмент', active?.tools?.filter(tool => tool.status === 'running').map(tool => tool.name).join(', ') || 'Нет активных')}${row('Подтверждение', active?.permission ? 'Ожидается в чате' : 'Нет ожидающих')}</div>`;
  }
  const quick = `<div class="chat-quick-metrics"><span>Контекст сервера <strong>${escapeHtml(finite(contextSize) ? `${contextSize} токенов` : 'неизвестно')}</strong></span><span>Скорость <strong>${escapeHtml(speed)}</strong></span>${hasResourceSample ? rows.filter(([, value]) => value !== 'Неизвестно').slice(0, 3).map(([label, value]) => `<span>${escapeHtml(label)} <strong>${escapeHtml(value)}</strong></span>`).join('') : '<span class="muted">Ресурсы пока не переданы.</span>'}</div><details class="chat-resource-details"><summary>Подробные ресурсы</summary>${hasResourceSample ? rows.map(([label,value]) => row(label,value)).join('') : '<p class="muted">Локальное ядро пока не передало показатели оборудования; отсутствующие значения не считаются нулевыми.</p>'}</details>`;
  return `<div class="panel-heading"><div><span class="eyebrow">ТЕКУЩИЙ ЧАТ</span><h2>Данные чата</h2></div><button class="icon-button" data-action="toggle-right" aria-label="Закрыть данные чата">${icon('close')}</button></div><div class="panel-tabs" role="tablist" aria-label="Данные чата">${[['context','Обзор'],['files','Файлы'],['resources','Статистика']].map(([id,label]) => `<button role="tab" aria-selected="${state.rightTab === id}" data-tab="${id}" class="${state.rightTab === id ? 'active' : ''}">${label}</button>`).join('')}</div>${body}${quick}`;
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
    case "tasks":
      body = `<div class="panel-block"><span class="section-label">ЗАДАЧИ · ПРИМЕР</span><div class="panel-row"><span>Проверка проекта</span><strong>Пример · завершено</strong></div><div class="panel-row"><span>Рендер Blender</span><strong>Пример · очередь</strong></div><p class="muted">Процессы на компьютере не запускаются.</p></div>`;
      break;
    case "resources":
      body = `<div class="panel-block"><span class="section-label">РЕСУРСЫ</span>${["CPU", "RAM", "GPU", "VRAM", "Диск"].map((name) => `<div class="panel-row"><span>${name}</span><strong>Неизвестно</strong></div>`).join("")}<p class="muted">Мониторинг оборудования пока не подключён.</p></div>`;
      break;
  }
  return `<div class="panel-heading"><div><span class="eyebrow">РАБОЧАЯ ОБЛАСТЬ</span><h2>Данные чата</h2></div><button class="icon-button" data-action="toggle-right" aria-label="Закрыть данные чата">${icon("close")}</button></div><div class="panel-tabs" role="tablist">${tabs.map(([id, label]) => `<button role="tab" aria-selected="${state.rightTab === id}" data-tab="${id}" class="${state.rightTab === id ? "active" : ""}">${label}</button>`).join("")}</div>${label}${body}`;
}
