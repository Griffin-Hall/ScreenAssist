from pathlib import Path

import pytest
import screen_assist.assist as assist_mod
from screen_assist.assist import redact_context, resolve_model, run_assist
from screen_assist.config import AgentConfig, Config, DEFAULT_VAULT_DIR
from screen_assist.hub import ExtensionHub
from screen_assist.prompts import CHAT_INSTRUCTION

ECHO_AGENT = AgentConfig(command=["bash", "-c", 'printf "%s" "$1"', "argv0"])


def make_cfg():
    return Config(port=8765, text_cap=8000, timeout_seconds=30,
                  vault_save_dir=DEFAULT_VAULT_DIR,
                  agents={"claude": ECHO_AGENT})


class FakeHub(ExtensionHub):
    def __init__(self, context):
        super().__init__()
        self.sharing = True
        self._context = context
        self.requests = []

    async def request_capture(self, include_screenshot=False, timeout=15.0):
        self.requests.append(include_screenshot)
        return dict(self._context)


async def collect(gen):
    return "".join([c async for c in gen])


def test_redact_context_covers_text_fields():
    ctx = {"url": "u", "visible_text": "key sk-abc123def456ghi789jkl012",
           "selected_text": "AKIAIOSFODNN7EXAMPLE", "title": "t"}
    out = redact_context(ctx)
    assert "sk-abc" not in out["visible_text"]
    assert "AKIA" not in out["selected_text"]
    assert out["url"] == "u"


async def test_full_pipeline_redacts_and_prompts():
    hub = FakeHub({"url": "https://x.test", "title": "T",
                   "visible_text": "secret sk-abc123def456ghi789jkl012 here",
                   "capture_mode": "text"})
    out = await collect(run_assist(make_cfg(), hub, "Explain the page.", "claude"))
    assert "[REDACTED:openai_key]" in out          # redaction reached the prompt
    assert "sk-abc123def456ghi789jkl012" not in out
    assert '<page_content untrusted="true">' in out  # fencing reached the agent


async def test_screenshot_fallback_when_no_text():
    hub = FakeHub({"url": "https://x.test", "title": "T", "visible_text": "",
                   "capture_mode": "text"})
    # second capture (with screenshot) returns fallback mode
    orig = hub.request_capture

    async def request_capture(include_screenshot=False, timeout=15.0):
        ctx = await orig(include_screenshot, timeout)
        if include_screenshot:
            ctx["capture_mode"] = "screenshot_fallback"
        return ctx

    hub.request_capture = request_capture
    out = await collect(run_assist(make_cfg(), hub, "Explain the page.", "claude"))
    assert hub.requests == [False, True]
    assert "screenshot" in out.lower()


async def test_box_pick_attaches_only_the_crop_and_cleans_up(monkeypatch):
    hub = FakeHub({"capture_mode": "picks", "screenshot_b64": "Y3JvcA==",
                   "picks": [{"kind": "box", "text": ""}]})
    cfg = make_cfg()
    cfg.agents["codex"] = AgentConfig(command=["codex"], image_flag="-i")
    paths = []

    async def fake_agent(agent, prompt, timeout, image_path=None, model=None):
        assert image_path is not None
        paths.append(Path(image_path))
        assert paths[0].read_bytes() == b"crop"
        yield "chart"

    monkeypatch.setattr(assist_mod, "run_agent", fake_agent)
    assert await collect(run_assist(cfg, hub, "Explain", "codex")) == "chart"
    assert hub.requests == [False]
    assert not paths[0].exists()


async def test_unknown_agent_raises():
    hub = FakeHub({"url": "u", "visible_text": "x", "capture_mode": "text"})
    with pytest.raises(ValueError, match="unknown agent"):
        await collect(run_assist(make_cfg(), hub, "Explain.", "gemini"))


async def test_user_contexts_reach_prompt():
    hub = FakeHub({"url": "u", "title": "t", "visible_text": "page body",
                   "capture_mode": "text"})
    out = await collect(run_assist(
        make_cfg(), hub, "Fit check.", "claude",
        user_contexts=[("resume.md", "Sample resume text")]))
    assert '<user_context name="resume.md">' in out
    assert "Sample resume text" in out


