// Screen Assist background: WebSocket bridge to the local daemon.
"use strict";

const WS_URL = "ws://127.0.0.1:8765/ws/extension";
const TEXT_CAP = 8000;

let ws = null;
let sharing = false;
let backoffMs = 1000;
let agentModels = null;

function updateButton(daemonDown) {
  const color = sharing ? "green" : "grey";
  browser.browserAction.setIcon({
    path: { 16: `icons/${color}-16.png`, 32: `icons/${color}-32.png` },
  });
  browser.browserAction.setBadgeText({ text: daemonDown ? "!" : sharing ? "ON" : "" });
  browser.browserAction.setBadgeBackgroundColor({ color: daemonDown ? "#e74c3c" : "#2ecc71" });
  browser.browserAction.setTitle({
    title: daemonDown
      ? "Screen Assist: daemon not running (start screen-assist)"
      : sharing
        ? "Screen Assist: SHARING (click to stop)"
        : "Screen Assist: sharing OFF (click to start)",
  });
}

function connect() {
  ws = new WebSocket(WS_URL);
  ws.onopen = () => { backoffMs = 1000; updateButton(false); };
  ws.onmessage = (ev) => handleDaemonMessage(JSON.parse(ev.data));
  ws.onclose = () => {
    ws = null;
    for (const id of pendingSaves.keys()) failSave(id);
    setSharing(false); // fail safe: no daemon = not sharing
    updateButton(true);
    setTimeout(connect, backoffMs);
    backoffMs = Math.min(backoffMs * 2, 30000);
  };
  ws.onerror = () => { try { ws.close(); } catch (_) {} };
}

function send(msg) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
}

function setSharing(value) {
  sharing = value;
  updateButton(!ws || ws.readyState !== WebSocket.OPEN);
  browser.tabs.query({}).then((tabs) => {
    for (const t of tabs) {
      browser.tabs.sendMessage(t.id, { kind: "sharing_state", sharing })
        .catch(() => {}); // tabs without our content script
    }
  });
}

async function captureActiveTab(includeScreenshot) {
  if (!sharing) throw new Error("sharing is off");
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  if (!tab) throw new Error("no active tab");

  const context = {
    url: tab.url || "",
    title: tab.title || "",
    selected_text: "",
    visible_text: "",
    dom_snippet: "",
    capture_mode: "text",
  };

  let textOk = false;
  try {
    const page = await browser.tabs.sendMessage(tab.id, { kind: "collect_page" });
    context.selected_text = (page.selected_text || "").slice(0, TEXT_CAP);
    context.visible_text = (page.visible_text || "").slice(0, TEXT_CAP);
    context.dom_snippet = (page.dom_snippet || "").slice(0, 2000);
    const picks = Array.isArray(page.picks) ? page.picks.slice(0, 8) : [];
    if (picks.length > 0) {
      context.capture_mode = "picks";
      context.selected_text = "";
      context.visible_text = "";
      context.dom_snippet = "";
      let promoted = false;
      context.picks = picks.map((p) => {
        const pick = { kind: p.kind, label: (p.label || "").slice(0, 80),
          text: (p.text || "").slice(0, TEXT_CAP) };
        if (p.html) pick.html = String(p.html).slice(0, 2000);
        if (p.screenshot_b64 && !promoted) {
          context.screenshot_b64 = p.screenshot_b64; // first box crop rides along
          promoted = true;
        }
        return pick; // per-pick screenshots stripped from the wire
      });
      if (!sharing || !(await browser.tabs.get(tab.id)).active) throw new Error("Capture cancelled");
      return context;
    }
    context.extraction = page.extraction || "innertext";
    textOk = context.visible_text.length > 0 || context.selected_text.length > 0;
  } catch (_) {
    textOk = false; // PDF viewer, about: pages, sandboxed frames
  }

  if (includeScreenshot || !textOk) {
    try {
      if (!sharing || !(await browser.tabs.get(tab.id)).active) throw new Error("Capture cancelled");
      const dataUrl = await browser.tabs.captureTab(tab.id, {
        format: "jpeg", quality: 70,
      });
      context.screenshot_b64 = dataUrl.split(",", 2)[1];
      if (!textOk) context.capture_mode = "screenshot_fallback";
    } catch (e) {
      if (!textOk) throw new Error("neither text nor screenshot capture worked: " + e.message);
    }
  }
  if (!sharing || !(await browser.tabs.get(tab.id)).active) throw new Error("Capture cancelled");
  return context;
}

async function cropDataUrl(dataUrl, rect, dpr) {
  const img = new Image();
  await new Promise((res, rej) => {
    img.onload = res;
    img.onerror = () => rej(new Error("image decode failed"));
    img.src = dataUrl;
  });
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(rect.w * dpr));
  canvas.height = Math.max(1, Math.round(rect.h * dpr));
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img, Math.round(rect.x * dpr), Math.round(rect.y * dpr),
    canvas.width, canvas.height, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.85).split(",", 2)[1];
}

