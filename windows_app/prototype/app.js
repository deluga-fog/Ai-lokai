"use strict";
// Static design prototype: no network calls, native bridge, storage or agent access.
const icon = (name) =>
  `<svg aria-hidden="true"><use href="#i-${name}"></use></svg>`;
const pages = {
  history: {
    title: "История чатов",
    kicker: "РАБОЧЕЕ ПРОСТРАНСТВО",
    description:
      "Все диалоги в одном месте. Существующие чаты останутся в вашей папке данных.",
    cards: [
      [
        "history",
        "История диалогов",
        "Поиск и возвращение к сохранённым разговорам.",
      ],
      [
        "shield",
        "Ваши данные",
        "Импорт существующих чатов планируется без удаления исходных файлов.",
      ],
    ],
    empty:
      "История не подключена|На этом этапе прототип не читает и не сохраняет чаты.",
  },
  projects: {
    title: "Проекты",
    kicker: "РАБОЧЕЕ ПРОСТРАНСТВО",
    description:
      "Организуйте работу по задачам и папкам. Проекты помогут быстро возвращаться к нужному контексту.",
    cards: [
      [
        "folder",
        "Рабочие папки",
        "Планируется привязка проекта к выбранной пользователем директории.",
      ],
      [
        "shield",
        "Границы доступа",
        "Действия с файлами будут проходить через существующие проверки агента.",
      ],
    ],
    empty: "Проекты ещё не подключены|Никакие папки и файлы не создаются.",
  },
  local: {
    title: "Локальные модели",
    kicker: "МОДЕЛИ И ПОДКЛЮЧЕНИЯ",
    description:
      "Управляйте моделями GGUF и локальным сервером KoboldCpp из одного окна.",
    cards: [
      [
        "chip",
        "Библиотека моделей",
        "Выбор GGUF, проверка размера и квантизации.",
      ],
      [
        "settings",
        "Параметры запуска",
        "Контекст, GPU Layers, CPU-потоки, mmproj и поддерживаемый Thinking.",
      ],
      [
        "activity",
        "Состояние сервера",
        "Загрузка, готовность и использование памяти.",
      ],
      [
        "shield",
        "Режимы и разрешения",
        "Инструменты выбираются отдельно для Chat и Agent, а действия проверяются общими правилами безопасности.",
      ],
    ],
    empty:
      "Сервер не подключён|Список моделей и параметры являются частью будущей интеграции, а не текущими данными компьютера.",
  },
  cloud: {
    title: "Облачные модели",
    kicker: "МОДЕЛИ И ПОДКЛЮЧЕНИЯ",
    description:
      "Подключение моделей через API с отдельным контролем доступа и предупреждением о расходах.",
    cards: [
      [
        "cloud",
        "Arena API",
        "В будущем список моделей будет получаться от сервиса, а не из фиксированного каталога.",
      ],
      [
        "shield",
        "Ключи и данные",
        "Хранение ключей и передача истории требуют отдельной проверки безопасности.",
      ],
    ],
    empty:
      "Интеграция не подключена|Учёт расходов и ограничения бюджета Arena ещё не готовы и не являются финансовой защитой.",
  },
  blender: {
    title: "Blender",
    kicker: "ТВОРЧЕСКИЕ ИНСТРУМЕНТЫ",
    description:
      "Работа со сценами через установленный Blender и существующий Python API агента.",
    cards: [
      [
        "cube",
        "Работа со сценой",
        "Открытие и создание .blend через установленную версию Blender.",
      ],
      [
        "activity",
        "Проверка модели",
        "Информация о геометрии и атлас ракурсов без отдельных изображений.",
      ],
      [
        "history",
        "Версии проекта",
        "Сохранение копий и восстановление в отдельный файл.",
      ],
      [
        "shield",
        "Подтверждение действий",
        "Запуск кода и операции со сценой требуют разрешения пользователя.",
      ],
    ],
    empty:
      "Blender не подключён|Путь к программе не определён. Операции и отображаемые параметры пока не выполняются.",
  },
  tools: {
    title: "Инструменты",
    kicker: "ВОЗМОЖНОСТИ АГЕНТА",
    description:
      "Действия агента и правила их подтверждения — в одном разделе.",
    cards: [
      [
        "folder",
        "Работа с файлами",
        "Чтение и запись с учётом существующих ограничений рабочей папки.",
      ],
      [
        "tool",
        "Команды и код",
        "Существующая система разрешений остаётся обязательной.",
      ],
      [
        "search",
        "Поиск и страницы",
        "Доступные в ядре инструменты поиска и чтения информации.",
      ],
      [
        "shield",
        "Безопасность",
        "Границы доступа и запросы подтверждения не должны ослабляться.",
      ],
    ],
    empty:
      "Настройки инструментов пока недоступны|Этот экран показывает запланированную структуру.",
  },
  tasks: {
    title: "Фоновые задачи",
    kicker: "РАБОЧЕЕ ПРОСТРАНСТВО",
    description: "Здесь будет виден ход длительных операций и их состояние.",
    cards: [
      [
        "task",
        "Состояние задач",
        "Прогресс, завершение и ошибки — без отдельных терминальных окон.",
      ],
      [
        "activity",
        "Журнал событий",
        "Детали работы процессов и действий агента.",
      ],
    ],
    empty:
      "Очередь не подключена|Фоновые задачи пока не запускаются и не отслеживаются.",
  },
  cost: {
    title: "Статистика расходов",
    kicker: "ОБЛАЧНЫЕ МОДЕЛИ",
    description:
      "Фактическая стоимость запросов, если её возвращает провайдер.",
    cards: [
      [
        "chart",
        "Учёт запросов",
        "Отдельные итоги для чата и периодов планируются на основе фактического usage.",
      ],
      [
        "shield",
        "Ограничения",
        "Локальные показатели не являются балансом аккаунта провайдера.",
      ],
    ],
    empty:
      "Учёт расходов не готов|Бюджетные ограничения не действуют. Не полагайтесь на этот экран для контроля списаний.",
  },
  settings: {
    title: "Настройки",
    kicker: "ПРИЛОЖЕНИЕ",
    description:
      "Место для управления данными, внешним видом и поведением приложения.",
    cards: [
      [
        "folder",
        "Папка данных",
        "Разделение данных пользователя и файлов программы.",
      ],
      [
        "settings",
        "Поведение приложения",
        "Язык, запуск и настройки интерфейса.",
      ],
      ["shield", "Приватность", "Подтверждение операций и хранение секретов."],
      ["cloud", "Подключения", "Настройки локальных и облачных сервисов."],
    ],
    empty: "Настройки не подключены|Изменения на этом экране не сохраняются.",
  },
  diagnostics: {
    title: "Диагностика",
    kicker: "ПОДДЕРЖКА",
    description: "Проверяйте готовность компонентов и находите причины ошибок.",
    cards: [
      [
        "activity",
        "Проверка компонентов",
        "Планируется диагностика сервера, модели и доступных зависимостей.",
      ],
      [
        "task",
        "Журналы",
        "Просмотр логов с исключением секретов и чувствительных данных.",
      ],
    ],
    empty:
      "Диагностика ещё не подключена|Проверки системы или сети в прототипе не запускаются.",
  },
};
const view = document.getElementById("view");
const title = document.getElementById("pageTitle");
const sidebar = document.getElementById("sidebar");
function renderPage(page) {
  if (page === "chat") {
    title.textContent = "Новый чат";
    view.replaceChildren(
      document.getElementById("chatTemplate").content.cloneNode(true),
    );
    document
      .getElementById("openSetup")
      .addEventListener("click", () => showWizard(0));
  } else if (pages[page]) {
    const p = pages[page];
    title.textContent = p.title;
    const [emptyTitle, emptyBody] = p.empty.split("|");
    view.innerHTML = `<section class="page"><div class="page-heading"><div><span class="page-kicker">${p.kicker}</span><h1>${p.title}</h1><p class="lead">${p.description}</p></div><span class="state-badge">В разработке</span></div><div class="page-divider"></div><div class="feature-grid">${p.cards.map(([i, t, d]) => `<article class="feature-card">${icon(i)}<h3>${t}</h3><p>${d}</p></article>`).join("")}</div><div class="empty-state"><strong>${emptyTitle}</strong>${emptyBody}</div></section>`;
  } else return;
  document
    .querySelectorAll(".nav-item")
    .forEach((button) =>
      button.classList.toggle("active", button.dataset.page === page),
    );
  sidebar.classList.remove("open");
}
const wizard = [
  {
    title: "Добро пожаловать",
    description:
      "Настроим рабочую среду в несколько шагов. Необязательные пункты можно будет пропустить.",
    box: "Предварительный просмотр|Мастер пока демонстрирует будущие шаги. Никакие настройки не сохраняются, файлы не изменяются.",
  },
  {
    title: "Папка для данных",
    description:
      "Выберите, где будут храниться чаты, настройки и рабочие файлы. Программные файлы останутся отдельно.",
    box: "Выбор директории|Проводник Windows будет подключён на этапе интеграции. Здесь путь не выбирается.",
  },
  {
    title: "Компьютер и модели",
    description:
      "Приложение сможет показать доступные CPU, RAM, GPU и видеопамять, а также найти локальные модели GGUF.",
    box: "Оборудование и модели|В этом просмотре сканирование не выполняется. Обнаружение будет проверяться на Windows.",
  },
  {
    title: "Подключения",
    description:
      "Выберите локальный сервер или облачный API. Установка и подключение необязательны на первом шаге.",
    box: "Локально или в облаке|KoboldCpp и Blender будут обнаруживаться отдельно. Платные функции и незавершённые лимиты расходов будут явно обозначены.",
  },
  {
    title: "Существующая установка",
    description:
      "Предусмотрим возможность использовать существующую установку D:\\AI без повторного скачивания моделей.",
    box: "Бережный импорт|Исходные модели, чаты и настройки не будут удаляться. Перенос и проверка путей пока не подключены.",
  },
];
let currentWizard = 0;
function showWizard(step) {
  currentWizard = Math.max(0, Math.min(step, wizard.length - 1));
  const item = wizard[currentWizard];
  const [boxTitle, boxBody] = item.box.split("|");
  document.getElementById("modalRoot").innerHTML =
    `<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="wizardTitle"><div class="modal-side"><h2>Первый запуск</h2><p>Подготовка Ai-lokai Desktop</p><div class="wizard-steps">${["Начало", "Папка данных", "Оборудование", "Подключения", "Импорт"].map((name, i) => `<div class="wizard-step ${i === currentWizard ? "active" : ""}"><b>0${i + 1}</b>${name}</div>`).join("")}</div></div><div class="wizard-main"><div class="modal-head"><span class="eyebrow">ШАГ ${currentWizard + 1} ИЗ ${wizard.length}</span><button id="closeWizard" aria-label="Закрыть">${icon("close")}</button></div><h3 id="wizardTitle">${item.title}</h3><p class="modal-description">${item.description}</p><div class="wizard-info"><strong>${boxTitle}</strong>${boxBody}</div><div class="modal-label">ПРОТОТИП · НИЧЕГО НЕ ИЗМЕНЯЕТ</div><div class="modal-actions"><button class="button-secondary" id="wizardBack" ${currentWizard === 0 ? "disabled" : ""}>Назад</button><button class="button-primary" id="wizardNext">${currentWizard === wizard.length - 1 ? "Завершить просмотр" : "Продолжить"}</button></div></div></section></div>`;
  document.getElementById("closeWizard").onclick = closeWizard;
  document.getElementById("wizardBack").onclick = () =>
    showWizard(currentWizard - 1);
  document.getElementById("wizardNext").onclick = () =>
    currentWizard === wizard.length - 1
      ? closeWizard()
      : showWizard(currentWizard + 1);
  document.getElementById("closeWizard").focus();
}
function closeWizard() {
  document.getElementById("modalRoot").replaceChildren();
  document.getElementById("setupTop").focus();
}
document.addEventListener("click", (event) => {
  const btn = event.target.closest("[data-page]");
  if (btn) renderPage(btn.dataset.page);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (document.getElementById("modalRoot").firstElementChild) closeWizard();
    else sidebar.classList.remove("open");
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "n") {
    event.preventDefault();
    renderPage("chat");
  }
});
document
  .getElementById("setupTop")
  .addEventListener("click", () => showWizard(0));
document
  .getElementById("menuToggle")
  .addEventListener("click", () => sidebar.classList.toggle("open"));
renderPage("chat");
