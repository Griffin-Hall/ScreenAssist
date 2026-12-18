// What was shared with a question, for vault saves: pick text (screenshot
// crops are named, not embedded) or else the page selection. Capped.
"use strict";

function shareExcerpt(picks, selection) {
  const parts = (picks || []).map((p) =>
    p.screenshot_b64 ? "screenshot crop" : String(p.text || p.label || p.kind || "pick").trim());
  return (parts.length ? parts.join("\n") : String(selection || "").trim()).slice(0, 500);
}
