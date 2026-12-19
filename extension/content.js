// Screen Assist content script: page capture + floating panel (shadow DOM).
"use strict";

// ---------- capture ----------

function sanitizeSnippet(node) {
  if (node.matches && node.matches('input[type="password"], input[type="hidden"]')) {
    return "";
  }
  const clone = node.cloneNode(true);
  for (const el of clone.querySelectorAll('input[type="password"], input[type="hidden"]')) {
    el.remove();
  }
  for (const el of clone.querySelectorAll("input, textarea, option")) {
    el.removeAttribute("value");
  }
  for (const el of clone.querySelectorAll("option[selected]")) {
    el.removeAttribute("selected");
  }
  return clone.outerHTML || "";
}

function extractMainContent() {
  try {
    if (typeof Readability !== "function") return null;
    const article = new Readability(document.cloneNode(true)).parse();
    if (!article || !article.textContent) return null;
    const text = article.textContent.replace(/\n{3,}/g, "\n\n").trim();
    if (text.length < 250) return null;
    const title = (article.title || "").trim();
    return (title ? title + "\n\n" : "") + text;
  } catch (_) {
    return null; // Readability failure is never fatal
  }
}

function collectPage() {
  const selection = String(window.getSelection() || "");
  let domSnippet = "";
  const sel = window.getSelection();
  if (sel && sel.rangeCount > 0 && !sel.isCollapsed) {
    let node = sel.getRangeAt(0).commonAncestorContainer;
    if (node.nodeType !== Node.ELEMENT_NODE) node = node.parentElement;
    if (node) domSnippet = sanitizeSnippet(node);
  }
  // innerText of body approximates "visible text" (respects CSS visibility).
  // dom_snippet is sanitized before serialization: password/hidden <input>
  // elements are removed entirely, and any leftover value attribute on
  // input/textarea/option elements is stripped, so CSRF/session tokens and
  // server-redisplayed password values never leave the page via outerHTML.
  const main = extractMainContent();
  const visible = main !== null ? main
    : (document.body ? document.body.innerText : "");
  return {
    selected_text: selection,
    visible_text: visible,
    dom_snippet: domSnippet,
    extraction: main !== null ? "readability" : "innertext",
    picks: (window.__saPicker ? window.__saPicker.list() : []),
  };
}

// ---------- floating panel ----------

