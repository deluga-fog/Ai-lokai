import { state } from "../state/store.js";
import { escapeHtml, icon } from "./ui.js";
import { modulePicker } from "../services/modules-demo.js";
const steps = [
  [
    "Добро пожаловать",
    "Настройка интерфейса наглядно показывает этапы будущего мастера. Никаких реальных изменений не выполняется.",
  ],
  [
    "Директория данных",
    "Укажите пример пути к данным. Проводник и сохранение настоящей папки пока не подключены.",
  ],
  [
    "Обнаружение оборудования",
    "CPU, GPU, RAM и VRAM будут определяться после подключения системы.",
  ],
  [
    "Импорт существующей установки",
    "Выбор существующей папки и проверка пути будут доступны только через подключённый менеджер; данные не перемещаются.",
  ],
  [
    "Локальные модели",
    "Поиск GGUF и выбор KoboldCpp будут доступны на следующем этапе.",
  ],
  [
    "Облачные провайдеры",
    "Подключение API и любые платные запросы сейчас отключены.",
  ],
  [
    "Выбор компонентов",
    "Выберите демонстрационный профиль. Ничего не скачивается и не устанавливается.",
  ],
  [
    "Разрешения и безопасность",
    "Существующие запросы подтверждения будут сохранены. Агент не является песочницей ОС.",
  ],
  [
    "Завершение настройки",
    "Это просмотр шагов: файлы и конфигурация компьютера не изменены.",
  ],
];
export function wizard() {
  const step = state.wizardStep;
  const [title, text] = steps[step];
  const content =
    step === 1
      ? `<label>Путь · демонстрация<input id="wizard-path" class="field" placeholder="Абсолютный путь к существующей папке" value="${escapeHtml(state.wizardValues.path || "")}"></label>`
      : step === 6
        ? modulePicker(state.demoModules, state.demoProfile)
        : step === 5
          ? '<div class="choice-row"><label><input type="radio" name="provider" checked> Локальный режим · пример</label><label><input type="radio" name="provider"> Облачный режим · пример</label></div>'
          : '<div class="wizard-info"><strong>Только демонстрация</strong>Обнаружение, импорт и изменение файлов не выполняются.</div>';
  return `<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="wizard-title"><div class="modal-side"><h2>Первый запуск</h2><p>AI-lokai Desktop · демо</p><div class="wizard-steps">${steps.map(([name], i) => `<div class="wizard-step ${i === step ? "active" : ""}"><b>${String(i + 1).padStart(2, "0")}</b>${name}</div>`).join("")}</div></div><div class="wizard-main"><div class="modal-head"><span class="eyebrow">ШАГ ${step + 1} ИЗ ${steps.length}</span><button data-action="close-modal" aria-label="Закрыть">${icon("close")}</button></div><h3 id="wizard-title">${title}</h3><p class="modal-description">${text}</p>${content}<div class="modal-label">ДЕМОНСТРАЦИЯ · ИЗМЕНЕНИЯ НЕ ПРИМЕНЯЮТСЯ</div><div class="modal-actions"><button class="button-secondary" data-action="wizard-back" ${step === 0 ? "disabled" : ""}>Назад</button><div><button class="button-secondary" data-action="wizard-skip">Пропустить</button> <button class="button-primary" data-action="wizard-next">${step === steps.length - 1 ? "Завершить" : "Продолжить"}</button></div></div></div></section></div>`;
}
export const wizardCount = steps.length;
