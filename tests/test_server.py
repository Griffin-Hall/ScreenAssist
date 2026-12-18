import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from screen_assist.config import AgentConfig, Config, DEFAULT_VAULT_DIR
from screen_assist.hub import ExtensionHub
from screen_assist.presets import PresetStore
from screen_assist import server as server_module
from screen_assist.server import create_app

ECHO_AGENT = AgentConfig(command=["bash", "-c", 'printf "reply"', "argv0"])


@pytest.fixture
def app_client(tmp_path):
    cfg = Config(port=8765, text_cap=8000, timeout_seconds=30,
                 vault_save_dir=DEFAULT_VAULT_DIR,
                 agents={"claude": ECHO_AGENT})
    hub = ExtensionHub()
    store = PresetStore(tmp_path / "presets.json", tmp_path / "contexts")
    app = create_app(cfg, hub, store)
    return TestClient(app), hub, store


def test_status(app_client):
    client, hub, _ = app_client
    r = client.get("/status")
    assert r.status_code == 200
    assert r.json() == {"sharing": False, "desktop_sharing": False, "native_sharing": False,
                        "extension_connected": False,
                        "version": "0.10.0"}


def test_native_sharing_does_not_enable_tab_capture(app_client):
    client, hub, _ = app_client
    hub.native_sharing = True
    status = client.get("/status").json()
    assert status["desktop_sharing"] and status["native_sharing"]
    assert not status["sharing"] and not status["extension_connected"]
    assert client.get("/context/active-tab").status_code == 409


def test_sharing_toggle(app_client):
    client, hub, _ = app_client
    assert client.post("/sharing/start").json() == {"sharing": True}
    assert hub.sharing is True
    assert client.post("/sharing/stop").json() == {"sharing": False}


def test_context_refused_when_sharing_off(app_client):
    client, _, _ = app_client
    r = client.get("/context/active-tab")
    assert r.status_code == 409
    assert r.json()["detail"] == "sharing_off"


def test_context_503_when_extension_missing(app_client):
    client, hub, _ = app_client
    client.post("/sharing/start")
    r = client.get("/context/active-tab")
    assert r.status_code == 503
    assert r.json()["detail"] == "extension_not_connected"


def test_assist_unknown_action_400(app_client):
    client, _, _ = app_client
    client.post("/sharing/start")
    r = client.post("/assist/hack", json={"agent": "claude"})
    assert r.status_code == 400


def test_websocket_capture_and_http_context(app_client):
    client, hub, _ = app_client
    # NOTE: deviation from the brief — wrap in `with client:` so the
    # websocket connection and the nested HTTP call share one TestClient
    # portal/event-loop. Without this, TestClient spins up a *separate*
    # portal (its own thread + event loop) for the unscoped `client.get()`
    # call, and hub.request_capture() ends up awaiting the websocket's
    # send() coroutine (bound to the first portal's loop) from the second
    # portal's loop — a cross-event-loop await that never wakes up and
    # deadlocks the test. Entering `with client:` makes TestClient reuse a
    # single portal for every call in the block, which is exactly what the
    # brief's inline `import threading` comment implies was intended.
    with client:
        client.post("/sharing/start")
        with client.websocket_connect("/ws/extension") as ws:
            first = ws.receive_json()
            assert first == {"type": "sharing_state", "sharing": True}
            ws.receive_json()  # agent_models

            import threading

            result = {}

            def do_http():
                result["resp"] = client.get("/context/active-tab")

            t = threading.Thread(target=do_http)
            t.start()
            req = ws.receive_json()
            assert req["type"] == "capture_request"
            ws.send_json({"type": "capture_response", "id": req["id"], "ok": True,
                          "context": {"url": "https://x.test", "title": "T",
                                      "visible_text": "hello", "capture_mode": "text"}})
            t.join(timeout=10)
            assert result["resp"].status_code == 200
            assert result["resp"].json()["url"] == "https://x.test"


