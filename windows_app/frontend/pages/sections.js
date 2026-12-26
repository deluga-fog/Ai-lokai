import { state } from "../state/store.js";
import { escapeHtml, icon } from "../components/ui.js";
import { demoModels } from "../services/demo-data.js";
import { modulePicker, moduleManager } from "../services/modules-demo.js";

const metadata = {
  history: [
    "История чатов",
    "ДЕМО-ДАННЫЕ",
    "Сохранённые разговоры и быстрый переход к ним.",
  ],
  memory: [
    "Память и контекст",
    "ДЕМО-ДАННЫЕ",
    "Оценка контекста и явное сжатие истории активного чата.",
  ],
  projects: [
    "Проекты",
    "РАБОЧЕЕ ПРОСТРАНСТВО",
    "Группировка задач и файлов по рабочим направлениям.",
  ],
  local: [
    "Локальные модели",
    "МОДЕЛИ И ПОДКЛЮЧЕНИЯ",
    "Библиотека GGUF и настройки запуска KoboldCpp.",
  ],
  voice: [
    "Голос · экспериментально",
    "ЭКСПЕРИМЕНТАЛЬНАЯ ФУНКЦИЯ",
    "Локальные голосовые операции пока не подтверждены на целевых устройствах.",
  ],
  cloud: [
    "Облачные модели",
    "МОДЕЛИ И ПОДКЛЮЧЕНИЯ",
    "Настройки провайдеров и доступных моделей.",
  ],
  blender: [
    "Blender",
    "ТВОРЧЕСКИЕ ИНСТРУМЕНТЫ",
    "Управление сценами и просмотр результатов.",
  ],
  cost: [
    "Статистика расходов",
    "ОБЛАЧНЫЕ МОДЕЛИ",
    "Фактические расходы доступны только после подключения учёта.",
  ],
  diagnostics: [
    "Диагностика",
    "ПОДДЕРЖКА",
    "Проверка компонентов и журналов приложения.",
  ],
  modules: [
    "Модули",
    "СОСТАВ ПРИЛОЖЕНИЯ",
    "Предварительный выбор компонентов и профилей · демонстрация",
  ],
  settings: [
    "Настройки",
    "ПРИЛОЖЕНИЕ",
    "Оформление и поведение демонстрационного интерфейса.",
  ],
};
const table = (heads, rows) =>
  `<div class="table-wrap"><table><thead><tr>${heads.map((x) => `<th>${escapeHtml(x)}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((x) => `<td>${escapeHtml(x)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const unavailable = (text) =>
  `<div class="notice-box"><strong>Не подключено</strong><p>${text}</p></div>`;
const card = (ico, title, text) =>
  `<article class="feature-card">${icon(ico)}<h3>${title}</h3><p>${text}</p></article>`;

function settings() {
  const s = state.settings;
  return `<div class="settings-grid"><section class="settings-card"><h2>Интерфейс</h2><label>Язык интерфейса <select data-setting="language"><option value="ru" ${s.language === "ru" ? "selected" : ""}>Русский</option><option value="en" ${s.language === "en" ? "selected" : ""}>English</option></select></label><p>Выбор языка сохраняется в настройках этого приложения.</p><label>Масштаб интерфейса <output id="scale-value">${s.scale}%</output><input type="range" data-setting="scale" min="80" max="150" step="5" value="${s.scale}"></label><label>Размер текста сообщений <output id="textSize-value">${s.textSize} px</output><input type="range" data-setting="textSize" min="14" max="24" value="${s.textSize}"></label><label class="check-row"><input data-setting="wrapCode" type="checkbox" ${s.wrapCode ? "checked" : ""}> Переносить длинные строки кода</label><label class="check-row"><input data-setting="reducedMotion" type="checkbox" ${s.reducedMotion ? "checked" : ""}> Уменьшить анимацию</label><label class="check-row"><input data-setting="enterSends" type="checkbox" ${s.enterSends ? "checked" : ""}> Enter добавляет сообщение в демо-чат</label><label>Режим интерфейса <select data-setting="mode"><option value="simple" ${s.mode === "simple" ? "selected" : ""}>Обычный</option><option value="advanced" ${s.mode === "advanced" ? "selected" : ""}>Расширенный</option></select></label></section><section class="settings-card"><h2>Хранение настроек</h2><p>Настройки, черновики и выбранные состояния демо-модулей хранятся в localStorage этого браузера. Они не влияют на существующую установку и не синхронизируются с ядром.</p><button class="button-quiet" data-action="reset-settings">Полный сброс настроек и демо-модулей</button><div class="notice-box"><strong>Безопасность</strong><p>Ключи API и реальные конфигурации здесь не вводятся.</p></div></section></div>`;
}

export function sectionPage(page) {
  const [title, kicker, description] = metadata[page] || metadata.diagnostics;
  let body = "";
  if (page === "settings") body = settings();
  if (page === "voice") body = unavailable("Голосовая функция экспериментальная и не подтверждена на целевых устройствах. В демо-режиме микрофон и аудио не используются.");
  if (page === "modules")
    body = `<div class="notice-box"><strong>Только макет · ничего не установлено и не проверялось</strong><p>Выбор показывает будущий состав и не устанавливает, не отключает и не удаляет компоненты. Текстовый чат может обсуждать код без инструментов разработки.</p></div><div class="settings-card"><h2>Состав · пример</h2>${modulePicker(state.demoModules, state.demoProfile)}<button class="button-primary" data-action="preview-modules">Применить выбор к модели и показать меню</button> <button class="button-secondary" data-action="reset-module-preview">Показать все разделы</button></div>${moduleManager(state.demoModuleStates, state.demoProjects, state.demoProject, state.demoPermissions)}<div class="notice-box"><strong>Менеджер пакетов ещё не реализован</strong><p>Установка, обновление, проверка версий, поиск программ и удаление зависимостей недоступны. Пользовательские данные не затрагиваются.</p></div>`;
  if (page === "history")
    body = `<div class="section-toolbar"><input class="field" id="history-search" placeholder="Поиск в примерах" aria-label="Поиск в истории"><button class="button-quiet" data-action="new-chat">Новый демо-чат</button></div>${table(
      ["Диалог", "Последнее изменение", "Источник"],
      [
        ["Демонстрационный проект", "Пример", "Демо"],
        ["Новый чат", "Текущий сеанс", "Демо"],
      ],
    )}<button class="button-primary section-action" data-action="load-demo">Открыть пример чата</button>${unavailable("Реальные чаты не читаются и не сохраняются.")}`;
  if (page === "memory")
    body = `<div class="settings-card"><h2>Демо-контекст</h2><p>Реальные сообщения, заметки и compaction здесь не читаются и не изменяются.</p></div>${unavailable("Оценка контекста и явное сжатие доступны только в подключённом Desktop B1.")}`;
  if (page === "projects")
    body = `<div class="feature-grid">${card("folder", "Демонстрационный проект", "Пример организации чатов, файлов и задач. Не связан с реальной папкой.")}${card("shield", "Права доступа", "Существующие ограничения ядра будут применены после интеграции.")}</div>${unavailable("Создание проектов и привязка папок пока недоступны.")}`;
  if (page === "local")
    body = `<div class="section-toolbar"><input class="field" id="model-search" placeholder="Поиск моделей" aria-label="Поиск моделей"><button class="button-quiet" data-action="unavailable">Найти GGUF</button></div>${table(
      ["Модель · пример", "Размер", "Контекст", "Состояние"],
      demoModels.map((m) => [m.name, m.size, m.context, m.status]),
    )}<div class="settings-card"><h2>Профиль запуска · демонстрация</h2><div class="form-grid"><label>Контекст<select><option>16 384</option><option>8 192</option><option>32 768</option></select></label><label>GPU Layers<input class="field" type="number" value="0" min="0"></label><label>CPU Threads<input class="field" type="number" value="4" min="1"></label><label>MMProj<select><option>Не выбран</option></select></label></div><p>Демонстрационные значения не применяются и не отражают ваше оборудование.</p><button class="button-primary" data-action="unavailable">Запустить модель</button></div>`;
  if (page === "cloud")
    body = `<div class="feature-grid">${card("cloud", "Arena API", "Список моделей будет получаться от сервиса после подключения.")}${card("shield", "Безопасность", "API-ключи не вводятся и не сохраняются в этом демонстрационном интерфейсе.")}</div>${unavailable("Подключение Arena недоступно. Учёт расходов и лимиты не являются финансовой защитой.")}`;
  if (page === "blender")
    body = `<div class="feature-grid">${card("cube", "Проект сцены", "Открытие .blend, камеры, ракурсы и просмотр атласа.")}${card("activity", "Статистика сцены", "Геометрия и свойства модели, без обязательного рендера.")}${card("history", "История версий", "Восстановление копий с подтверждением пользователя.")}${card("shield", "Подтверждение", "Запуск Blender и Python-кода остаётся под контролем пользователя.")}</div><div class="settings-card"><h2>Параметры рендера · демонстрация</h2><div class="form-grid"><label>Движок<select><option>Не определён</option><option>Solid · пример</option><option>Eevee · пример</option><option>Cycles · пример</option></select></label><label>Samples<input class="field" type="number" min="1" value="64"></label></div><button class="button-primary" data-action="unavailable">Открыть проект</button></div>${unavailable("Версия Blender, сцена и доступные движки не обнаруживались.")}`;
  if (page === "tools")
    body = `${table(
      ["Инструмент", "Действие", "Разрешение"],
      [
        ["Файлы", "Чтение и запись", "Определяется ядром"],
        ["Команды", "Запуск кода", "Требуется подтверждение"],
        ["Blender", "Работа со сценой", "Требуется подтверждение"],
      ],
    )}<button class="button-quiet section-action" data-action="permission-demo">Посмотреть пример запроса разрешения</button>${unavailable("Правила инструментов не изменяются; диалог является демонстрацией.")}`;
  if (page === "skills")
    body = unavailable("Встроенные навыки доступны только после подключения к локальному Python-ядру.");
  if (page === "cost")
    body = `<div class="feature-grid">${card("chart", "Текущий запрос", "Стоимость неизвестна")}${card("chart", "За всё время", "Данные недоступны")}</div>${unavailable("Учёт расходов и бюджетные ограничения не подключены. Данные здесь не являются балансом Arena.")}`;
  if (page === "diagnostics")
    body = `${table(
      ["Компонент", "Состояние"],
      [
        ["Python-ядро", "Не подключено"],
        ["KoboldCpp", "Не проверялся"],
        ["Blender", "Не проверялся"],
        ["Сеть", "Не проверялась"],
      ],
    )}<button class="button-quiet section-action" data-action="unavailable">Запустить диагностику</button>`;
  return `<section class="page section-screen"><div class="page-heading"><div><span class="page-kicker">${kicker}</span><h1>${title}</h1><p class="lead">${description}</p></div><span class="state-badge">Демонстрация · этап A</span></div><div class="page-divider"></div>${body}</section>`;
}

export function liveMemoryPage() {
  return `<section class="section-screen live-memory"><h1>Память и контекст</h1><p>Показывает оценку контекста текущего чата. Автоматический порог и правила сжатия задаются существующим Python-ядром и здесь не меняются.</p><section class="settings-card"><h2>Текущий чат</h2><div id="live-context-data" role="status" aria-live="polite">Загрузка оценки контекста…</div><div class="live-memory-actions"><button type="button" id="live-context-refresh">Обновить оценку</button> <button type="button" id="live-context-compact">Сжать контекст через ядро</button></div><p id="live-context-status" role="status" aria-live="polite"></p></section><section class="settings-card"><h2>Что именно считается памятью</h2><p>Здесь отображаются сообщения и compaction текущего чата. Оценка использует существующие функции ядра <code>_est_tokens</code>, usage-калибровку и <code>_ctx_used</code>, поэтому это ориентир, а не точный tokenizer-подсчёт.</p><p>Ручное сжатие вызывает тот же <code>_auto_compact</code>/<code>/compact</code>, сохраняет историю и не меняет автоматический порог. Оно отправит историю текущего чата на настроенный локальный OpenAI-совместимый endpoint; если endpoint проксирует внешний платный сервис, возможны передача данных и расходы. При неопределённом результате автоповтора нет.</p><p>Пользовательские <code>MY_NOTES.md</code> сейчас не загружаются в контекст; эта страница не читает и не редактирует их.</p></section></section>`;
}

export function titleFor(page) {
  return metadata[page]?.[0] || "Чат";
}
