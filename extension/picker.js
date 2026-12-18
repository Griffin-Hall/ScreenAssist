// Screen Assist picker: element / box / selection capture into a pick basket.
"use strict";

(function () {
  const MAX_PICKS = 8;
  const PICK_TEXT_CAP = 8000;
  const DRAG_THRESHOLD = 8;

  let picks = [];
  let active = false;
  let onChange = null;
  let screenshotDone = null;
  let pendingCapture = null;

  let host = null;
  let outline = null;
  let band = null;
  let toastLabel = null;
  let dragStart = null;

  function emit() {
    if (onChange) onChange(picks.slice());
  }

  function buildOverlay() {
    host = document.createElement("div");
    host.setAttribute("data-screen-assist", "");
    const shadow = host.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = `
      :host(.sa-region) { position: fixed; inset: 0; z-index: 2147483647;
        cursor: crosshair; user-select: none; }
      :host(.sa-region) .sa-toast { display: none; }
      .sa-outline { position: fixed; z-index: 2147483646; pointer-events: none;
        background: rgba(47,111,235,.18); border: 2px solid #2f6feb; display: none; }
      .sa-band { position: fixed; z-index: 2147483646; pointer-events: none;
        background: rgba(46,204,113,.15); border: 2px dashed #2ecc71; display: none; }
      .sa-toast { position: fixed; top: 12px; left: 50%; transform: translateX(-50%);
        z-index: 2147483647; background: #1e1f24; color: #e8e8ea;
        border: 1px solid #3a3b42; border-radius: 8px; padding: 6px 12px;
        font: 13px system-ui, sans-serif; display: flex; gap: 10px;
        align-items: center; }
      .sa-toast button { background: #2f6feb; color: #fff; border: 0;
        border-radius: 6px; padding: 3px 10px; font: inherit; cursor: pointer; }
    `;
    shadow.appendChild(style);
    outline = document.createElement("div");
    outline.className = "sa-outline";
    band = document.createElement("div");
    band.className = "sa-band";
    const toast = document.createElement("div");
    toast.className = "sa-toast";
    toastLabel = document.createElement("span");
    toastLabel.textContent =
      "\u{1F3AF} Click an element · drag a box · Esc to finish";
    const done = document.createElement("button");
    done.textContent = "Done";
    done.addEventListener("click", () => stop());
    toast.append(toastLabel, done);
    shadow.append(outline, band, toast);
    document.documentElement.appendChild(host);
  }

  let sayTimer = null;
  function say(text) {
    if (!toastLabel) return;
    const original =
      "\u{1F3AF} Click an element · drag a box · Esc to finish";
    toastLabel.textContent = text;
    clearTimeout(sayTimer);
    sayTimer = setTimeout(() => { toastLabel.textContent = original; }, 2500);
  }

  function isOurs(el) {
    return el && el.nodeType === 1 &&
      (el === host || el.hasAttribute("data-screen-assist"));
  }

  function elementAt(x, y) {
    const el = document.elementFromPoint(x, y);
    if (!el || isOurs(el)) return null;
    return el;
  }

  function normRect(a, b) {
    const x = Math.min(a.x, b.clientX ?? b.x);
    const y = Math.min(a.y, b.clientY ?? b.y);
    const w = Math.abs((b.clientX ?? b.x) - a.x);
    const h = Math.abs((b.clientY ?? b.y) - a.y);
    return { x, y, w, h };
  }

  function elementLabel(el) {
    let label = el.tagName.toLowerCase();
    if (typeof el.className === "string" && el.className.trim()) {
      label += "." + el.className.trim().split(/\s+/).slice(0, 2).join(".");
    }
    return label.slice(0, 60);
  }

  function textInRect(rect) {
    const walker = document.createTreeWalker(document.body,
      NodeFilter.SHOW_TEXT);
    const parts = [];
    let node;
    while ((node = walker.nextNode())) {
      const t = node.textContent.trim();
      if (!t) continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      const r = range.getBoundingClientRect();
      if (r.width && r.height &&
          r.left < rect.x + rect.w && r.right > rect.x &&
          r.top < rect.y + rect.h && r.bottom > rect.y) {
        parts.push(t);
      }
    }
    return parts.join("\n");
  }

  function addPick(pick) {
    if (picks.length >= MAX_PICKS) {
      say("⚠ max " + MAX_PICKS + " picks — remove one first");
      return false;
    }
    // The bridge sends the first crop, so prioritize the new screenshot.
    if (screenshotDone) picks.unshift(pick);
    else picks.push(pick);
    emit();
    if (!screenshotDone) say("✓ added " + pick.label + " (" + picks.length + ")");
    return true;
  }

  function addElementPick(e) {
    const el = elementAt(e.clientX, e.clientY);
    if (!el) return;
    const text = (el.innerText || "").slice(0, PICK_TEXT_CAP);
    const html = sanitizeSnippet(el).slice(0, 2000);
    if (!text && !html) { say("⚠ nothing to capture there"); return; }
    addPick({ kind: "element", label: elementLabel(el), text, html });
  }

  async function addBoxPick(rect) {
    if (rect.w < 4 || rect.h < 4) return;
    const token = {};
    pendingCapture = token;
    const text = textInRect(rect).slice(0, PICK_TEXT_CAP);
    let screenshot = null;
    let error = "Screenshot failed";
    if (!screenshotDone) host.style.display = "none";
    // Paint the page without the selection border before capturing.
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    if (pendingCapture !== token) return;
    try {
      const resp = await browser.runtime.sendMessage({
        kind: "capture_region", rect, dpr: window.devicePixelRatio || 1,
      });
      if (resp && resp.b64) screenshot = resp.b64;
      if (resp && resp.error) error = resp.error;
    } catch (e) { error = e.message || error; }
    if (pendingCapture !== token) return;
    pendingCapture = null;
    host.style.display = "";
    if (screenshotDone && !screenshot) return stop(error);
    if (!text && !screenshot) { say("⚠ empty box — not added"); return; }
    if (!screenshot) say("⚠ screenshot failed, text captured");
    const pick = { kind: "box",
      label: "box " + Math.round(rect.w) + "×" + Math.round(rect.h),
      text };
    if (screenshot) pick.screenshot_b64 = screenshot;
    addPick(pick);
    if (screenshotDone) stop();
  }

  // --- pick-mode event handlers (capture phase; page must not see clicks) ---
  function onMove(e) {
    if (dragStart) {
      const r = normRect(dragStart, e);
      Object.assign(band.style, { display: "block", left: r.x + "px",
        top: r.y + "px", width: r.w + "px", height: r.h + "px" });
      outline.style.display = "none";
      return;
    }
    if (screenshotDone) return;
    const el = elementAt(e.clientX, e.clientY);
    if (!el) { outline.style.display = "none"; return; }
    const r = el.getBoundingClientRect();
    Object.assign(outline.style, { display: "block", left: r.left + "px",
      top: r.top + "px", width: r.width + "px", height: r.height + "px" });
  }

  function onDown(e) {
    if (pendingCapture || e.button !== 0) return;
    if (!screenshotDone && isOurs(e.target)) return; // let Done button etc. work
    dragStart = { x: e.clientX, y: e.clientY };
    e.preventDefault();
    e.stopPropagation();
  }

  function onUp(e) {
    if (!dragStart) return;
    const start = dragStart;
    dragStart = null;
    band.style.display = "none";
    e.preventDefault();
    e.stopPropagation();
    const dx = Math.abs(e.clientX - start.x);
    const dy = Math.abs(e.clientY - start.y);
    if (!screenshotDone && dx < DRAG_THRESHOLD && dy < DRAG_THRESHOLD) {
      addElementPick(e);
    } else {
      addBoxPick(normRect(start, e));
    }
  }

  function onClick(e) {
    if (!screenshotDone && isOurs(e.target)) return;
    e.preventDefault();
    e.stopPropagation();
  }

  function onKey(e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); stop(); }
  }

  const LISTENERS = [
    ["mousemove", onMove], ["mousedown", onDown], ["mouseup", onUp],
    ["click", onClick], ["keydown", onKey],
  ];

  function start(cb, onScreenshotDone = null) {
    if (cb) onChange = cb;
    if (active) return;
    if (onScreenshotDone && picks.length >= MAX_PICKS) {
      onScreenshotDone("Remove a pick before taking another screenshot");
      return;
    }
    screenshotDone = onScreenshotDone;
    active = true;
    if (!host) buildOverlay();
    host.classList.toggle("sa-region", !!screenshotDone);
    host.style.display = "";
    document.documentElement.style.cursor = "crosshair";
    for (const [ev, fn] of LISTENERS) {
      window.addEventListener(ev, fn, true);
    }
  }

  function stop(error = null) {
    if (!active) return;
    active = false;
    pendingCapture = null;
    const done = screenshotDone;
    screenshotDone = null;
    dragStart = null;
    for (const [ev, fn] of LISTENERS) {
      window.removeEventListener(ev, fn, true);
    }
    document.documentElement.style.cursor = "";
    if (host) host.style.display = "none";
    outline.style.display = "none";
    band.style.display = "none";
    emit(); // panel refreshes chips / exits pick styling
    if (done) done(error);
  }

  window.__saPicker = {
    start,
    stop,
    list() { return picks.slice(); },
    remove(i) { picks.splice(i, 1); emit(); },
    clear() { picks = []; emit(); },
    addSelection() {
      const sel = String(window.getSelection() || "").trim();
      if (!sel) return false;
      return addPick({ kind: "selection",
        label: "selection (" + sel.length + " chars)",
        text: sel.slice(0, PICK_TEXT_CAP) });
    },
    active() { return active; },
  };
})();
