import {
  state,
  defaults,
  saveSettings,
  applySettings,
  clamp,
} from "./state/store.js";
import { shell } from "./components/layout.js";
import { workPanel } from "./components/work-panel.js";
import { chatPage } from "./pages/chat.js";
import { sectionPage, titleFor } from "./pages/sections.js";
import { wizard, wizardCount } from "./components/wizard.js";
import { demoMessages, demoFiles } from "./services/demo-data.js";
import { closeModal, modal, notice, escapeHtml } from "./components/ui.js";

state.messages = structuredClone(demoMessages);
applySettings();
const app = document.getElementById("app");

function renderShell() {
  app.innerHTML = shell();
  renderContent();
  renderPanel();
  setupResizers();
}
function renderContent() {
  document.getElementById("page-title").textContent = titleFor(state.page);
  document.getElementById("content").innerHTML =
    state.page === "chat" ? chatPage() : sectionPage(state.page);
  app
    .querySelectorAll("[data-page]")
    .forEach((el) =>
      el.classList.toggle(
        "active",
        el.dataset.page === state.page && el.classList.contains("nav-item"),
      ),
    );
}
function renderPanel() {
  document.getElementById("work-panel").innerHTML = workPanel();
}
function navigate(page) {
  state.page = page;
  renderContent();
  document.querySelector(".desktop-shell")?.classList.remove("mobile-open");
}
function togglePanel(name) {
  const key = name === "left" ? "sidebarOpen" : "rightOpen";
  state.settings[key] = !state.settings[key];
  saveSettings();
  document
    .querySelector(".desktop-shell")
    .classList.toggle(
      name === "left" ? "left-collapsed" : "right-collapsed",
      !state.settings[key],
    );
}
function setupResizers() {
  for (const [selector, side, key, min, max] of [
    [".left-resize", "left", "sidebarWidth", 190, 330],
    [".right-resize", "right", "rightWidth", 260, 480],
  ]) {
    const handle = document.querySelector(selector);
    handle.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      const start = event.clientX;
      const width = state.settings[key];
      const move = (e) => {
        state.settings[key] = clamp(
          width + (side === "left" ? e.clientX - start : start - e.clientX),
          min,
          max,
          width,
        );
        applySettings();
      };
      const stop = () => {
        handle.removeEventListener("pointermove", move);
        saveSettings();
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", stop, { once: true });
      handle.addEventListener("pointercancel", stop, { once: true });
    });
    handle.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      const delta = event.key === "ArrowRight" ? 10 : -10;
      state.settings[key] = clamp(
        state.settings[key] + delta * (side === "left" ? 1 : -1),
        min,
        max,
        state.settings[key],
      );
      applySettings();
      saveSettings();
    });
  }
}
function showWizard() {
  document.getElementById("modal-root").innerHTML = wizard();
  document.querySelector('[data-action="close-modal"]')?.focus();
}
function addAttachments(files) {
  for (const file of files)
    state.attachments.push(file.name || "изображение из буфера");
  renderContent();
  notice("Только имена для демонстрации; файлы не загружаются");
}
function addMessage() {
  const field = document.getElementById("prompt");
  const value = field?.value.trim();
  if (!value) return;
  state.messages.push({ role: "user", text: value });
  state.settings.drafts[state.chatId] = "";
  state.attachments = [];
  saveSettings();
  renderContent();
  document.getElementById("message-list")?.scrollTo({ top: 1e9 });
  notice("Добавлено только в демо-чат. Запрос модели не отправлен.");
}
function updateSetting(field) {
  const key = field.dataset.setting;
  if (!(key in defaults)) return;
  state.settings[key] =
    field.type === "checkbox"
      ? field.checked
      : field.type === "range"
        ? Number(field.value)
        : field.value;
  applySettings();
  if (!saveSettings()) notice("Браузер не разрешил сохранить настройки");
  if (key === "mode") renderPanel();
  const output = document.getElementById(`${key}-value`);
  if (output)
    output.textContent = field.value + (key === "scale" ? "%" : " px");
}