const PANEL_CSS = `
:host { all: initial; }
.sa-panel {
  position: fixed; right: 16px; bottom: 16px; z-index: 2147483647;
  width: 360px; max-height: 70vh; display: flex; flex-direction: column;
  background: #1e1f24; color: #e8e8ea; border: 1px solid #3a3b42;
  border-radius: 10px; box-shadow: 0 6px 24px rgba(0,0,0,.45);
  font: 13px/1.45 system-ui, sans-serif;
}
.sa-header {
  display: flex; align-items: center; gap: 8px; padding: 8px 10px;
  cursor: grab; border-bottom: 1px solid #3a3b42; user-select: none;
}
.sa-badge { color: #2ecc71; font-weight: 600; }
.sa-title { flex: 1; font-weight: 600; }
.sa-gear, .sa-min { cursor: pointer; background: none; border: 0;
  color: #aaa; font-size: 14px; }
.sa-main { display: flex; flex-direction: column; flex: 1; min-height: 0; }
.sa-foot { display: flex; }
.sa-row { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px 10px; }
.sa-row select, .sa-panel input, .sa-panel textarea {
  background: #2a2b31; color: #e8e8ea; border: 1px solid #3a3b42;
  border-radius: 6px; padding: 4px 6px; font: inherit; box-sizing: border-box;
}
.sa-row button, .sa-editor button {
  background: #2f6feb; color: #fff; border: 0; border-radius: 6px;
  padding: 5px 9px; font: inherit; cursor: pointer;
}
.sa-row button:disabled { opacity: .5; cursor: default; }
.sa-pickbtn.sa-on { background: #1f9d55 !important; }
.sa-out {
  overflow-y: auto; white-space: pre-wrap; padding: 8px 10px;
  border-top: 1px solid #3a3b42; min-height: 40px; flex: 1;
}
.sa-out:empty { display: none; }
.sa-copy { align-self: flex-end; margin: 4px 10px 8px; background: #2a2b31;
  color: #ccc; border: 1px solid #3a3b42; border-radius: 6px; padding: 3px 8px;
  font: inherit; cursor: pointer; }
.sa-save { align-self: flex-end; margin: 4px 4px 8px; background: #2a2b31;
  color: #ccc; border: 1px solid #3a3b42; border-radius: 6px; padding: 3px 8px;
  font: inherit; cursor: pointer; }
.sa-chat-row .sa-chat-save { background: #2a2b31; color: #ccc;
  border: 1px solid #3a3b42; border-radius: 6px; cursor: pointer; }
.sa-editor { display: none; flex-direction: column; gap: 8px; padding: 10px;
  overflow-y: auto; }
.sa-editor label { font-weight: 600; font-size: 12px; color: #aaa; }
.sa-editor input[type=text] { width: 100%; }
.sa-editor textarea { width: 100%; min-height: 44px; resize: vertical; }
.sa-action-row { border: 1px solid #3a3b42; border-radius: 8px; padding: 8px;
  display: flex; flex-direction: column; gap: 4px; }
.sa-inline { display: flex; gap: 6px; align-items: center; }
.sa-danger { background: #a33 !important; }
.sa-muted { background: #2a2b31 !important; color: #ccc !important;
  border: 1px solid #3a3b42 !important; }
.sa-err { color: #ff7b72; min-height: 1em; }
.sa-ctx-item { display: flex; gap: 6px; align-items: center; }
@media (prefers-color-scheme: light) {
  .sa-panel { background: #fff; color: #1a1a1e; border-color: #d8d8dc; }
  .sa-header, .sa-out { border-color: #e5e5ea; }
  .sa-row select, .sa-copy, .sa-panel input, .sa-panel textarea,
  .sa-muted { background: #f4f4f6 !important; color: #333 !important;
    border-color: #d8d8dc !important; }
  .sa-action-row { border-color: #e5e5ea; }
  .sa-editor label { color: #666; }
}
.sa-chips { gap: 4px; }
.sa-chip { display: inline-flex; align-items: center; gap: 4px;
  background: #2a2b31; border: 1px solid #3a3b42; border-radius: 12px;
  padding: 2px 8px; font-size: 12px; }
.sa-chip button { background: none; border: 0; color: #ff7b72;
  cursor: pointer; font: inherit; padding: 0; }
.sa-using { color: #2ecc71; font-size: 12px; align-self: center; }
.sa-chat { display: none; flex-direction: column; gap: 6px; padding: 8px 10px;
  flex: 1; min-height: 120px; }
.sa-chat-log { overflow-y: auto; flex: 1; display: flex;
  flex-direction: column; gap: 6px; max-height: 260px; }
.sa-msg { border-radius: 8px; padding: 6px 8px; white-space: pre-wrap;
  font-size: 12px; position: relative; }
.sa-msg-user { background: #2f6feb33; align-self: flex-end; max-width: 85%; }
.sa-msg-ai { background: #2a2b31; align-self: flex-start; max-width: 95%; }
.sa-msg-tools { position: absolute; top: 2px; right: 4px; display: none;
  gap: 4px; }
.sa-msg:hover .sa-msg-tools { display: flex; }
.sa-msg-tools button { background: #1a1b20; color: #ccc; border: 1px solid
  #3a3b42; border-radius: 4px; font-size: 11px; padding: 0 4px;
  cursor: pointer; }
.sa-msg code, .sa-out code { background: #1a1b20; border-radius: 4px;
  padding: 0 3px; font-size: 11px; }
.sa-chat-row { display: flex; gap: 6px; }
.sa-chat-row textarea { flex: 1; min-height: 34px; max-height: 90px;
  resize: vertical; }
.sa-h2 { font-weight: 700; font-size: 13px; margin: 6px 0 2px; }
.sa-h3 { font-weight: 600; font-size: 12px; margin: 4px 0 2px; }
.sa-msg ul, .sa-msg ol, .sa-out ul, .sa-out ol {
  margin: 2px 0; padding-left: 18px; }
.sa-msg li, .sa-out li { margin: 1px 0; }
`;

let host = null;
let out = null;
let buttons = [];
let currentReqId = null;
let presetsData = null;   // {active, presets:[...]}
let els = {};             // named elements
let editingId = null;     // id of preset currently open in the editor (null = "new preset")
let agentModels = null;      // {claude: {models: [...]}, ...}
let chatThread = [];         // [{role, text}] — dies with the page
let chatActive = false;      // routes assist frames to chat vs out
let chatBubble = null;       // streaming assistant element
let pendingSaveId = null;
let presetSource = null;
let presetLabel = null; // label of the last preset action, saved as the question
let presetExcerpt = "";  // what was shared when that action ran
let chatSource = null;
let saveBtnEl = null;   // which button to flash on completion
let lastOutText = null; // raw pre-format text of `out`, for copy/save/seed

