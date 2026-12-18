import time

import pytest
from screen_assist.agents import AgentError, run_agent
from screen_assist.config import AgentConfig


async def collect(gen):
    return "".join([chunk async for chunk in gen])


async def test_streams_stdout_and_appends_prompt_as_arg():
    agent = AgentConfig(command=["bash", "-c", 'echo "got: $1"', "argv0"])
    out = await collect(run_agent(agent, "hello world", timeout=10))
    assert "got: hello world" in out


async def test_multiline_output_streams_in_order():
    agent = AgentConfig(command=["bash", "-c", "echo one; echo two; true", "argv0"])
    out = await collect(run_agent(agent, "x", timeout=10))
    assert out.index("one") < out.index("two")


async def test_nonzero_exit_raises_with_stderr():
    agent = AgentConfig(command=["bash", "-c", "echo boom >&2; exit 3", "argv0"])
    with pytest.raises(AgentError, match="boom"):
        await collect(run_agent(agent, "x", timeout=10))


async def test_timeout_kills_and_raises():
    agent = AgentConfig(command=["bash", "-c", "sleep 30", "argv0"])
    with pytest.raises(AgentError, match="timed out"):
        await collect(run_agent(agent, "x", timeout=0.5))


async def test_stdout_eof_but_process_hangs_raises_agent_error():
    # child closes stdout, keeps running: must be AgentError, not TimeoutError
    agent = AgentConfig(command=["bash", "-c", "exec 1>&-; sleep 30", "argv0"])
    start = time.monotonic()
    with pytest.raises(AgentError, match="timed out"):
        await collect(run_agent(agent, "x", timeout=0.5))
    assert time.monotonic() - start < 3


async def test_spawn_failure_raises_agent_error():
    agent = AgentConfig(command=["/nonexistent/binary-xyz"])
    with pytest.raises(AgentError, match="failed to spawn"):
        await collect(run_agent(agent, "x", timeout=10))


async def test_stderr_flood_does_not_defeat_timeout():
    # >64KB to stderr must not stall the reader loop past the deadline
    agent = AgentConfig(
        command=["bash", "-c", "yes error | head -c 5000000 >&2; sleep 30", "argv0"]
    )
    start = time.monotonic()
    with pytest.raises(AgentError, match="timed out"):
        await collect(run_agent(agent, "x", timeout=1))
    assert time.monotonic() - start < 8


async def test_image_flag_inserted_before_prompt():
    agent = AgentConfig(
        command=["bash", "-c", 'echo "args: $*"', "argv0"], image_flag="-i"
    )
    out = await collect(run_agent(agent, "p", timeout=10, image_path="/tmp/x.jpg"))
    assert "-i /tmp/x.jpg p" in out


from screen_assist.agents import build_command


def _agent(**kw):
    return AgentConfig(command=["claude", "-p"], **kw)


def test_build_command_no_model_is_unchanged():
    assert build_command(_agent(), "hi") == ["claude", "-p", "hi"]


def test_build_command_inserts_model_flag():
    a = _agent(model_flag="--model", models=["fable"])
    assert build_command(a, "hi", model="fable") == \
        ["claude", "-p", "--model", "fable", "hi"]


def test_build_command_model_without_flag_is_ignored():
    # agent has no model_flag configured: model silently dropped
    assert build_command(_agent(), "hi", model="fable") == ["claude", "-p", "hi"]


def test_build_command_image_and_model_order():
    a = AgentConfig(command=["codex", "exec"], image_flag="-i",
                    model_flag="-m", models=["o4"])
    assert build_command(a, "hi", image_path="/tmp/s.jpg", model="o4") == \
        ["codex", "exec", "-i", "/tmp/s.jpg", "-m", "o4", "hi"]


from screen_assist.agents import CODEX_ISOLATION, isolate


def test_isolate_claude_skips_user_settings_hooks_and_claude_md():
    a = AgentConfig(command=["claude", "-p", "--tools", ""])
    cmd = isolate(a, build_command(a, "hi"))
    assert cmd[-1] == "hi"
    i = cmd.index("--setting-sources")
    assert cmd[i + 1] == "" and i < len(cmd) - 1


def test_isolate_keeps_explicit_claude_setting_sources():
    a = AgentConfig(command=["claude", "-p", "--setting-sources", "user"])
    assert isolate(a, build_command(a, "hi")).count("--setting-sources") == 1


def test_isolate_codex_disables_tools_and_user_config_before_prompt():
    a = AgentConfig(command=["/usr/bin/codex", "exec", "--sandbox", "read-only"],
                    image_flag="-i")
    cmd = isolate(a, build_command(a, "hi", image_path="/tmp/s.jpg"))
    assert cmd[-3:] == ["-i", "/tmp/s.jpg", "hi"]
    assert cmd[4:4 + len(CODEX_ISOLATION)] == CODEX_ISOLATION
    for flag in ("--ignore-user-config", "--ephemeral", "shell_tool", "unified_exec"):
        assert flag in cmd


def test_isolate_leaves_other_agents_untouched():
    a = AgentConfig(command=["bash", "-c", "echo"])
    assert isolate(a, build_command(a, "hi")) == ["bash", "-c", "echo", "hi"]


async def test_failure_message_keeps_cli_error_line_not_echoed_prompt():
    script = ('echo "<page_content>secret page text</page_content>" >&2; '
              'echo "warning: noise" >&2; echo "ERROR: model not supported" >&2; exit 1')
    agent = AgentConfig(command=["bash", "-c", script, "argv0"])
    with pytest.raises(AgentError) as info:
        await collect(run_agent(agent, "x", timeout=10))
    assert "model not supported" in str(info.value)
    assert "secret page text" not in str(info.value)
