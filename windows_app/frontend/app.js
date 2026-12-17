import { desktopLive, liveChatPage, mountLiveChat, newLiveChat, liveTelemetry, setGenerationLimit } from "./services/desktop-live.js";
import {
  state,
  defaults,
  saveSettings,
  applySettings,
  clamp,
  saveDemoModules,
  loadDemoModules,
  resetDemoModules,
} from "./state/store.js";
import { shell } from "./components/layout.js";
import { workPanel } from "./components/work-panel.js";
import { chatPage } from "./pages/chat.js";
import { sectionPage, titleFor } from "./pages/sections.js";
import { wizard, wizardCount } from "./components/wizard.js";
import {
  profiles,
  modules,
  moduleStates,
  demoProjects,
} from "./services/modules-demo.js";
import { demoMessages, demoFiles } from "./services/demo-data.js";
import {
  closeModal,
  modal,
  notice,
  escapeHtml,
  renderMessageText,
} from "./components/ui.js";

loadDemoModules();
state.messages = structuredClone(demoMessages);
applySettings();
const app = document.getElementById("app");

function renderShell() {
  app.innerHTML = shell();
  if (desktopLive) {
    app.querySelector('.desktop-shell').classList.add('is-live');
    app.querySelector('.brand-version').textContent = 'B1 · локально';
    app.querySelector('.preview-badge').textContent = 'B1 · ЛОКАЛЬНЫЙ ЧАТ';
    app.querySelector('.side-status strong').textContent = 'Локальное ядро';
    app.querySelector('.side-status small').textContent = 'Другие разделы — демо';
    app.querySelector('.footer-right').textContent = 'Чат подключён · остальные разделы — демо';
    app.querySelector('.footer > span').textContent = 'Состояние модели проверяется при отправке';
  }
  renderContent();
  renderPanel();
  setupResizers();
}
function renderContent() {
  document.getElementById("page-title").textContent = titleFor(state.page);
  document.getElementById("content").innerHTML =
    state.page === "chat" ? (desktopLive ? liveChatPage() : chatPage()) :
      (desktopLive ? '<section class="section-screen"><h1>Недоступно</h1><p>Этот раздел пока не подключён к реальным данным.</p></section>' : sectionPage(state.page));
  if (desktopLive && state.page === "chat") mountLiveChat();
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
window.addEventListener('b2-telemetry', () => {
  if (!desktopLive) return;
  const {provider, resources} = liveTelemetry();
  const last = resources?.samples?.at(-1) || {};
  const pct = x => typeof x === 'number' ? `${x.toFixed(0)}%` : '—';
  const mem = (a,b) => typeof a === 'number' && typeof b === 'number' ? `${(a/1073741824).toFixed(1)}/${(b/1073741824).toFixed(1)} ГБ` : '—';
  const footer = app.querySelector('.footer');
  if (footer) {
    footer.children[0].textContent = provider?.ready ? (provider.model_id || 'Модель подключена') : 'Модель недоступна';
    footer.children[1].textContent = `CPU ${pct(last.cpu_percent)} | RAM ${mem(last.ram_used,last.ram_total)} | GPU ${pct(last.gpu_percent)} | VRAM ${mem(last.vram_used,last.vram_total)} | Shared ${typeof last.shared_gpu_bytes === 'number' ? (last.shared_gpu_bytes/1073741824).toFixed(1)+' ГБ' : '—'} | ${pct(last.gpu_temp_c).replace('%','°C')}`;
    footer.children[1].setAttribute('role','button'); footer.children[1].setAttribute('tabindex','0');
    footer.children[1].setAttribute('aria-label','Открыть ресурсы');
  }
  if (document.getElementById('work-panel') && !document.activeElement?.closest('#b2-limit')) renderPanel();
});
function navigate(page) {
  if (desktopLive && page === "history") page = "chat";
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
// Timers simulate UI states only; no model, tools, or operating-system process is invoked.
let streamTimer = null;
let taskTimer = null;
let activeStream = null;
const streamSample =
  'Это **демонстрационный поток**, а не ответ модели.\n\n- Данные вымышлены\n- Никакие команды не выполнялись\n\n```python\ndef example():\n    return "Демонстрация"\n```\n\nПотоковый пример завершён.';
function finishStream(status) {
  if (!state.demoStreamRunning) return;
  clearInterval(streamTimer);
  streamTimer = null;
  state.demoStreamRunning = false;
  if (activeStream) activeStream.status = status;
  activeStream = null;
  if (state.page === "chat") renderContent();
}
function startStream() {
  if (state.demoStreamRunning)
    finishStream("Остановлено перед новой попыткой · демо");
  state.search = "";
  state.demoAttempt++;
  const item = {
    role: "assistant",
    text: "",
    thinking: "Вымышленный пример размышления. Никакая модель не запускалась.",
    activity: [
      {
        title: "Пример вызова инструмента",
        time: "демо",
        items: [
          "Прочитать demo/example.py · не выполнялось",
          "Подтверждение · пример",
        ],
      },
    ],
    status: "Генерация · демо",
    attempt: state.demoAttempt,
  };
  state.messages.push(item);
  activeStream = item;
  state.demoStreamRunning = true;
  navigate("chat");
  document.getElementById("message-list")?.scrollTo({ top: 1e9 });
  let position = 0;
  streamTimer = setInterval(() => {
    position = Math.min(position + 5, streamSample.length);
    item.text = streamSample.slice(0, position);
    const index = state.messages.indexOf(item);
    if (index < 0) {
      finishStream("Остановлено · демо");
      return;
    }
    const target = document.querySelector(
      `[data-message="${index}"] .message-text`,
    );
    if (target) target.innerHTML = renderMessageText(item.text);
    if (position >= streamSample.length) finishStream("Завершено · демо");
  }, 70);
}
function startTask() {
  clearInterval(taskTimer);
  state.demoTask = { status: "Выполняется · демо", progress: 0 };
  if (state.page === "tasks") renderContent();
  taskTimer = setInterval(() => {
    state.demoTask.progress = Math.min(100, state.demoTask.progress + 2);
    if (state.demoTask.progress === 100) {
      clearInterval(taskTimer);
      taskTimer = null;
      state.demoTask.status = "Завершена · демо";
    }
    if (state.page === "tasks") {
      const progress = document.querySelector("#content progress");
      const status = document.querySelector('#content [role="status"]');
      if (progress) progress.value = state.demoTask.progress;
      if (status)
        status.textContent = `${state.demoTask.status} · ${state.demoTask.progress}%`;
    }
  }, 500);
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
  if (desktopLive && event.target.closest('.footer > span:nth-child(2)')) {
    state.rightTab = 'resources';
    if (!state.settings.rightOpen) togglePanel('right');
    renderPanel();
    return;
  }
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
  if (action === "start-demo-stream" || action === "retry-demo") startStream();
  else if (action === "stop-demo-stream")
    finishStream("Остановлено пользователем · демо");
  else if (action === "break-demo-stream")
    finishStream("Соединение оборвано · демо, повтор только вручную");
  else if (action === "start-demo-task") startTask();
  else if (action === "stop-demo-task") {
    if (taskTimer) {
      clearInterval(taskTimer);
      taskTimer = null;
      state.demoTask.status = "Остановлена · демо";
      renderContent();
    }
  } else if (action === "preview-modules") {
    state.demoModuleStates = Object.fromEntries(
      modules.map((m) => [
        m.id,
        state.demoModules.includes(m.id) ? "active" : "absent",
      ]),
    );
    state.modulePreview = true;
    if (!saveDemoModules())
      notice("Браузер не разрешил сохранить состояние модулей");
    renderShell();
    notice("Предпросмотр меню: установка модулей не выполнялась");
  } else if (action === "reset-module-preview") {
    state.modulePreview = false;
    saveDemoModules();
    renderShell();
  } else if (action === "toggle-left") togglePanel("left");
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
    finishStream("Остановлено · демо");
    state.messages = structuredClone(demoMessages);
    state.chatId = "demo";
    state.search = "";
    navigate("chat");
  } else if (action === "new-chat" && desktopLive) {
    navigate("chat");
    await newLiveChat();
  } else if (action === "new-chat") {
    finishStream("Остановлено · демо");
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
    resetDemoModules();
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
  if (event.target.id === "module-project") {
    if (demoProjects.some((project) => project.id === event.target.value))
      state.demoProject = event.target.value;
    saveDemoModules();
    renderShell();
    return;
  }
  if (event.target.dataset.moduleStatus) {
    const id = event.target.dataset.moduleStatus;
    if (
      modules.some((m) => m.id === id) &&
      moduleStates.includes(event.target.value)
    )
      state.demoModuleStates[id] = event.target.value;
    saveDemoModules();
    renderShell();
    return;
  }
  if (event.target.dataset.projectModule) {
    const id = event.target.dataset.projectModule;
    if (state.demoModuleStates[id] === "active")
      state.demoProjects[state.demoProject][id] = event.target.checked;
    saveDemoModules();
    renderShell();
    return;
  }
  if (event.target.dataset.modulePermission) {
    const id = event.target.dataset.modulePermission;
    if (
      modules.some((m) => m.id === id) &&
      ["ask", "allow", "deny"].includes(event.target.value)
    )
      state.demoPermissions[id] = event.target.value;
    saveDemoModules();
    renderContent();
    return;
  }
  if (event.target.id === "module-profile") {
    const profile = profiles[event.target.value];
    state.demoProfile = event.target.value;
    if (profile?.ids) state.demoModules = [...profile.ids];
    saveDemoModules();
    if (state.page === "modules") renderContent();
    if (document.getElementById("wizard-title")) showWizard();
    return;
  }
  if (event.target.dataset.demoModule) {
    state.demoProfile = "custom";
    const profileSelect = document.getElementById("module-profile");
    if (profileSelect) profileSelect.value = "custom";
    const id = event.target.dataset.demoModule;
    if (!modules.some((m) => m.id === id)) return;
    state.demoModules = state.demoModules.filter((value) => value !== id);
    if (event.target.checked) state.demoModules.push(id);
    saveDemoModules();
    return;
  }
  if (event.target.dataset.setting) updateSetting(event.target);
  if (event.target.id === "file-input") addAttachments(event.target.files);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeModal();
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "n") {
    event.preventDefault();
    finishStream("Остановлено · демо");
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

document.addEventListener('submit', async event => {
  if (!desktopLive || event.target.id !== 'b2-limit') return;
  event.preventDefault();
  const text = document.getElementById('b2-limit-value').value.trim();
  const value = text === '' ? null : Number(text);
  if (value !== null && (!Number.isInteger(value) || value < 1 || value > 131072)) { notice('Введите число от 1 до 131072.'); return; }
  try { await setGenerationLimit(value); notice('Лимит сохранён для следующих запросов.'); }
  catch (_) { notice('Не удалось сохранить лимит. Дождитесь завершения генерации.'); }
});

document.addEventListener('keydown', event => {
  if (desktopLive && event.target.matches('.footer > span:nth-child(2)') && ['Enter',' '].includes(event.key)) {
    event.preventDefault(); event.target.click();
  }
});
