import { renderMarkdown } from "../vendor/markdown.js";

export const icon = (name) =>
  `<svg aria-hidden="true"><use href="#i-${name}"></use></svg>`;

export function escapeHtml(value) {
  return String(value ?? "").replace(
    /[&<>"']/g,
    (char) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[char],
  );
}

export function notice(message) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.classList.add("visible");
  clearTimeout(notice.timer);
  notice.timer = setTimeout(() => toast.classList.remove("visible"), 2600);
}

export function modal({ title, body, actions = "" }) {
  const root = document.getElementById("modal-root");
  root.innerHTML = `<div class="modal-backdrop"><section class="dialog" role="dialog" aria-modal="true" aria-labelledby="dialog-title"><div class="dialog-head"><h2 id="dialog-title">${escapeHtml(title)}</h2><button class="icon-button" data-action="close-modal" aria-label="Закрыть">${icon("close")}</button></div><div class="dialog-body">${body}</div><div class="dialog-actions">${actions}</div></section></div>`;
  root.querySelector("button")?.focus();
}

export function closeModal() {
  document.getElementById("modal-root").replaceChildren();
}

export function renderMessageText(text) {
  return renderMarkdown(text);
}

/** A number input is the source of truth. An untouched empty input remains server-controlled. */
export function numberSetting({key, title, min, max, step, value, fallback, help}) {
  const id = `generation-${key}`;
  const numeric = value == null ? '' : String(value);
  return `<div class="control-number" data-number-setting="${escapeHtml(key)}"><div class="control-heading"><label for="${id}">${escapeHtml(title)}</label><span class="control-help" tabindex="0" role="img" aria-label="${escapeHtml(help)}" title="${escapeHtml(help)}">?</span><span class="control-source">${numeric === '' ? 'Значение сервера' : ''}</span></div><div class="control-number-row"><input type="range" data-number-range="${escapeHtml(key)}" aria-label="${escapeHtml(title)}: ползунок" min="${min}" max="${max}" step="${step}" value="${escapeHtml(value == null ? fallback : value)}"><input id="${id}" name="${escapeHtml(key)}" type="number" min="${min}" max="${max}" step="${step}" value="${escapeHtml(numeric)}" placeholder="Сервер"></div></div>`;
}
