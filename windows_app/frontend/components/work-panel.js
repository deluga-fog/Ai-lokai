import { state } from "../state/store.js";
import { icon, escapeHtml } from "./ui.js";
import { desktopLive, liveTelemetry } from "../services/desktop-live.js";
import { demoFiles } from "../services/demo-data.js";

const tabs = [
  ["context", "Контекст"],
  ["files", "Файлы"],
  ["changes", "Изменения"],
  ["preview", "Просмотр"],
  ["tasks", "Задачи"],
  ["resources", "Ресурсы"],
];
function realPanel() {
  const {provider, resources, snapshot, elapsed, contextSize, generationHistory} = liveTelemetry();
  const samples = resources?.samples || [], last = samples.at(-1) || {};
  const num = (v, suffix = '') => typeof v === 'number' && Number.isFinite(v) ? `${v.toFixed(1)}${suffix}` : 'Недоступно';
  const gb = (v) => typeof v === 'number' ? `${(v / 1073741824).toFixed(1)} ГБ` : 'Недоступно';
  const pair = (a,b) => typeof a === 'number' && typeof b === 'number' ? `${(a/1073741824).toFixed(1)} / ${(b/1073741824).toFixed(1)} ГБ` : 'Недоступно';
  const row = (label,value) => `<div class="panel-row"><span>${escapeHtml(label)}</span><strong>${escapeHtml(String(value))}</strong></div>`;
  const active = snapshot?.active;
  const current = snapshot?.active?.usage || snapshot?.state?.messages?.filter(m => m.role === 'assistant').at(-1)?.details?.usage || {};
  let body;
  if (state.rightTab === 'files') {
    body = `<div class="panel-block live-workspace-files"><p class="muted">Только файлы рабочего каталога текущего чата. Просмотр — до 128 КиБ UTF-8 текста, без редактирования; секретные файлы и служебные каталоги скрыты. Это не песочница ОС.</p><button type="button" class="button-quiet" id="live-files-refresh">Обновить список</button><label class="search-field"><span>Поиск</span><input id="live-files-search" type="search" aria-label="Поиск файлов текущего чата" placeholder="Имя файла"></label><p id="live-files-status" role="status">Загрузка списка…</p><div id="live-files-list" class="live-file-list" aria-label="Файлы текущего чата"></div><section id="live-file-preview" class="preview-content" aria-live="polite"><strong>Предпросмотр</strong><p>Выберите UTF-8 текстовый файл.</p></section></div>`;
  } else if (state.rightTab === 'resources') {
    const graph = (key, total) => {
      const points = samples.map((item,i) => {
        const value = item[key], base = total ? item[total] : 100;
        return typeof value === 'number' && typeof base === 'number' && base > 0
          ? `${(i/119*240).toFixed(1)},${(40-Math.max(0,Math.min(100,100*value/base))*.4).toFixed(1)}` : null;
      });
      if (!points.some(Boolean)) return '<span class="muted">Нет данных</span>';
      // Keep gaps separate: missing readings are not zero.
      const segments = []; let segment = [];
      for (const point of points) {
        if (point) segment.push(point);
        else if (segment.length) { segments.push(segment.join(' ')); segment = []; }
      }
      if (segment.length) segments.push(segment.join(' '));
      return `<svg class="resource-graph" viewBox="0 0 240 40" role="img" aria-label="История показателя">${segments.map(line => `<polyline fill="none" stroke="#88c79a" stroke-width="2" points="${line}"/>`).join('')}</svg>`;
    };
    const speedGraph = () => {
      const values = generationHistory.filter(value => typeof value === 'number' && Number.isFinite(value));
      if (!values.length) return '<span class="muted">Нет точных счётчиков usage во время потока</span>';
      const scale = Math.max(1, ...values); let segment = []; const segments = [];
      generationHistory.forEach((value, i) => {
        if (typeof value === 'number' && Number.isFinite(value)) segment.push(`${(i/119*240).toFixed(1)},${(40-value/scale*40).toFixed(1)}`);
        else if (segment.length) { segments.push(segment.join(' ')); segment = []; }
      });
      if (segment.length) segments.push(segment.join(' '));
      return `<svg class="resource-graph" viewBox="0 0 240 40" role="img" aria-label="История скорости по счётчику токенов">${segments.map(line => `<polyline fill="none" stroke="#88c79a" stroke-width="2" points="${line}"/>`).join('')}</svg><small>Шкала: до ${scale.toFixed(1)} ток/с</small>`;
    };
    const enabled = state.settings.resourceMetrics;
    const graphRows = [['cpu','CPU','cpu_percent'], ['ram','RAM','ram_used','ram_total'], ['gpu','GPU','gpu_percent'], ['vram','VRAM','vram_used','vram_total'], ['shared','Shared GPU','shared_gpu_bytes','ram_total']];
    body = `<div class="panel-block"><p>История до 120 секунд. Показатели собираются раз в секунду; интервал в настройках управляет обновлением отображения. Shared входит в RAM; Compute — максимальная загрузка одного двигателя.</p>${enabled.cpu ? row('CPU',num(last.cpu_percent,'%')) + row('Частота CPU',num(last.cpu_mhz,' МГц')) : ''}${enabled.ram ? row('RAM',pair(last.ram_used,last.ram_total)) : ''}${enabled.gpu ? row('GPU',num(last.gpu_percent,'%')) : ''}${enabled.compute ? row('Compute: самый загруженный движок',num(last.gpu_compute_percent,'%')) : ''}${enabled.vram ? row('VRAM',pair(last.vram_used,last.vram_total)) : ''}${enabled.shared ? row('Shared GPU',gb(last.shared_gpu_bytes)) : ''}${enabled.temp ? row('Температура',num(last.gpu_temp_c,' °C')) : ''}${enabled.power ? row('GPU мощность',num(last.gpu_watts,' Вт')) : ''}${enabled.app ? '<p>Процесс Ai-lokai</p>' + row('RAM процесса',gb(last.app_ram_bytes)) + row('CPU процесса',num(last.app_cpu_percent,'%')) : ''}${graphRows.filter(([key]) => enabled[key]).map(([,label,key,total]) => `<div class="resource-chart"><span>${label}</span>${graph(key,total)}</div>`).join('')}${enabled.speed ? `<div class="resource-chart"><span>Скорость генерации по usage</span>${speedGraph()}</div>` : ''}</div>`;
  } else {
    const limit = current.prompt_tokens, completion = current.completion_tokens;
    const total = current.total_tokens;
    const used = Number.isInteger(total) && Number.isInteger(contextSize) && total <= contextSize ? total : null;
    body = `<div class="panel-block">${row('Модель сервера',provider?.model_id || (provider?.ready ? 'Имя не сообщено' : 'Не подключена'))}${row('Идентификатор запроса',snapshot?.state?.connection?.model || 'Неизвестно')}${row('Провайдер','Локальный KoboldCpp API')}${row('Размер контекста',contextSize ?? 'Не сообщён')}${row('Занятый контекст (последний запрос)',used ?? 'Недоступно')}${row('Свободный контекст (оценка)',used !== null ? contextSize-used : 'Неизвестно')}${row('Токены промпта',typeof limit === 'number' ? limit : 'Недоступно')}${row('Рабочая папка',snapshot?.state?.workspace_dir || 'Неизвестно')}${row('Генерация',active ? 'Выполняется' : 'Не выполняется')}${row('Время хода', active && elapsed !== null ? `${elapsed.toFixed(1)} с` : '—')}${row('Инструменты',active?.tools?.filter(t => t.status === 'running').map(t => t.name).join(', ') || 'Нет активных')}${row('Разрешения',active?.permission ? 'Ожидается ответ' : 'Нет ожидающих')}${row('Токены ответа',typeof completion === 'number' ? completion : 'Недоступно')}${row('Токены Thinking',typeof current.reasoning_tokens === 'number' ? current.reasoning_tokens : 'Недоступно')}${row('Текущая скорость',typeof active?.live_metrics?.current_tps === 'number' && performance.now() - active.live_metrics._receivedAt < 3000 ? `~${active.live_metrics.current_tps.toFixed(1)} ток/с по usage` : 'Недоступно')}${row('Скорость промпта', 'Недоступно')}${row('TTFT токена', 'Недоступно')}${row('Лимит ответа',snapshot?.state?.generation_limit ?? 'Серверный предел неизвестен')}<form id="b2-limit"><label>Лимит следующего ответа <input id="b2-limit-value" type="number" min="1" max="131072" placeholder="Не задан" value="${snapshot?.state?.generation_limit ?? ''}"></label><button type="submit" class="button-quiet">Сохранить</button><p class="muted">Пустое поле: предел сервера неизвестен; настройки KoboldCpp не меняются.</p></form></div>`;
  }
  return `<div class="panel-heading"><div><span class="eyebrow">РАБОЧАЯ ОБЛАСТЬ</span><h2>Панель</h2></div><button class="icon-button" data-action="toggle-right" aria-label="Свернуть правую панель">${icon('close')}</button></div><div class="panel-tabs" role="tablist">${[['context','Контекст'],['files','Файлы'],['resources','Ресурсы']].map(([id,label]) => `<button role="tab" aria-selected="${state.rightTab === id}" data-tab="${id}">${label}</button>`).join('')}</div>${body}`;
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
  return `<div class="panel-heading"><div><span class="eyebrow">РАБОЧАЯ ОБЛАСТЬ</span><h2>Панель</h2></div><button class="icon-button" data-action="toggle-right" aria-label="Свернуть правую панель">${icon("close")}</button></div><div class="panel-tabs" role="tablist">${tabs.map(([id, label]) => `<button role="tab" aria-selected="${state.rightTab === id}" data-tab="${id}" class="${state.rightTab === id ? "active" : ""}">${label}</button>`).join("")}</div>${label}${body}`;
}
