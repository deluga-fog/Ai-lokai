import { state } from "../state/store.js";
import { icon, escapeHtml } from "./ui.js";
import { demoFiles } from "../services/demo-data.js";

const tabs = [
  ["context", "Контекст"],
  ["files", "Файлы"],
  ["changes", "Изменения"],
  ["preview", "Просмотр"],
  ["tasks", "Задачи"],
  ["resources", "Ресурсы"],
];
export function workPanel() {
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