// Read when the question is asked, so later selections don't leak into saves.
function contextExcerpt() {
  return shareExcerpt(window.__saPicker ? window.__saPicker.list() : [], window.getSelection());
}

function qaEntry(question, answer, source, excerpt) {
  return { question, answer, excerpt: excerpt || "", ...(source || selectedSource()) };
}

// One entry per user→assistant pair in the chat thread.
function threadEntries() {
  const out = [];
  chatThread.forEach((m, i) => {
    if (m.role !== "user" && i >= 1 && chatThread[i - 1].role === "user") {
      out.push(qaEntry(chatThread[i - 1].text, m.text, m.source, chatThread[i - 1].excerpt));
    }
  });
  return out;
}

function selectedSource() {
  return { agent: els.agent.value, model: els.model.value };
}

async function saveToVault(entries, btn) {
  entries = entries.filter((e) => e.answer && e.answer.trim());
  if (!entries.length || pendingSaveId) return;
  pendingSaveId = "save-" + Date.now() + "-" + Math.random().toString(36).slice(2);
  saveBtnEl = btn;
  btn.textContent = "⏳";
  let resp = null;
  try {
    resp = await browser.runtime.sendMessage({
      kind: "save_request", id: pendingSaveId,
      title: document.title, url: location.href, entries,
    });
  } catch (e) {
    resp = { error: e.message || "extension messaging failed" };
  }
  if (resp && resp.error) finishSave(false, resp.error);
}

function finishSave(ok, error) {
  if (saveBtnEl) {
    saveBtnEl.textContent = ok ? "✓" : "⚠";
    saveBtnEl.title = ok ? "Saved to Obsidian" : "⚠ " + (error || "save failed");
    const btn = saveBtnEl;
    setTimeout(() => { btn.textContent = "💾"; }, 2500);
  }
  pendingSaveId = null;
  saveBtnEl = null;
}

function sendPresetCmd(msg) {
  return browser.runtime.sendMessage({ kind: "preset_cmd", msg });
}

function activePreset() {
  if (!presetsData) return null;
  return presetsData.presets.find((p) => p.id === presetsData.active) ||
         presetsData.presets[0] || null;
}

function renderModelOptions() {
  if (!els.model) return;
  const prev = els.model.value;
  const list = (agentModels && agentModels[els.agent.value] &&
                agentModels[els.agent.value].models) || [];
  els.model.innerHTML = "";
  for (const m of ["default", ...list]) {
    const o = document.createElement("option");
    o.value = m;
    o.textContent = m;
    els.model.appendChild(o);
  }
  els.model.value = list.includes(prev) ? prev : "default";
}