async function handleDaemonMessage(msg) {
  if (msg.type === "sharing_state") {
    setSharing(msg.sharing);
  } else if (msg.type === "capture_request") {
    try {
      const context = await captureActiveTab(msg.include_screenshot);
      send({ type: "capture_response", id: msg.id, ok: true, context });
    } catch (e) {
      send({ type: "capture_response", id: msg.id, ok: false, error: e.message });
    }
  } else if (msg.type === "presets" || msg.type === "preset_error") {
    browser.tabs.query({}).then((tabs) => {
      for (const t of tabs) {
        browser.tabs.sendMessage(t.id, {
          kind: msg.type, active: msg.active, presets: msg.presets,
          error: msg.error,
        }).catch(() => {});
      }
    });
  } else if (msg.type === "agent_models") {
    agentModels = msg.agents;
    browser.tabs.query({}).then((tabs) => {
      for (const t of tabs) {
        browser.tabs.sendMessage(t.id, {
          kind: "agent_models", agents: msg.agents,
        }).catch(() => {});
      }
    });
  } else if (msg.type === "assist_chunk" || msg.type === "assist_done" ||
             msg.type === "assist_error") {
    const tabId = pendingAssist.get(msg.id);
    if (tabId !== undefined) {
      browser.tabs.sendMessage(tabId, {
        kind: msg.type, id: msg.id, text: msg.text, error: msg.error,
      }).catch(() => {});
      if (msg.type !== "assist_chunk") pendingAssist.delete(msg.id);
    }
  } else if (msg.type === "save_done" || msg.type === "save_error") {
    const tabId = pendingSaves.get(msg.id);
    if (tabId !== undefined) {
      browser.tabs.sendMessage(tabId, {
        kind: msg.type, id: msg.id, path: msg.path, error: msg.error,
      }).catch(() => {});
      pendingSaves.delete(msg.id);
    }
  }
}

const pendingAssist = new Map(); // assist request id -> originating tabId
const pendingSaves = new Map(); // save request id -> originating tabId

function failSave(id) {
  const tabId = pendingSaves.get(id);
  if (tabId === undefined) return;
  pendingSaves.delete(id);
  browser.tabs.sendMessage(tabId, { kind: "save_error", id,
    error: "Save unconfirmed. Check today's note before retrying." }).catch(() => {});
}

browser.runtime.onMessage.addListener((msg, sender) => {
  if (msg.kind === "get_sharing_state") {
    return Promise.resolve({ sharing });
  }
  if (msg.kind === "preset_cmd") {
    if (!["get_presets", "set_active_preset", "save_preset", "delete_preset",
          "upload_context", "remove_context"].includes(msg.msg?.type)) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      return Promise.resolve({ error: "daemon not connected" });
    }
    send(msg.msg);
    return Promise.resolve({ ok: true });
  }
  if (msg.kind === "capture_region") {
    if (!sharing) return Promise.resolve({ error: "sharing is off" });
    return (async () => {
      try {
        const tab = await browser.tabs.get(sender.tab.id);
        if (!sharing || !tab.active) return { error: "Capture cancelled" };
        const dataUrl = await browser.tabs.captureTab(tab.id, { format: "jpeg", quality: 85 });
        const b64 = await cropDataUrl(dataUrl, msg.rect, msg.dpr || 1);
        return sharing ? { b64 } : { error: "Sharing is off" };
      } catch (e) {
        return { error: e.message };
      }
    })();
  }
  if (msg.kind === "assist_request") {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      return Promise.resolve({ error: "daemon not connected" });
    }
    pendingAssist.set(msg.id, sender.tab.id);
    send({ type: "assist_request", id: msg.id, preset_id: msg.preset_id,
           action_index: msg.action_index, agent: msg.agent, model: msg.model });
    return Promise.resolve({ ok: true });
  }
  if (msg.kind === "chat_request") {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      return Promise.resolve({ error: "daemon not connected" });
    }
    if (!sender.tab) return Promise.resolve({ error: "no originating tab" });
    pendingAssist.set(msg.id, sender.tab.id);
    send({ type: "chat", id: msg.id, preset_id: msg.preset_id,
           agent: msg.agent, model: msg.model,
           history: msg.history, message: msg.message });
    return Promise.resolve({ ok: true });
  }
  if (msg.kind === "get_agent_models") {
    return Promise.resolve({ agents: agentModels });
  }
  if (msg.kind === "save_request") {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      return Promise.resolve({ error: "daemon not connected" });
    }
    if (!sender.tab) return Promise.resolve({ error: "no originating tab" });
    pendingSaves.set(msg.id, sender.tab.id);
    setTimeout(() => failSave(msg.id), 15000);
    send({ type: "save_note", id: msg.id, title: msg.title, url: msg.url,
           agent: msg.agent, model: msg.model, content: msg.content,
           entries: msg.entries });
    return Promise.resolve({ ok: true });
  }
});

// Toolbar button: one-click sharing toggle (daemon owns the state).
browser.browserAction.onClicked.addListener(() => {
  if (ws && ws.readyState === WebSocket.OPEN) {
    send({ type: "set_sharing", sharing: !sharing });
  } else {
    updateButton(true);
  }
});

updateButton(true); // daemon state unknown until the socket opens
connect();