def test_capture_response_not_ok_yields_502(app_client):
    client, hub, _ = app_client
    # See test_websocket_capture_and_http_context above for why this needs
    # `with client:` — TestClient must reuse a single portal/event-loop for
    # both the websocket and the nested HTTP call, or request_capture()'s
    # await on send() deadlocks across event loops.
    with client:
        client.post("/sharing/start")
        with client.websocket_connect("/ws/extension") as ws:
            first = ws.receive_json()
            assert first == {"type": "sharing_state", "sharing": True}
            ws.receive_json()  # agent_models

            import threading

            result = {}

            def do_http():
                result["resp"] = client.get("/context/active-tab")

            t = threading.Thread(target=do_http)
            t.start()
            req = ws.receive_json()
            assert req["type"] == "capture_request"
            ws.send_json({"type": "capture_response", "id": req["id"], "ok": False,
                          "error": "tab closed"})
            t.join(timeout=10)
            assert result["resp"].status_code == 502
            assert result["resp"].json()["detail"] == "tab closed"


def test_websocket_assist_request_streams_chunks(app_client):
    client, hub, _ = app_client
    client.post("/sharing/start")
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "assist_request", "id": "r1",
                      "preset_id": "general", "action_index": 0,
                      "agent": "claude"})
        req = ws.receive_json()
        assert req["type"] == "capture_request"
        ws.send_json({"type": "capture_response", "id": req["id"], "ok": True,
                      "context": {"url": "u", "title": "t",
                                  "visible_text": "body", "capture_mode": "text"}})
        frames = []
        while True:
            frame = ws.receive_json()
            frames.append(frame)
            if frame["type"] in ("assist_done", "assist_error"):
                break
        assert frames[-1] == {"type": "assist_done", "id": "r1"}
        text = "".join(f["text"] for f in frames if f["type"] == "assist_chunk")
        assert "reply" in text


def test_websocket_set_sharing_toggles_and_broadcasts(app_client):
    client, hub, _ = app_client
    with client.websocket_connect("/ws/extension") as ws:
        assert ws.receive_json() == {"type": "sharing_state", "sharing": False}
        ws.receive_json()  # agent_models
        ws.send_json({"type": "set_sharing", "sharing": True})
        assert ws.receive_json() == {"type": "sharing_state", "sharing": True}
        assert hub.sharing is True
        ws.send_json({"type": "set_sharing", "sharing": False})
        assert ws.receive_json() == {"type": "sharing_state", "sharing": False}
        assert hub.sharing is False


def test_ws_get_presets(app_client):
    client, hub, store = app_client
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "get_presets"})
        m = ws.receive_json()
        assert m["type"] == "presets" and m["active"] == "general"
        assert [p["id"] for p in m["presets"]] == ["general", "job-applications"]


def test_ws_save_and_delete_preset(app_client):
    client, hub, store = app_client
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()
        ws.receive_json()  # agent_models
        ws.send_json({"type": "save_preset", "preset": {
            "name": "Shopping", "actions": [
                {"label": "Compare", "instruction": "Compare prices."}]}})
        m = ws.receive_json()
        assert m["type"] == "presets"
        assert any(p["id"] == "shopping" for p in m["presets"])
        ws.send_json({"type": "delete_preset", "id": "shopping"})
        m = ws.receive_json()
        assert all(p["id"] != "shopping" for p in m["presets"])


def test_ws_preset_error_reply(app_client):
    client, hub, store = app_client
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()
        ws.receive_json()  # agent_models
        ws.send_json({"type": "delete_preset", "id": "general"})
        m = ws.receive_json()
        assert m["type"] == "preset_error"
        assert "cannot be deleted" in m["error"]


def test_ws_set_active_preset(app_client):
    client, hub, store = app_client
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()
        ws.receive_json()  # agent_models
        ws.send_json({"type": "set_active_preset", "id": "job-applications"})
        m = ws.receive_json()
        assert m["type"] == "presets" and m["active"] == "job-applications"


def test_ws_upload_and_remove_context(app_client):
    import base64
    client, hub, store = app_client
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()
        ws.receive_json()  # agent_models
        ws.send_json({"type": "upload_context", "preset_id": "general",
                      "filename": "resume.md",
                      "data_b64": base64.b64encode(b"my resume").decode()})
        m = ws.receive_json()
        assert m["type"] == "presets"
        assert "resume.md" in m["presets"][0]["contexts"]
        ws.send_json({"type": "remove_context", "preset_id": "general",
                      "filename": "resume.md"})
        m = ws.receive_json()
        assert m["presets"][0]["contexts"] == []


