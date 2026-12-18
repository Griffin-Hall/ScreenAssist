"""Exercise the Claude Code pipe with a local executable, without network access."""
import base64
import io
import json

import pytest
from PIL import Image

from screen_assist import desktop
from screen_assist.agents import AgentError, run_agent
from screen_assist.assist import run_assist
from screen_assist.config import AgentConfig, load_config
from screen_assist.native_context import Session


@pytest.fixture
def claude(tmp_path):
    binary = tmp_path / "claude"
    binary.write_text("""#!/usr/bin/env python3
import json, sys
from pathlib import Path
out = Path(__file__).parent
(out / 'args').write_text(json.dumps(sys.argv[1:]))
(out / 'input').write_text(sys.stdin.read())
if (out / 'fail').exists():
    print(json.dumps(dict(type='result', is_error=True, result='private diagnostic')))
    sys.exit(1)
print(json.dumps(dict(type='system', subtype='init', data='internal metadata')))
for text in ('green', ' circle'):
    print(json.dumps(dict(type='stream_event', event=dict(type='content_block_delta',
          delta=dict(type='text_delta', text=text)))))
print(json.dumps(dict(type='assistant', message=dict(content=[]))))
print(json.dumps(dict(type='result', is_error=False, result='green circle')))
""")
    binary.chmod(0o700)
    return AgentConfig(command=[str(binary), "-p", "--tools", "", "--strict-mcp-config"],
                       model_flag="--model", models=["sonnet"])


async def test_native_timeline_uses_pixels_and_streams_only_answer(claude, tmp_path, monkeypatch):
    async def no_ocr(*_):
        pytest.fail("Claude must receive pixels, not OCR")
    monkeypatch.setattr(desktop, "_ocr", no_ocr)
    session = Session()
    session.observe(Image.new("RGB", (300, 150), "red"), 0)
    session.observe(Image.new("RGB", (300, 150), "lime"), 5)
    turn = session.question("Which shape?", "claude", "sonnet", 6)
    assert [p async for p in desktop.answer(claude, 5, turn)] == ["green", " circle"]
    args = json.loads((tmp_path / "args").read_text())
    assert args[args.index("--model") + 1] == "sonnet"
    assert args[args.index("--tools") + 1] == ""
    assert "--no-session-persistence" in args and "--strict-mcp-config" in args
    assert args[args.index("--input-format") + 1] == "stream-json"
    assert "Which shape?" not in str(args) and turn["screenshot_b64"] not in str(args)
    msg = json.loads((tmp_path / "input").read_text())
    assert msg["type"] == "user" and msg["message"]["role"] == "user"
    blocks = {b["type"]: b for b in msg["message"]["content"]}
    assert "Which shape?" in blocks["text"]["text"]
    source = blocks["image"]["source"]
    assert source["type"] == "base64" and source["media_type"] == "image/jpeg"
    with Image.open(io.BytesIO(base64.b64decode(source["data"]))) as img:
        assert img.getpixel((960, 550))[1] > 240
        assert img.getpixel((320, 1290))[0] > 240


@pytest.mark.parametrize("mode", ["picks", "screenshot_fallback"])
async def test_browser_sends_real_crop_or_fallback(claude, tmp_path, mode):
    cfg = load_config(tmp_path / "config.toml")
    cfg.agents["claude"] = claude
    buf = io.BytesIO()
    Image.new("RGB", (150, 90), "orange").save(buf, "JPEG")
    jpeg = base64.b64encode(buf.getvalue()).decode()

    class Hub:
        async def request_capture(self, include_screenshot):
            return {"capture_mode": mode, "screenshot_b64": jpeg,
                    "picks": [{"kind": "box", "text": ""}] if mode == "picks" else []}

    result = [p async for p in run_assist(cfg, Hub(), "Describe it", "claude")]
    assert "".join(result) == "green circle"
    msg = json.loads((tmp_path / "input").read_text())
    assert any(b.get("source", {}).get("data") == jpeg for b in msg["message"]["content"])


async def test_claude_failure_does_not_expose_diagnostics(claude, tmp_path):
    (tmp_path / "fail").touch()
    with pytest.raises(AgentError, match="Claude") as error:
        _ = [s async for s in run_agent(claude, "test", 5, image_b64="YQ==")]
    assert "private diagnostic" not in str(error.value)
