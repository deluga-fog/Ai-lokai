import { marked } from "marked";
import DOMPurify from "dompurify";
import hljs from "highlight.js/lib/core";
import python from "highlight.js/lib/languages/python";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import bash from "highlight.js/lib/languages/bash";
import xml from "highlight.js/lib/languages/xml";
import css from "highlight.js/lib/languages/css";
import sql from "highlight.js/lib/languages/sql";
for (const [id, language] of Object.entries({
  python,
  javascript,
  json,
  bash,
  xml,
  css,
  sql,
}))
  hljs.registerLanguage(id, language);
const escape = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const renderer = {
  html({ text }) {
    return escape(text);
  },
  image({ text }) {
    return `[Изображение: ${escape(text || "без описания")}]`;
  },
  link({ tokens }) {
    return this.parser.parseInline(tokens);
  },
  code({ text, lang }) {
    const language = (lang || "").trim().split(/\s+/)[0].toLowerCase();
    const highlighted = hljs.getLanguage(language)
      ? hljs.highlight(text, { language, ignoreIllegals: true }).value
      : escape(text);
    return `<div class="code-block"><div class="code-head"><span>${escape(language || "код")}</span><button data-action="copy-code">Копировать</button></div><pre><code class="hljs">${highlighted}</code></pre></div>`;
  },
};
marked.use({ gfm: true, breaks: true, renderer });
export function renderMarkdown(text) {
  return DOMPurify.sanitize(marked.parse(String(text)), {
    ALLOWED_TAGS: [
      "p",
      "br",
      "strong",
      "em",
      "del",
      "blockquote",
      "ul",
      "ol",
      "li",
      "input",
      "h1",
      "h2",
      "h3",
      "h4",
      "h5",
      "h6",
      "hr",
      "table",
      "thead",
      "tbody",
      "tr",
      "th",
      "td",
      "pre",
      "code",
      "span",
      "div",
      "button",
    ],
    ALLOWED_ATTR: ["class", "type", "checked", "disabled", "data-action"],
    ALLOW_DATA_ATTR: false,
  });
}