def test_ws_assist_unknown_preset_errors(app_client):
    client, hub, store = app_client
    client.post("/sharing/start")
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()
        ws.receive_json()  # agent_models
        ws.send_json({"type": "assist_request", "id": "r9",
                      "preset_id": "ghost", "action_index": 0,
                      "agent": "claude"})
        m = ws.receive_json()
        assert m["type"] == "assist_error" and "unknown preset" in m["error"]


def test_ws_sends_agent_models_on_attach(app_client):
    client, hub, store = app_client
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        m = ws.receive_json()
        assert m == {"type": "agent_models", "agents": {"claude": {"models": []}}}


def test_chat_frame_streams_and_passes_history_model(app_client, monkeypatch):
    client, hub, store = app_client
    captured = {}

    async def fake_run_assist(cfg, hub, instruction, agent_name, **kwargs):
        captured["instruction"] = instruction
        captured["agent_name"] = agent_name
        captured.update(kwargs)
        yield "hi"

    monkeypatch.setattr(server_module, "run_assist", fake_run_assist)
    client.post("/sharing/start")
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "chat", "id": "c1", "preset_id": "general",
                      "agent": "claude", "model": "fable",
                      "history": [{"role": "user", "text": "q"}],
                      "message": "follow"})
        frames = []
        while True:
            frame = ws.receive_json()
            frames.append(frame)
            if frame["type"] in ("assist_done", "assist_error"):
                break
        assert frames == [{"type": "assist_chunk", "id": "c1", "text": "hi"},
                          {"type": "assist_done", "id": "c1"}]
    assert captured["instruction"] == server_module.CHAT_INSTRUCTION
    assert captured["model"] == "fable"
    assert captured["history"] == [{"role": "user", "text": "q"}]
    assert captured["chat_message"] == "follow"


def test_chat_unknown_model_yields_assist_error(tmp_path):
    cfg = Config(port=8765, text_cap=8000, timeout_seconds=30,
                 vault_save_dir=DEFAULT_VAULT_DIR,
                 agents={"claude": AgentConfig(
                     command=["bash", "-c", 'printf "reply"', "argv0"],
                     model_flag="--model", models=["fable"])})
    hub = ExtensionHub()
    store = PresetStore(tmp_path / "presets.json", tmp_path / "contexts")
    app = create_app(cfg, hub, store)
    client = TestClient(app)
    client.post("/sharing/start")
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "chat", "id": "c2", "preset_id": "general",
                      "agent": "claude", "model": "nope",
                      "history": [], "message": "hi"})
        m = ws.receive_json()
        assert m["type"] == "assist_error" and "unknown model" in m["error"]


def test_chat_history_length_clamped(app_client, monkeypatch):
    client, hub, store = app_client
    captured = {}

    async def fake_run_assist(cfg, hub, instruction, agent_name, **kwargs):
        captured.update(kwargs)
        yield "ok"

    monkeypatch.setattr(server_module, "run_assist", fake_run_assist)
    client.post("/sharing/start")
    long_history = [{"role": "user", "text": str(i)} for i in range(60)]
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "chat", "id": "c3", "preset_id": "general",
                      "agent": "claude", "history": long_history,
                      "message": "hi"})
        while True:
            frame = ws.receive_json()
            if frame["type"] in ("assist_done", "assist_error"):
                break
    assert len(captured["history"]) == 40
    assert captured["history"] == long_history[-40:]


def test_assist_request_forwards_model(app_client, monkeypatch):
    client, hub, store = app_client
    captured = {}

    async def fake_run_assist(cfg, hub, instruction, agent_name, **kwargs):
        captured.update(kwargs)
        yield "reply"

    monkeypatch.setattr(server_module, "run_assist", fake_run_assist)
    client.post("/sharing/start")
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "assist_request", "id": "r1",
                      "preset_id": "general", "action_index": 0,
                      "agent": "claude", "model": "fable"})
        while True:
            frame = ws.receive_json()
            if frame["type"] in ("assist_done", "assist_error"):
                break
    assert captured["model"] == "fable"


