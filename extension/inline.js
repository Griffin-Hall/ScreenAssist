"use strict";

// Minimal markdown: **bold**, *italic*, `code`. Builds DOM nodes only —
// model output must never reach innerHTML.
const MD_RE = /\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|`([^`\n]+)`/g;

function renderInline(el, text) {
  let last = 0;
  for (const m of text.matchAll(MD_RE)) {
    if (m.index > last) {
      el.appendChild(document.createTextNode(text.slice(last, m.index)));
    }
    const tag = m[1] !== undefined ? "strong" : m[2] !== undefined ? "em" : "code";
    const child = document.createElement(tag);
    child.textContent = m[1] ?? m[2] ?? m[3];
    el.appendChild(child);
    last = m.index + m[0].length;
  }
  if (last < text.length) {
    el.appendChild(document.createTextNode(text.slice(last)));
  }
}
