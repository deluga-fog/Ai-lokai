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
