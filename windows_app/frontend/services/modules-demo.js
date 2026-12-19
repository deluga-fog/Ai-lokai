// UI examples only: not a package registry, manifest, or actual installer.
export const modules = [
  {
    id: "cloud",
    name: "Облачные нейросети",
    description: "Arena API и совместимые провайдеры",
  },
  {
    id: "local",
    name: "Локальные нейросети",
    description: "KoboldCpp, GGUF и оборудование",
  },
  {
    id: "coding",
    name: "Программирование",
    description: "Инструменты разработки, Git и терминал",
  },
  {
    id: "blender",
    name: "Blender и 3D",
    description: "Сцены, анализ и рендер",
  },
  {
    id: "images",
    name: "Генерация изображений",
    description: "Управление моделями изображений · возможный будущий модуль",
  },
  {
    id: "vision",
    name: "Компьютерное зрение",
    description: "Распознавание и разметка · возможный будущий модуль",
  },
  {
    id: "voice",
    name: "Голосовое управление",
    description: "Распознавание и синтез речи",
  },
  {
    id: "telegram",
    name: "Telegram",
    description: "Удалённое управление · возможный будущий модуль",
  },
];
export const profiles = {
  ordinary: { label: "Обычный пользователь", ids: ["cloud"] },
  local: { label: "Локальный ИИ", ids: ["local", "vision"] },
  coding: { label: "Программист", ids: ["coding"] },
  artist: { label: "3D-художник", ids: ["blender", "images", "vision"] },
  images: { label: "Генерация изображений", ids: ["images"] },
  full: { label: "Полная установка", ids: modules.map((m) => m.id) },
  custom: { label: "Выборочная установка", ids: null },
};
export function moduleChoices(selected) {
  return `<div class="module-choices"><label class="module-choice"><input type="checkbox" checked disabled><span><strong>Ai-lokai Core · обязательно</strong><small>Интерфейс, история, настройки и разрешения</small></span></label>${modules.map((m) => `<label class="module-choice"><input type="checkbox" data-demo-module="${m.id}" ${selected.includes(m.id) ? "checked" : ""}><span><strong>${m.name}</strong><small>${m.description}</small></span></label>`).join("")}</div>`;
}
export function modulePicker(selected, currentProfile = "custom") {
  return `<label>Профиль · пример <select class="field" id="module-profile">${Object.entries(
    profiles,
  )
    .map(
      ([id, p]) =>
        `<option value="${id}" ${id === currentProfile ? "selected" : ""}>${p.label}</option>`,
    )
    .join(
      "",
    )}</select></label>${moduleChoices(selected)}<p class="module-note">Размер загрузки: неизвестен — сведения о пакетах не подключены. Модели и сторонние программы могут требовать дополнительного места.</p>`;
}

// State machine is synthetic, kept in memory, and has no authority over Core.
export const demoProjects = [
  { id: "project-a", name: "Проект А · пример" },
  { id: "project-b", name: "Проект Б · пример" },
];
export const moduleStates = ["absent", "disabled", "active"];
export function initialModuleState() {
  return Object.fromEntries(
    modules.map(({ id }) => [
      id,
      id === "local" ? "disabled" : id === "blender" ? "absent" : "active",
    ]),
  );
}
export function initialProjectModules() {
  return Object.fromEntries(
    demoProjects.map(({ id }) => [
      id,
      Object.fromEntries(modules.map((m) => [m.id, true])),
    ]),
  );
}
export function effectiveModule(statuses, projectModules, project, id) {
  return statuses[id] === "active" && projectModules[project]?.[id] === true;
}
export function moduleManager(statuses, projectModules, project, permissions) {
  const projectName = demoProjects.find((p) => p.id === project)?.name || "";
  return `<div class="settings-card"><h2>Состояния компонентов · симуляция</h2><p>Выберите условное состояние, затем настройте активацию для проекта и разрешение инструментов. Это не проверка установленного ПО и не настоящие разрешения.</p>
    <label>Демо-проект <select class="field" id="module-project">${demoProjects.map((p) => `<option value="${p.id}" ${p.id === project ? "selected" : ""}>${p.name}</option>`).join("")}</select></label>
    <div class="module-manager">${modules
      .map((m) => {
        const status = statuses[m.id];
        const effective = effectiveModule(
          statuses,
          projectModules,
          project,
          m.id,
        );
        return `<article class="module-card" data-module-card="${m.id}"><div><strong>${m.name}</strong><small>${m.description}</small></div><label>Состояние · демо<select class="field" data-module-status="${m.id}"><option value="absent" ${status === "absent" ? "selected" : ""}>Не установлен</option><option value="disabled" ${status === "disabled" ? "selected" : ""}>Установлен, отключён</option><option value="active" ${status === "active" ? "selected" : ""}>Установлен, активен</option></select></label><label class="check-row"><input type="checkbox" data-project-module="${m.id}" ${projectModules[project]?.[m.id] ? "checked" : ""} ${status !== "active" ? "disabled" : ""}> Активен для проекта</label><label>Разрешение инструментов · демо<select class="field" data-module-permission="${m.id}"><option value="ask" ${permissions[m.id] === "ask" ? "selected" : ""}>Спрашивать</option><option value="deny" ${permissions[m.id] === "deny" ? "selected" : ""}>Запрещено</option><option value="allow" ${permissions[m.id] === "allow" ? "selected" : ""}>Разрешено · пример</option></select></label><p class="module-effective">${effective ? "Активен для" : "Не активен для"} ${projectName}. ${effective && permissions[m.id] !== "deny" ? "Условно доступен после проверки разрешений." : "Инструменты и Skills недоступны в модели."}</p></article>`;
      })
      .join("")}</div></div>`;
}
