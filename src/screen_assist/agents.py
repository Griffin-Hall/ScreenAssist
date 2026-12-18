"""Spawn agent CLIs headlessly and stream their stdout."""
import asyncio
import contextlib
import json
import os
import signal
import time
from collections.abc import AsyncIterator
from pathlib import Path

from screen_assist.config import AgentConfig

_STDERR_TAIL = 2000


def build_command(
    agent: AgentConfig,
    prompt: str | None,
    image_path: str | None = None,
    model: str | None = None,
) -> list[str]:
    cmd = list(agent.command)
    if image_path and agent.image_flag:
        cmd += [agent.image_flag, image_path]
    if model and agent.model_flag:
        cmd += [agent.model_flag, model]
    if prompt is not None:
        cmd.append(prompt)
    return cmd


# Keep the user's personal agent setup (CLAUDE.md, hooks, plugins, skills,
# memories) out of Screen Assist calls: faster startup, no private context
# sent with screenshots, and no shell for Codex to read files with.
CLAUDE_ISOLATION = ["--setting-sources", ""]
CODEX_ISOLATION = [
    "--ignore-user-config", "--ephemeral",
    "-c", "skills.include_instructions=false",
    *[arg for f in ("shell_tool", "unified_exec", "plugins", "apps", "memories",
                    "browser_use", "computer_use", "image_generation", "hooks")
      for arg in ("--disable", f)],
]


def isolate(agent: AgentConfig, cmd: list[str]) -> list[str]:
    """Insert isolation flags right after the configured base command."""
    base = agent.command
    name = Path(base[0]).name if base else ""
    if name == "claude" and "--setting-sources" not in base:
        extra = CLAUDE_ISOLATION
    elif name == "codex" and "exec" in base:
        extra = CODEX_ISOLATION
    else:
        return cmd
    n = len(base)
    return cmd[:n] + extra + cmd[n:]


class AgentError(Exception):
    pass


_LIMIT_MARKERS = ("usage limit", "rate limit", "quota", "429")


def is_usage_limit(exc: Exception) -> bool:
    return any(m in str(exc).lower() for m in _LIMIT_MARKERS)


def short_error(exc: Exception) -> str:
    """The CLI's own ERROR line if present, else the last line; capped."""
    lines = [ln.strip() for ln in str(exc).splitlines() if ln.strip()]
    errors = [ln for ln in lines if "error" in ln.lower()]
    return ((errors or lines or ["Agent failed"])[-1])[:200]


def _claude_payload(prompt: str, image_b64: str) -> bytes:
    blocks = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": image_b64}},
        {"type": "text", "text": prompt},
    ]
    message = {"type": "user", "message": {"role": "user", "content": blocks}}
    return (json.dumps(message) + "\n").encode()


async def _send_input(stream: asyncio.StreamWriter, data: bytes):
    try:
        stream.write(data)
        await stream.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass  # Process exit and the required result event are checked below.
    finally:
        stream.close()


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    # Spawned with start_new_session=True, so the pgid reaches shell-spawned
    # descendants that a plain proc.kill() would leave holding the pipes.
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        if proc.returncode is None:
            proc.kill()


async def run_agent(
    agent: AgentConfig,
    prompt: str,
    timeout: float,
    image_path: str | None = None,
    model: str | None = None,
    image_b64: str | None = None,
) -> AsyncIterator[str]:
    payload = None
    if image_b64:
        if not agent.claude_stdin:
            raise AgentError("This agent does not support inline images")
        cmd = build_command(agent, None, model=model)
        cmd += ["--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--include-partial-messages", "--no-session-persistence",
                "--disable-slash-commands"]
        payload = _claude_payload(prompt, image_b64)
    else:
        cmd = build_command(agent, prompt, image_path=image_path, model=model)
    cmd = isolate(agent, cmd)

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.PIPE if payload else asyncio.subprocess.DEVNULL,
            start_new_session=True,
            limit=2**20,
        )
    except OSError as e:
        raise AgentError(f"failed to spawn agent: {e}") from e

    stderr_tail = bytearray()

    async def _drain_stderr() -> None:
        # Keep the pipe empty so a chatty child can never block on stderr;
        # retain only the tail for error messages.
        while True:
            chunk = await proc.stderr.read(8192)
            if not chunk:
                return
            if not payload:
                stderr_tail.extend(chunk)
                del stderr_tail[:-_STDERR_TAIL]

    drain_task = asyncio.create_task(_drain_stderr())
    tasks = [drain_task]
    if payload:
        tasks.append(asyncio.create_task(_send_input(proc.stdin, payload)))
    streamed = completed = False
    deadline = time.monotonic() + timeout
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AgentError(f"agent timed out after {timeout}s")
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), remaining)
            except asyncio.TimeoutError:
                raise AgentError(f"agent timed out after {timeout}s") from None
            except ValueError as e:
                raise AgentError(f"agent output line too long: {e}") from None
            if not line:
                break
            if not payload:
                yield line.decode(errors="replace")
                continue

            # Only render text deltas. Verbose CLI events also include metadata,
            # full assistant messages and the final answer a second time.
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                raise AgentError("Invalid Claude response") from None
            if event.get("type") == "stream_event":
                delta = event.get("event", {}).get("delta", {})
                if delta.get("type") == "text_delta" and delta.get("text"):
                    streamed = True
                    yield delta["text"]
            elif event.get("type") == "result":
                if event.get("is_error") or event.get("subtype", "success") != "success":
                    raise AgentError("Claude could not analyze the image. Check model and login.")
                completed = True
                if not streamed and event.get("result"):
                    yield event["result"]

        try:
            await asyncio.wait_for(
                proc.wait(), max(deadline - time.monotonic(), 0) + 1.0
            )
        except asyncio.TimeoutError:
            raise AgentError(f"agent timed out after {timeout}s") from None
        if payload and (proc.returncode != 0 or not completed):
            raise AgentError("Claude image request ended without a successful result")
        if proc.returncode != 0:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(drain_task), 2)
            stderr = stderr_tail.decode(errors="replace").strip()
            raise AgentError(
                f"agent exited with code {proc.returncode}: {short_error(stderr)}"
            )
    finally:
        if proc.returncode is None:
            _kill_group(proc)
            await proc.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