document.addEventListener("click", async (event) => {
  const page = event.target.closest("[data-page]");
  if (page) {
    navigate(page.dataset.page);
    return;
  }
  const tab = event.target.closest("[data-tab]");
  if (tab) {
    state.rightTab = tab.dataset.tab;
    renderPanel();
    return;
  }
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const action = button.dataset.action;
  if (action === "toggle-left") togglePanel("left");
  else if (action === "toggle-right") togglePanel("right");
  else if (action === "wizard") {
    state.wizardStep = 0;
    showWizard();
  } else if (action === "close-modal") closeModal();
  else if (action === "wizard-back") {
    state.wizardStep = Math.max(0, state.wizardStep - 1);
    showWizard();
  } else if (action === "wizard-next" || action === "wizard-skip") {
    const field = document.getElementById("wizard-path");
    if (field) state.wizardValues.path = field.value;
    if (state.wizardStep === wizardCount - 1) closeModal();
    else {
      state.wizardStep++;
      showWizard();
    }
  } else if (action === "load-demo") {
    state.messages = structuredClone(demoMessages);
    state.chatId = "demo";
    state.search = "";
    navigate("chat");
  } else if (action === "new-chat") {
    state.chatId = "new-demo";
    state.messages = [];
    state.search = "";
    state.attachments = [];
    navigate("chat");
  } else if (action === "unavailable")
    notice("Функция не подключена на этапе A");
  else if (action === "jump-bottom")
    document.getElementById("message-list")?.scrollTo({
      top: 1e9,
      behavior: state.settings.reducedMotion ? "instant" : "smooth",
    });
  else if (action === "reset-settings") {
    state.settings = { ...defaults, drafts: {} };
    applySettings();
    saveSettings();
    renderShell();
    notice("Настройки макета сброшены");
  } else if (action === "remove-attachment") {
    state.attachments.splice(Number(button.dataset.index), 1);
    renderContent();
  } else if (action === "preview-file") {
    state.previewFile = Number(button.dataset.index);
    state.rightTab = "preview";
    renderPanel();
    const f = demoFiles[state.previewFile];
    document.getElementById("file-preview").innerHTML =
      `<strong>${escapeHtml(f.name)}</strong><pre>${escapeHtml(f.text)}</pre><button class="button-quiet" data-action="copy-file">Копировать</button>`;
  } else if (action === "permission-demo")
    modal({
      title: "Пример подтверждения",
      body: '<p>Агент запрашивает разрешение на демонстрационную операцию. Никакая команда не выполняется.</p><pre class="diff-view">python demo/example.py</pre>',
      actions:
        '<button class="button-secondary" data-action="close-modal">Отклонить</button> <button class="button-primary" data-action="close-modal">Разрешить · демо</button>',
    });
  else if (action === "edit-message") {
    const index = Number(button.dataset.index);
    const message = state.messages[index];
    if (message?.role === "user") {
      modal({
        title: "Изменить сообщение · демо",
        body: `<p>Последующие сообщения в демонстрационном диалоге будут удалены; реальная история не изменяется.</p><textarea id="edit-message-text" class="field edit-field">${escapeHtml(message.text)}</textarea>`,
        actions: `<button class="button-secondary" data-action="close-modal">Отмена</button> <button class="button-primary" data-action="save-edit" data-index="${index}">Сохранить · демо</button>`,
      });
    }
  } else if (action === "save-edit") {
    const index = Number(button.dataset.index);
    const text = document.getElementById("edit-message-text")?.value.trim();
    if (text && state.messages[index]?.role === "user") {
      state.messages[index].text = text;
      state.messages.splice(index + 1);
      closeModal();
      renderContent();
      notice("Изменено только в демо-чате");
    }
  } else if (action === "fullscreen") {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch {
      notice("Полный экран недоступен в этом окружении");
    }
  } else if (["copy-message", "copy-code", "copy-file"].includes(action)) {
    const text =
      action === "copy-message"
        ? state.messages[Number(button.dataset.index)]?.text
        : action === "copy-file"
          ? demoFiles[state.previewFile]?.text
          : button.closest(".code-block")?.querySelector("code")?.textContent;
    try {
      await navigator.clipboard.writeText(text || "");
      notice("Скопировано");
    } catch {
      notice("Буфер обмена недоступен в этом окружении");
    }
  }
});
document.addEventListener("submit", (event) => {
  if (event.target.id === "composer") {
    event.preventDefault();
    addMessage();
  }
});
document.addEventListener("input", (event) => {
  const el = event.target;
  if (el.dataset.setting) updateSetting(el);
  if (el.id === "prompt") {
    state.settings.drafts[state.chatId] = el.value;
    saveSettings();
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 180) + "px";
  }
  if (el.id === "chat-search") {
    state.search = el.value;
    const pos = el.selectionStart;
    renderContent();
    const field = document.getElementById("chat-search");
    field.focus();
    field.setSelectionRange(pos, pos);
  }
  if (el.id === "file-search")
    document
      .querySelectorAll("#demo-files .file-row")
      .forEach(
        (row) =>
          (row.hidden = !row.textContent
            .toLowerCase()
            .includes(el.value.toLowerCase())),
      );
  if (el.id === "model-search" || el.id === "history-search")
    document
      .querySelectorAll("tbody tr")
      .forEach(
        (row) =>
          (row.hidden = !row.textContent
            .toLowerCase()
            .includes(el.value.toLowerCase())),
      );
});
document.addEventListener("change", (event) => {
  if (event.target.dataset.setting) updateSetting(event.target);
  if (event.target.id === "file-input") addAttachments(event.target.files);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeModal();
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "n") {
    event.preventDefault();
    state.messages = [];
    state.chatId = "new-demo";
    navigate("chat");
  }
  if (
    event.target.id === "prompt" &&
    event.key === "Enter" &&
    !event.shiftKey &&
    state.settings.enterSends &&
    !event.isComposing
  ) {
    event.preventDefault();
    addMessage();
  }
});
document.addEventListener("dragover", (event) => {
  if (event.target.closest(".composer-wrap")) event.preventDefault();
});
document.addEventListener("drop", (event) => {
  if (event.target.closest(".composer-wrap")) {
    event.preventDefault();
    addAttachments(event.dataTransfer.files);
  }
});
document.addEventListener("paste", (event) => {
  if (event.target.id === "prompt") {
    const files = [...(event.clipboardData?.files || [])];
    if (files.length) {
      event.preventDefault();
      addAttachments(files);
    }
  }
});
renderShell();