function buildPanel() {
  host = document.createElement("div");
  host.setAttribute("data-screen-assist", "");
  const shadow = host.attachShadow({ mode: "closed" });
  // A closed shadow root retargets key events to this plain <div>, so sites
  // with keyboard shortcuts (Gmail: e = archive, # = delete) treat typing in
  // our inputs as shortcuts and swallow the keys. Keep them inside the panel.
  for (const type of ["keydown", "keypress", "keyup"]) {
    host.addEventListener(type, (e) => e.stopPropagation());
  }
  const style = document.createElement("style");
  style.textContent = PANEL_CSS;
  shadow.appendChild(style);

  const panel = document.createElement("div");
  panel.className = "sa-panel";
  panel.innerHTML = `
    <div class="sa-header">
      <span class="sa-badge">● Sharing</span>
      <span class="sa-title">Screen Assist</span>
      <button class="sa-gear" title="Edit presets">⚙</button>
      <button class="sa-min" title="Minimize">–</button>
    </div>
    <div class="sa-main">
      <div class="sa-row">
        <select class="sa-agent">
          <option value="claude">Claude</option>
          <option value="codex">Codex</option>
        </select>
        <select class="sa-model"><option value="default">default</option></select>
        <select class="sa-preset"></select>
        <button class="sa-screenshot" title="Drag a rectangle to capture it. Esc cancels.">📷 Screenshot</button>
        <button class="sa-pickbtn" title="Pick elements from the page">🎯 Pick</button>
        <button class="sa-chatbtn" title="Chat about this page">💬 Chat</button>
      </div>
      <div class="sa-row sa-actions"></div>
      <div class="sa-row sa-chips"></div>
      <div class="sa-out"></div>
      <div class="sa-chat">
        <div class="sa-chat-log"></div>
        <div class="sa-chat-row">
          <button class="sa-chat-back" title="Back to presets">←</button>
          <textarea class="sa-chat-input" placeholder="Ask about this page…"></textarea>
          <button class="sa-chat-save" title="Save thread to Obsidian">💾</button>
          <button class="sa-chat-send">Send</button>
        </div>
      </div>
      <div class="sa-foot">
        <button class="sa-copy">Copy</button>
        <button class="sa-save" title="Save to Obsidian">💾</button>
      </div>
    </div>
    <div class="sa-editor"></div>
  `;
  shadow.appendChild(panel);

  els = {
    panel,
    main: panel.querySelector(".sa-main"),
    editor: panel.querySelector(".sa-editor"),
    agent: panel.querySelector(".sa-agent"),
    model: panel.querySelector(".sa-model"),
    preset: panel.querySelector(".sa-preset"),
    actions: panel.querySelector(".sa-actions"),
    gear: panel.querySelector(".sa-gear"),
    chips: panel.querySelector(".sa-chips"),
    pickBtn: panel.querySelector(".sa-pickbtn"),
    chatBtn: panel.querySelector(".sa-chatbtn"),
    chat: panel.querySelector(".sa-chat"),
    chatLog: panel.querySelector(".sa-chat-log"),
    chatInput: panel.querySelector(".sa-chat-input"),
    chatSend: panel.querySelector(".sa-chat-send"),
    chatBack: panel.querySelector(".sa-chat-back"),
    save: panel.querySelector(".sa-save"),
    chatSave: panel.querySelector(".sa-chat-save"),
  };
  out = panel.querySelector(".sa-out");
  renderModelOptions();
  els.agent.addEventListener("change", renderModelOptions);

  panel.querySelector(".sa-screenshot").addEventListener("click", () => {
    const picker = window.__saPicker;
    if (!picker) return;
    picker.stop();
    panel.style.display = "none";
    picker.start(renderChips, (error) => {
      panel.style.display = "";
      if (error) els.chips.prepend("⚠ " + error);
    });
  });
  els.pickBtn.addEventListener("click", () => {
    const picker = window.__saPicker;
    if (!picker) return;
    if (picker.active()) picker.stop();
    else picker.start(renderChips);
    syncPickBtn();
  });
  document.addEventListener("selectionchange", () => {
    clearTimeout(els._selTimer);
    els._selTimer = setTimeout(renderChips, 300);
  });

  els.preset.addEventListener("change", () => {
    sendPresetCmd({ type: "set_active_preset", id: els.preset.value });
  });

  els.gear.addEventListener("click", () => {
    const editing = els.editor.style.display === "flex";
    els.editor.style.display = editing ? "none" : "flex";
    els.main.style.display = editing ? "" : "none";
    if (!editing) renderEditor(activePreset());
  });

  panel.querySelector(".sa-copy").addEventListener("click", () => {
    navigator.clipboard.writeText(lastOutText ?? out.textContent).catch(() => {});
  });

  els.save.addEventListener("click", () =>
    saveToVault([qaEntry(presetLabel || "Preset action",
      (lastOutText ?? out.textContent).trim(), presetSource, presetExcerpt)], els.save));
  els.chatSave.addEventListener("click", () =>
    saveToVault(threadEntries(), els.chatSave));

  const body = [els.main, els.editor];
  panel.querySelector(".sa-min").addEventListener("click", () => {
    const hidden = els.main.style.visibility === "hidden";
    for (const el of body) el.style.visibility = hidden ? "" : "hidden";
    for (const el of body) el.style.height = hidden ? "" : "0";
    for (const el of body) el.style.overflow = hidden ? "" : "hidden";
  });

  const header = panel.querySelector(".sa-header");
  let drag = null;
  header.addEventListener("mousedown", (e) => {
    const r = panel.getBoundingClientRect();
    drag = { dx: e.clientX - r.left, dy: e.clientY - r.top };
    e.preventDefault();
  });
  window.addEventListener("mousemove", (e) => {
    if (!drag) return;
    panel.style.left = e.clientX - drag.dx + "px";
    panel.style.top = e.clientY - drag.dy + "px";
    panel.style.right = "auto";
    panel.style.bottom = "auto";
  });
  window.addEventListener("mouseup", () => (drag = null));

  els.chatBtn.addEventListener("click", () => setChatView(true));
  els.chatBack.addEventListener("click", () => setChatView(false));
  els.chatSend.addEventListener("click", sendChat);
  els.chatInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendChat(); }
  });

  document.documentElement.appendChild(host);
  sendPresetCmd({ type: "get_presets" }).catch(() => {});
  browser.runtime.sendMessage({ kind: "get_agent_models" })
    .then((r) => { if (r && r.agents) { agentModels = r.agents; renderModelOptions(); } })
    .catch(() => {});
}

