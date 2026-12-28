import { icon } from "./ui.js";
import { state } from "../state/store.js";
import { effectiveModule } from "../services/modules-demo.js";

const items = [
  ["chat", "chat", "Чат"],
  ["history", "history", "История чатов"],
  ["memory", "history", "Память и контекст"],
  ["projects", "folder", "Проекты"],
  ["local", "chip", "Локальные модели"],
  ["voice", "activity", "Голос · экспериментально"],
  ["cloud", "cloud", "Облачные модели"],
  ["blender", "cube", "Blender"],
  ["cost", "chart", "Расходы"],
  ["diagnostics", "activity", "Диагностика"],
  ["modules", "tool", "Модули"],
  ["settings", "settings", "Настройки"],
];

export function shell() {
  const live = Boolean(document.querySelector('meta[name="b1-csrf"]'));
  const liveNavigation = `
    <nav class="desktop-nav" aria-label="Разделы">
      <button data-page="chat" class="nav-item">${icon("chat")}<span>Чат</span></button>
      <button data-page="projects" class="nav-item">${icon("folder")}<span>Проекты</span></button>
      <details class="desktop-nav-more desktop-nav-models" id="desktop-models-nav">
        <summary class="nav-item">${icon("chip")}<span>Модели</span></summary>
        <div class="desktop-nav-more-links">
          <button data-page="local" class="nav-item">${icon("chip")}<span>Локальные модели</span></button>
          <button data-page="cloud" class="nav-item" hidden>${icon("cloud")}<span>Облачные модели</span></button>
        </div>
      </details>
      <button data-page="modules" class="nav-item">${icon("tool")}<span>Модули</span></button>
      <button data-page="diagnostics" class="nav-item">${icon("activity")}<span>Диагностика</span></button>
      <button data-page="settings" class="nav-item">${icon("settings")}<span>Настройки</span></button>
      <details class="desktop-nav-more" id="desktop-nav-more">
        <summary class="nav-item">${icon("menu")}<span>Другие функции</span></summary>
        <div class="desktop-nav-more-links">
          <button data-page="memory" class="nav-item">${icon("history")}<span>Память и контекст</span></button>
          <button data-page="voice" class="nav-item">${icon("activity")}<span>Голос · экспериментально</span></button>
          <button data-page="cost" class="nav-item">${icon("chart")}<span>Расходы и использование</span></button>
          <button data-page="blender" class="nav-item" hidden>${icon("cube")}<span>Blender</span></button>
        </div>
      </details>
    </nav>
    <section class="sidebar-recent" aria-label="Недавние чаты">
      <div class="sidebar-recent-heading">НЕДАВНИЕ ЧАТЫ</div>
      <nav class="b1-live-history" id="b1-sessions" aria-label="Недавние чаты"></nav>
      <button data-page="history" class="nav-item nav-archive-link">${icon("search")}<span>История и поиск</span></button>
    </section>`;
  const demoNavigation = `<nav class="desktop-nav" aria-label="Разделы">${items
    .filter(
      ([id]) =>
        !state.modulePreview ||
        !{ local: "local", cloud: "cloud", blender: "blender" }[id] ||
        effectiveModule(
          state.demoModuleStates,
          state.demoProjects,
          state.demoProject,
          { local: "local", cloud: "cloud", blender: "blender" }[id],
        ),
    )
    .map(
      ([id, ico, label]) =>
        `${id === "local" ? '<div class="nav-title nav-title-inner">ВОЗМОЖНОСТИ</div>' : ""}<button data-page="${id}" class="nav-item ${state.page === id ? "active" : ""}">${icon(ico)}<span>${label}</span></button>`,
    )
    .join("")}</nav>`;
  return `<div class="desktop-shell ${state.settings.sidebarOpen ? "" : "left-collapsed"} ${state.settings.rightOpen ? "" : "right-collapsed"}">
    <aside class="desktop-sidebar" aria-label="Основная навигация">
      <div class="brand"><div class="brand-mark"><span></span><span></span><span></span><span></span></div><div><strong>AI-lokai</strong><small>DESKTOP</small></div><span class="brand-version">v0.2 · A</span></div>
      <button id="${live ? "b1-new" : "new-chat"}" class="new-chat" data-action="new-chat">${icon("plus")} Новый чат</button>
      <div class="nav-title">РАБОЧЕЕ ПРОСТРАНСТВО</div>
      ${live ? liveNavigation : demoNavigation}
      <div class="side-status"><span class="status-dot"></span><div><strong>Нет подключения к модели</strong><small>Локальный деморежим</small></div></div>
    </aside>
    <div class="resize-handle left-resize" role="separator" aria-orientation="vertical" aria-label="Изменить ширину левой панели" aria-valuemin="190" aria-valuemax="330" aria-valuenow="${state.settings.sidebarWidth}" tabindex="0"></div>
    <button class="panel-scrim" data-action="close-panels" aria-label="Закрыть панель" hidden></button>
    <section class="desktop-main">
      <header class="topbar"><div class="top-left"><button class="icon-button" data-action="toggle-left" title="Свернуть или открыть меню" aria-label="Переключить левую панель">${icon("menu")}</button><span class="breadcrumb">Рабочее пространство</span><span class="crumb-sep">/</span><strong id="page-title">Чат</strong></div><div class="window-drag-region pywebview-drag-region" aria-hidden="true" title="Перетащите, чтобы переместить окно"></div><div class="top-right"><span class="preview-badge"><span></span> ДЕМО · ЭТАП A</span><button class="help-button" data-action="wizard">Первый запуск ${icon("arrow")}</button><button class="icon-button" data-action="toggle-right" title="Данные чата" aria-label="Открыть данные чата" aria-expanded="false" aria-controls="work-panel">${icon("info")}</button><div class="window-controls" role="group" aria-label="Управление окном" hidden><button type="button" class="window-control" data-action="window-minimize" title="Свернуть окно" aria-label="Свернуть окно">${icon("minimize")}</button><button type="button" class="window-control" data-action="window-toggle-maximize" title="Развернуть окно" aria-label="Развернуть окно">${icon("maximize")}</button><button type="button" class="window-control" data-action="window-close" title="Закрыть окно" aria-label="Закрыть окно">${icon("close")}</button></div></div></header>
      <main id="content" tabindex="-1"></main>
      <footer class="footer"><span><span class="status-dot"></span> Модель не подключена</span><span>CPU — &nbsp; RAM — &nbsp; GPU — &nbsp; VRAM —</span><span class="footer-right">Демо · данные модели и файлов не используются</span></footer>
    </section>
    <div class="resize-handle right-resize" role="separator" aria-orientation="vertical" aria-label="Изменить ширину правой панели" aria-valuemin="260" aria-valuemax="480" aria-valuenow="${state.settings.rightWidth}" tabindex="0"></div>
    <aside id="work-panel" class="work-panel" aria-label="Рабочая панель"></aside>
    <aside id="b1-task-dock" class="b1-task-dock" aria-label="Текущая длительная задача" hidden></aside>
  </div>`;
}