def _client_with_vault(tmp_path, vault_save_dir):
    cfg = Config(port=8765, text_cap=8000, timeout_seconds=30,
                 vault_save_dir=vault_save_dir,
                 agents={"claude": ECHO_AGENT})
    hub = ExtensionHub()
    store = PresetStore(tmp_path / "presets.json", tmp_path / "contexts")
    return TestClient(create_app(cfg, hub, store))


def test_save_note_appends_and_replies_done(tmp_path):
    save_dir = tmp_path / "notes"
    save_dir.mkdir()
    client = _client_with_vault(tmp_path, str(save_dir))
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "save_note", "id": "s1", "title": "T",
                      "url": "https://e.x", "agent": "claude",
                      "model": "fable", "content": "hello"})
        m = ws.receive_json()
        assert m["type"] == "save_done" and m["id"] == "s1"
        assert m["path"].endswith(".md")
    text = Path(m["path"]).read_text(encoding="utf-8")
    assert "## T" in text
    assert "hello" in text


def test_save_note_unreachable_dir_replies_error(tmp_path):
    save_dir = tmp_path / "gone" / "notes"
    client = _client_with_vault(tmp_path, str(save_dir))
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "save_note", "id": "s2", "title": "T",
                      "url": "https://e.x", "agent": "claude",
                      "model": "fable", "content": "hello"})
        m = ws.receive_json()
        assert m == {"type": "save_error", "id": "s2",
                    "error": "vault not reachable"}
    assert list(tmp_path.rglob("*.md")) == []


def test_save_note_path_immune_to_fields(tmp_path):
    save_dir = tmp_path / "notes"
    save_dir.mkdir()
    client = _client_with_vault(tmp_path, str(save_dir))
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()  # sharing_state
        ws.receive_json()  # agent_models
        ws.send_json({"type": "save_note", "id": "s3", "title": "../../evil",
                      "url": "../../x", "agent": "claude", "model": "fable",
                      "content": "hi"})
        m = ws.receive_json()
        assert m["type"] == "save_done"
    assert Path(m["path"]).parent == save_dir


def test_ws_upload_context_bad_base64_is_graceful(app_client):
    client, hub, store = app_client
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()
        ws.receive_json()  # agent_models
        ws.send_json({"type": "upload_context", "preset_id": "general",
                      "filename": "r.md", "data_b64": "!!!not-base64!!!"})
        m = ws.receive_json()
        assert m["type"] == "preset_error"
        assert "invalid file data" in m["error"]
        # session must survive: a follow-up message still works
        ws.send_json({"type": "get_presets"})
        assert ws.receive_json()["type"] == "presets"


def _entry(q="What repos?"):
    return {"question": q, "answer": "Two.", "agent": "claude", "model": "fable"}


def test_save_note_entries_write_qa_entries(tmp_path):
    save_dir = tmp_path / "notes"
    save_dir.mkdir()
    client = _client_with_vault(tmp_path, str(save_dir))
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "save_note", "id": "e1", "title": "T", "url": "https://e.x",
                      "entries": [_entry("First q"), _entry("Second q")]})
        m = ws.receive_json()
        assert m["type"] == "save_done"
    text = Path(m["path"]).read_text(encoding="utf-8")
    assert "· First q" in text and "· Second q" in text
    assert "**Context:** Waterfox · T (https://e.x) · claude/fable" in text


def test_save_note_bad_entries_rejected(tmp_path):
    save_dir = tmp_path / "notes"
    save_dir.mkdir()
    client = _client_with_vault(tmp_path, str(save_dir))
    bad = ["x", [{"question": 1, "answer": "a"}], [_entry()] * 51, []]
    with client.websocket_connect("/ws/extension") as ws:
        ws.receive_json()
        ws.receive_json()
        for i, entries in enumerate(bad):
            ws.send_json({"type": "save_note", "id": f"b{i}", "title": "T",
                          "url": "u", "entries": entries})
            assert ws.receive_json() == {"type": "save_error", "id": f"b{i}",
                                         "error": "invalid entries"}
    assert list(tmp_path.rglob("*.md")) == []