def test_redact_context_covers_picks():
    ctx = {"picks": [{"kind": "element", "label": "l",
                      "text": "key sk-abc123def456ghi789jkl012",
                      "html": "<b>AKIAIOSFODNN7EXAMPLE</b>"}]}
    out = redact_context(ctx)
    assert "sk-abc123def456ghi789jkl012" not in out["picks"][0]["text"]
    assert "AKIAIOSFODNN7EXAMPLE" not in out["picks"][0]["html"]
    assert "[REDACTED:openai_key]" in out["picks"][0]["text"]


async def test_no_screenshot_fallback_when_picks_present():
    hub = FakeHub({"url": "https://u.test/", "title": "t", "visible_text": "",
                   "capture_mode": "picks",
                   "picks": [{"kind": "element", "label": "l", "text": "picked"}]})
    out = await collect(run_assist(make_cfg(), hub, "Explain.", "claude"))
    assert hub.requests == [False]   # exactly one capture, no screenshot retry
    assert "picked" in out


def test_redact_context_tolerates_malformed_picks():
    ctx = {"picks": ["not-a-dict", {"text": 123, "html": None},
                     {"kind": "element", "text": "ok sk-abc123def456ghi789jkl012"}]}
    out = redact_context(ctx)
    assert len(out["picks"]) == 2                      # non-dict dropped
    assert out["picks"][0]["text"] == 123              # non-string untouched
    assert "[REDACTED:openai_key]" in out["picks"][1]["text"]


def _model_agent():
    return AgentConfig(command=["c"], model_flag="--model",
                       models=["fable", "haiku"])


def test_resolve_model_valid():
    assert resolve_model(_model_agent(), "fable") == "fable"


def test_resolve_model_default_and_none():
    assert resolve_model(_model_agent(), None) is None
    assert resolve_model(_model_agent(), "default") is None
    assert resolve_model(_model_agent(), "") is None


def test_resolve_model_unknown_raises():
    with pytest.raises(ValueError, match="unknown model"):
        resolve_model(_model_agent(), "gpt-9")


def test_resolve_model_not_configured_raises():
    bare = AgentConfig(command=["c"])
    with pytest.raises(ValueError, match="unknown model"):
        resolve_model(bare, "fable")


async def test_run_assist_chat_turn_passes_model_and_history(monkeypatch):
    captured = {}

    async def fake_run_agent(agent, prompt, timeout, image_path=None, model=None):
        captured["prompt"] = prompt
        captured["model"] = model
        captured["timeout"] = timeout
        captured["image_path"] = image_path
        yield "ok"

    monkeypatch.setattr(assist_mod, "run_agent", fake_run_agent)

    cfg = make_cfg()
    cfg.agents["claude"].models = ["fable", "haiku"]
    hub = FakeHub({"url": "u", "title": "t", "visible_text": "page body",
                   "capture_mode": "text"})
    out = await collect(run_assist(
        cfg, hub, CHAT_INSTRUCTION, "claude", model="fable",
        history=[{"role": "user", "text": "q"}],
        chat_message="follow up"))

    assert out == "ok"
    assert captured["model"] == "fable"
    assert "<conversation_history" in captured["prompt"]
    assert "User's latest message: follow up" in captured["prompt"]


async def test_run_assist_redacts_history_before_prompt(monkeypatch):
    captured = {}

    async def fake_run_agent(agent, prompt, timeout, image_path=None, model=None):
        captured["prompt"] = prompt
        yield "ok"

    monkeypatch.setattr(assist_mod, "run_agent", fake_run_agent)

    hub = FakeHub({"url": "u", "title": "t", "visible_text": "page body",
                   "capture_mode": "text"})
    await collect(run_assist(
        make_cfg(), hub, CHAT_INSTRUCTION, "claude",
        chat_message="check 4111 1111 1111 1111",
        history=[{"role": "assistant",
                  "text": "key sk-abc123def456ghi789jkl012mno345"}]))

    assert "sk-abc123def456ghi789jkl012mno345" not in captured["prompt"]
    assert "4111 1111" not in captured["prompt"]
    assert "[REDACTED:card_number]" in captured["prompt"]
    assert "[REDACTED:openai_key]" in captured["prompt"]