function renderMain() {
  if (!els.preset || !presetsData) return;
  els.preset.innerHTML = "";
  for (const p of presetsData.presets) {
    const o = document.createElement("option");
    o.value = p.id;
    o.textContent = p.name;
    if (p.id === presetsData.active) o.selected = true;
    els.preset.appendChild(o);
  }
  const preset = activePreset();
  els.actions.innerHTML = "";
  buttons = [];
  if (!preset) return;
  preset.actions.forEach((a, i) => {
    const b = document.createElement("button");
    b.textContent = a.label;
    b.addEventListener("click", () => { presetLabel = a.label; runAction(preset.id, i); });
    els.actions.appendChild(b);
    buttons.push(b);
  });
}

function syncPickBtn() {
  if (!els.pickBtn) return;
  const on = !!(window.__saPicker && window.__saPicker.active());
  els.pickBtn.classList.toggle("sa-on", on);
  els.pickBtn.textContent = on ? "\u{1F3AF} Done" : "\u{1F3AF} Pick";
}

function renderChips() {
  if (!els.chips) return;
  syncPickBtn();
  const picker = window.__saPicker;
  const picks = picker ? picker.list() : [];
  els.chips.innerHTML = "";
  picks.forEach((p, i) => {
    const chip = document.createElement("span");
    chip.className = "sa-chip";
    const label = document.createElement("span");
    label.textContent = (i + 1) + " " + p.label;
    const x = document.createElement("button");
    x.textContent = "✕";
    x.addEventListener("click", () => { picker.remove(i); renderChips(); });
    chip.append(label, x);
    els.chips.appendChild(chip);
  });
  if (picks.length > 0) {
    const clear = document.createElement("button");
    clear.className = "sa-chip";
    clear.textContent = "Clear all";
    clear.addEventListener("click", () => { picker.clear(); renderChips(); });
    els.chips.appendChild(clear);
    const using = document.createElement("span");
    using.className = "sa-using";
    using.textContent = "\u{1F3AF} using " + picks.length + " pick" +
      (picks.length > 1 ? "s" : "");
    els.chips.appendChild(using);
  }
  const sel = String(window.getSelection() || "").trim();
  if (sel && picker) {
    const add = document.createElement("button");
    add.className = "sa-chip";
    add.textContent = "＋ Add selection";
    add.addEventListener("click", () => {
      picker.addSelection();
      renderChips();
    });
    els.chips.appendChild(add);
  }
}

async function runAction(presetId, actionIndex) {
  if (chatBubble) finishChatTurn(false);
  chatActive = false;
  lastOutText = null;
  presetSource = selectedSource();
  presetExcerpt = contextExcerpt();
  currentReqId = "req-" + Date.now() + "-" + Math.random().toString(36).slice(2);
  const reqId = currentReqId;
  out.textContent = "⏳ asking " + els.agent.value + "…\n";
  buttons.forEach((b) => (b.disabled = true));
  const resp = await browser.runtime.sendMessage({
    kind: "assist_request", id: reqId,
    preset_id: presetId, action_index: actionIndex, agent: els.agent.value,
    model: els.model.value,
  });
  if (resp && resp.error && reqId === currentReqId) {
    out.textContent = "⚠ " + resp.error;
    buttons.forEach((b) => (b.disabled = false));
  }
}

// ---------- chat view ----------

function setChatView(open) {
  els.actions.style.display = open ? "none" : "";
  out.style.display = open ? "none" : "";
  els.panel.querySelector(".sa-copy").style.display = open ? "none" : "";
  els.save.style.display = open ? "none" : "";
  els.chat.style.display = open ? "flex" : "none";
  if (open) {
    const seed = (lastOutText ?? out.textContent).trim();
    if (chatThread.length === 0 && seed &&
        !seed.startsWith("⚠") && !seed.startsWith("⏳")) {
      chatThread.push({ role: "assistant", text: seed, source: presetSource });
    }
    renderChatLog();
    els.chatInput.focus();
  }
}

