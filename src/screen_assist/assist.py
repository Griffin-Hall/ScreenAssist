"""The assist pipeline: capture → redact → prompt → agent (streamed)."""
import base64
import os
import tempfile
from collections.abc import AsyncIterator, Sequence
from contextlib import contextmanager

from screen_assist.agents import run_agent
from screen_assist.config import AgentConfig, Config
from screen_assist.hub import ExtensionHub
from screen_assist.prompts import build_prompt
from screen_assist.redact import redact

_TEXT_FIELDS = ("visible_text", "selected_text", "dom_snippet", "title")


def redact_context(context: dict) -> dict:
    out = dict(context)
    for field in _TEXT_FIELDS:
        if out.get(field):
            out[field] = redact(out[field])
    if out.get("picks"):
        out["picks"] = [
            {**p, **{f: redact(p[f]) for f in ("text", "html")
                     if isinstance(p.get(f), str) and p[f]}}
            for p in out["picks"] if isinstance(p, dict)
        ]
    return out


@contextmanager
def _ephemeral_screenshot(context: dict):
    """Write screenshot to a 0600 temp file, always delete it afterward."""
    b64 = context.get("screenshot_b64")
    if not b64:
        yield None
        return
    fd, path = tempfile.mkstemp(suffix=".jpg")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(base64.b64decode(b64))
        yield path
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


@contextmanager
def agent_image(agent: AgentConfig, context: dict):
    """Claude can consume the original JPEG without a temporary file."""
    if agent.claude_stdin and context.get("screenshot_b64"):
        yield {"image_b64": context["screenshot_b64"]}
    else:
        with _ephemeral_screenshot(context if agent.image_flag else {}) as path:
            yield {"image_path": path}


def resolve_model(agent: AgentConfig, model: str | None) -> str | None:
    """Allowlist-check a requested model. None/''/'default' → no flag."""
    if not model or model == "default":
        return None
    if model not in agent.models:
        raise ValueError(f"unknown model: {model}")
    return model


async def run_assist(
    cfg: Config,
    hub: ExtensionHub,
    instruction: str,
    agent_name: str,
    user_contexts: Sequence[tuple[str, str]] = (),
    extra_instructions: str | None = None,
    model: str | None = None,
    history: Sequence[dict] = (),
    chat_message: str | None = None,
) -> AsyncIterator[str]:
    agent = cfg.agents.get(agent_name)
    if agent is None:
        raise ValueError(f"unknown agent: {agent_name}")
    model = resolve_model(agent, model)
    # History is untrusted transcript text: redact secrets here, the same
    # treatment page text gets in redact_context. Fence neutralization
    # happens in build_prompt.
    history = [
        {"role": t.get("role"), "text": redact(t["text"])}
        for t in history
        if isinstance(t, dict) and isinstance(t.get("text"), str)
    ]

    context = await hub.request_capture(include_screenshot=False)
    if (not context.get("picks") and not context.get("visible_text")
            and not context.get("selected_text")):
        context = await hub.request_capture(include_screenshot=True)
        if not context.get("visible_text"):
            context["capture_mode"] = "screenshot_fallback"

    context = redact_context(context)
    prompt = build_prompt(instruction, context, user_contexts,
                          extra_instructions, history=history,
                          chat_message=redact(chat_message) if chat_message else None)

    visual = context.get("capture_mode") in ("screenshot_fallback", "picks")
    with agent_image(agent, context if visual else {}) as image:
        async for chunk in run_agent(
            agent, prompt, timeout=cfg.timeout_seconds, model=model, **image,
        ):
            yield chunk
