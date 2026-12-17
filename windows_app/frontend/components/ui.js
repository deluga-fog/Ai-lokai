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

function inlineMarkup(text) {
  return escapeHtml(text)
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
}

function renderTextSection(text) {
  const lines = text.split("\n");
  const output = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) continue;
    if (/^\s*[-*]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(
          "<li>" + inlineMarkup(lines[i].replace(/^\s*[-*]\s+/, "")) + "</li>",
        );
        i++;
      }
      i--;
      output.push("<ul>" + items.join("") + "</ul>");
    } else if (
      line.includes("|") &&
      i + 1 < lines.length &&
      /^\s*\|?[\s:|\-]+\|\s*$/.test(lines[i + 1])
    ) {
      const cells = (row) =>
        row
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((cell) => inlineMarkup(cell.trim()));
      const heads = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(
          "<tr>" +
            cells(lines[i])
              .map((cell) => "<td>" + cell + "</td>")
              .join("") +
            "</tr>",
        );
        i++;
      }
      i--;
      output.push(
        '<div class="table-wrap"><table><thead><tr>' +
          heads.map((cell) => "<th>" + cell + "</th>").join("") +
          "</tr></thead><tbody>" +
          rows.join("") +
          "</tbody></table></div>",
      );
    } else {
      output.push("<p>" + inlineMarkup(line) + "</p>");
    }
  }
  return output.join("");
}

export function renderMessageText(text) {
  // Escape all content before markup: no raw HTML or remote scripts.
  const blocks = String(text).split(/```([^\n]*)\n([\s\S]*?)```/g);
  return blocks
    .map((part, index) => {
      if (index % 3 === 1) return "";
      if (index % 3 === 2) {
        const language = escapeHtml(blocks[index - 1].slice(0, 30));
        return `<div class="code-block"><div class="code-head"><span>${language || "код"}</span><button data-action="copy-code">Копировать</button></div><pre><code>${escapeHtml(part)}</code></pre></div>`;
      }
      return renderTextSection(part);
    })
    .join("");
}