function renderMarkdownInto(el, text) {
  el.textContent = "";
  let list = null;
  const flush = () => { if (list) { el.appendChild(list); list = null; } };
  const lines = text.split("\n");
  lines.forEach((line, idx) => {
    let m;
    if ((m = line.match(/^(#{2,3})\s+(.+)$/))) {
      flush();
      const h = document.createElement("div");
      h.className = m[1].length === 2 ? "sa-h2" : "sa-h3";
      renderInline(h, m[2]);
      el.appendChild(h);
    } else if ((m = line.match(/^\s*[-*]\s+(.+)$/))) {
      if (!list || list.tagName !== "UL") { flush(); list = document.createElement("ul"); }
      const li = document.createElement("li");
      renderInline(li, m[1]);
      list.appendChild(li);
    } else if ((m = line.match(/^\s*\d+\.\s+(.+)$/))) {
      if (!list || list.tagName !== "OL") { flush(); list = document.createElement("ol"); }
      const li = document.createElement("li");
      renderInline(li, m[1]);
      list.appendChild(li);
    } else {
      flush();
      renderInline(el, line);
      if (idx < lines.length - 1) el.appendChild(document.createTextNode("\n"));
    }
  });
  flush();
}

function renderChatLog() {
  els.chatLog.innerHTML = "";
  chatThread.forEach((m, i) => {
    const d = document.createElement("div");
    d.className = "sa-msg " + (m.role === "user" ? "sa-msg-user" : "sa-msg-ai");
    if (m.role === "user") d.textContent = m.text;
    else renderMarkdownInto(d, m.text);
    if (m.role !== "user") {
      const tools = document.createElement("div");
      tools.className = "sa-msg-tools";
      const cp = document.createElement("button");
      cp.textContent = "⧉";
      cp.title = "Copy message";
      cp.addEventListener("click", () =>
        navigator.clipboard.writeText(m.text).catch(() => {}));
      tools.appendChild(cp);
      if (i >= 1 && chatThread[i - 1].role === "user") {
        const sv = document.createElement("button");
        sv.textContent = "💾";
        sv.title = "Save this question and answer to Obsidian";
        sv.addEventListener("click", () =>
          saveToVault([qaEntry(chatThread[i - 1].text, m.text, m.source,
            chatThread[i - 1].excerpt)], sv));
        tools.appendChild(sv);
      }
      const isLastAssistant = i === chatThread.length - 1 && m.role !== "user" &&
        i >= 1 && chatThread[i - 1].role === "user";
      if (isLastAssistant) {
        const rt = document.createElement("button");
        rt.textContent = "↻";
        rt.title = "Retry with selected agent/model";
        rt.addEventListener("click", retryLast);
        tools.appendChild(rt);
      }
      d.appendChild(tools);
    }
    els.chatLog.appendChild(d);
  });
  els.chatLog.scrollTop = els.chatLog.scrollHeight;
}

async function sendChat() {
  const text = els.chatInput.value.trim();
  if (!text) return;
  els.chatInput.value = "";
  await sendChatMessage(text);
}

function retryLast() {
  if (els.chatSend.disabled) return;                 // turn in flight
  if (chatThread.length < 2) return;
  const lastA = chatThread.length - 1;
  if (chatThread[lastA].role === "user") return;
  const prevUser = chatThread[lastA - 1];
  if (!prevUser || prevUser.role !== "user") return;
  chatThread.splice(lastA - 1, 2);   // drop question+answer; resend re-adds Q
  renderChatLog();
  sendChatMessage(prevUser.text);
}

async function sendChatMessage(text) {
  if (!text || els.chatSend.disabled) return;
  const history = chatThread.slice(-20);
  chatSource = selectedSource();
  chatThread.push({ role: "user", text, excerpt: contextExcerpt() });
  renderChatLog();
  chatActive = true;
  buttons.forEach((b) => (b.disabled = false));
  currentReqId = "chat-" + Date.now() + "-" + Math.random().toString(36).slice(2);
  els.chatSend.disabled = true;
  els.chatInput.disabled = true;
  chatBubble = document.createElement("div");
  chatBubble.className = "sa-msg sa-msg-ai";
  chatBubble.textContent = "⏳";
  els.chatLog.appendChild(chatBubble);
  els.chatLog.scrollTop = els.chatLog.scrollHeight;
  let resp = null;
  try {
    resp = await browser.runtime.sendMessage({
      kind: "chat_request", id: currentReqId,
      preset_id: els.preset.value, agent: els.agent.value,
      model: els.model.value, history, message: text,
    });
  } catch (e) {
    resp = { error: e.message || "extension messaging failed" };
  }
  if (resp && resp.error) {
    chatBubble.textContent = "⚠ " + resp.error;
    finishChatTurn(false);
  }
}

function finishChatTurn(keep) {
  if (chatBubble) {
    const text = chatBubble.textContent;
    if (keep) {
      chatThread.push({ role: "assistant", text, source: chatSource });
      renderChatLog(); // re-render so the fresh bubble gets hover tools
    } else {
      renderMarkdownInto(chatBubble, text); // error bubble isn't in chatThread
    }
  }
  chatBubble = null;
  els.chatSend.disabled = false;
  els.chatInput.disabled = false;
}

// ---------- preset editor ----------

function editorActionRow(action) {
  const row = document.createElement("div");
  row.className = "sa-action-row";
  const inline = document.createElement("div");
  inline.className = "sa-inline";
  const label = document.createElement("input");
  label.type = "text";
  label.maxLength = 24;
  label.placeholder = "Button label";
  label.value = action ? action.label : "";
  const del = document.createElement("button");
  del.className = "sa-danger";
  del.textContent = "✕";
  del.addEventListener("click", () => row.remove());
  inline.append(label, del);
  const instr = document.createElement("textarea");
  instr.maxLength = 2000;
  instr.placeholder = "Instruction for the AI";
  instr.value = action ? action.instruction : "";
  row.append(inline, instr);
  return row;
}

function renderEditor(preset) {
  const ed = els.editor;
  ed.style.display = "flex";
  ed.innerHTML = "";
  editingId = preset ? preset.id : null;
  const builtin = preset && preset.builtin;

  const picker = document.createElement("div");
  picker.className = "sa-inline";
  const sel = document.createElement("select");
  for (const p of presetsData.presets) {
    const o = document.createElement("option");
    o.value = p.id;
    o.textContent = p.name + (p.id === presetsData.active ? " (active)" : "");
    if (preset && p.id === preset.id) o.selected = true;
    sel.appendChild(o);
  }
  sel.addEventListener("change", () =>
    renderEditor(presetsData.presets.find((p) => p.id === sel.value)));
  const newBtn = document.createElement("button");
  newBtn.className = "sa-muted";
  newBtn.textContent = "+ New preset";
  newBtn.addEventListener("click", () => renderEditor(null));
  picker.append(sel, newBtn);
  ed.appendChild(picker);

  const nameLabel = document.createElement("label");
  nameLabel.textContent = "Preset name";
  const name = document.createElement("input");
  name.type = "text";
  name.className = "sa-preset-name";
  name.maxLength = 40;
  name.value = preset ? preset.name : "";
  name.disabled = Boolean(builtin);
  ed.append(nameLabel, name);

  const actionsLabel = document.createElement("label");
  actionsLabel.textContent = "Buttons (1-6)";
  ed.appendChild(actionsLabel);
  const actionsBox = document.createElement("div");
  actionsBox.style.display = "flex";
  actionsBox.style.flexDirection = "column";
  actionsBox.style.gap = "6px";
  (preset ? preset.actions : [null]).forEach((a) =>
    actionsBox.appendChild(editorActionRow(a)));
  ed.appendChild(actionsBox);
  const addAction = document.createElement("button");
  addAction.className = "sa-muted";
  addAction.textContent = "+ Add button";
  addAction.addEventListener("click", () => {
    if (actionsBox.children.length < 6)
      actionsBox.appendChild(editorActionRow(null));
  });
  ed.appendChild(addAction);

  if (preset) {
    const ctxLabel = document.createElement("label");
    ctxLabel.textContent = "Context documents (max 3, .md/.txt/.pdf)";
    ed.appendChild(ctxLabel);
    for (const fname of preset.contexts) {
      const item = document.createElement("div");
      item.className = "sa-ctx-item";
      const nameSpan = document.createElement("span");
      nameSpan.textContent = "📄 " + fname;
      const rm = document.createElement("button");
      rm.className = "sa-danger";
      rm.textContent = "✕";
      rm.addEventListener("click", () => sendPresetCmd({
        type: "remove_context", preset_id: preset.id, filename: fname }));
      item.append(nameSpan, rm);
      ed.appendChild(item);
    }
    const file = document.createElement("input");
    file.type = "file";
    file.accept = ".md,.txt,.pdf";
    file.addEventListener("change", () => {
      const f = file.files[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = () => {
        const b64 = String(reader.result).split(",", 2)[1];
        sendPresetCmd({ type: "upload_context", preset_id: preset.id,
                        filename: f.name, data_b64: b64 });
      };
      reader.readAsDataURL(f);
    });
    ed.appendChild(file);
  }

  const err = document.createElement("div");
  err.className = "sa-err";
  ed.appendChild(err);
  els.editorErr = err;

  const controls = document.createElement("div");
  controls.className = "sa-inline";
  const save = document.createElement("button");
  save.textContent = "Save";
  save.addEventListener("click", () => {
    const actions = [...actionsBox.children].map((row) => ({
      label: row.querySelector("input").value,
      instruction: row.querySelector("textarea").value,
    }));
    const p = { name: name.value, actions };
    if (preset) p.id = preset.id;
    sendPresetCmd({ type: "save_preset", preset: p });
  });
  const close = document.createElement("button");
  close.className = "sa-muted";
  close.textContent = "Close";
  close.addEventListener("click", () => {
    ed.style.display = "none";
    els.main.style.display = "";
  });
  controls.append(save, close);
  if (preset && !builtin) {
    const delPreset = document.createElement("button");
    delPreset.className = "sa-danger";
    delPreset.textContent = "Delete preset";
    delPreset.addEventListener("click", () =>
      sendPresetCmd({ type: "delete_preset", id: preset.id }));
    controls.appendChild(delPreset);
  }
  ed.appendChild(controls);
}

function captureEditorFields() {
  const nameInput = els.editor.querySelector(".sa-preset-name");
  const rows = [...els.editor.querySelectorAll(".sa-action-row")].map((row) => ({
    label: row.querySelector("input").value,
    instruction: row.querySelector("textarea").value,
  }));
  return { name: nameInput ? nameInput.value : "", rows };
}

function restoreEditorFields(captured) {
  const nameInput = els.editor.querySelector(".sa-preset-name");
  if (nameInput) nameInput.value = captured.name;
  const actionsBox = els.editor.querySelector(".sa-action-row")?.parentElement;
  if (!actionsBox) return;
  const rows = [...actionsBox.children];
  captured.rows.forEach((r, i) => {
    let row = rows[i];
    if (!row) {
      row = editorActionRow(null);
      actionsBox.appendChild(row);
      rows.push(row);
    }
    row.querySelector("input").value = r.label;
    row.querySelector("textarea").value = r.instruction;
  });
}

function showPanel(show) {
  if (!show) window.__saPicker?.stop();
  if (show && !host) buildPanel();
  if (host) host.style.display = show ? "" : "none";
}

// ---------- messaging ----------

browser.runtime.onMessage.addListener((msg) => {
  if (msg.kind === "collect_page") {
    return Promise.resolve(collectPage());
  }
  if (msg.kind === "sharing_state") {
    showPanel(msg.sharing);
    return;
  }
  if (msg.kind === "presets") {
    const editorOpen = els.editor && els.editor.style.display === "flex";
    const preserving = editorOpen && editingId != null;
    const captured = preserving ? captureEditorFields() : null;
    presetsData = { active: msg.active, presets: msg.presets };
    renderMain();
    if (editorOpen) {
      const target = presetsData.presets.find((p) => p.id === editingId) ||
                     activePreset();
      renderEditor(target);
      if (preserving && target && target.id === editingId) restoreEditorFields(captured);
    }
    return;
  }
  if (msg.kind === "preset_error") {
    if (els.editorErr) els.editorErr.textContent = "⚠ " + msg.error;
    return;
  }
  if (msg.kind === "agent_models") {
    agentModels = msg.agents;
    renderModelOptions();
    return;
  }
  if (msg.kind === "save_done" || msg.kind === "save_error") {
    if (msg.id === pendingSaveId) {
      finishSave(msg.kind === "save_done", msg.error);
    }
    return;
  }
  if (!out || msg.id !== currentReqId) return;
  if (chatActive && chatBubble) {
    if (msg.kind === "assist_chunk") {
      if (chatBubble.textContent === "⏳") chatBubble.textContent = "";
      chatBubble.textContent += msg.text || "";
      els.chatLog.scrollTop = els.chatLog.scrollHeight;
    } else if (msg.kind === "assist_done") {
      finishChatTurn(true);
    } else if (msg.kind === "assist_error") {
      chatBubble.textContent += "\n⚠ " + (msg.error || "unknown error");
      finishChatTurn(false);
    }
    return;
  }
  if (msg.kind === "assist_chunk") {
    if (out.textContent.startsWith("⏳")) out.textContent = "";
    out.textContent += msg.text || "";
    out.scrollTop = out.scrollHeight;
  } else if (msg.kind === "assist_done") {
    lastOutText = out.textContent;
    renderMarkdownInto(out, out.textContent); // streamed plain; format once final
    buttons.forEach((b) => (b.disabled = false));
  } else if (msg.kind === "assist_error") {
    out.textContent += "\n⚠ " + (msg.error || "unknown error");
    buttons.forEach((b) => (b.disabled = false));
  }
});

browser.runtime.sendMessage({ kind: "get_sharing_state" })
  .then((r) => showPanel(Boolean(r && r.sharing)))
  .catch(() => {});
