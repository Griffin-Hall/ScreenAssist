"""Native capture and continuity tests use synthetic pixels only."""
import base64
import io

from PIL import Image
from screen_assist.native_context import Session


def frame(color):
    return Image.new("RGB", (320, 180), color)


def test_region_or_screen_session_is_bounded_and_keeps_the_task():
    s = Session()
    s.observe(frame("red"), 0)
    s.observe(frame("red"), 2)
    assert len(s.samples) == 1
    first = s.question("Track the changes", "codex", "", 2)
    s.remember(first["message"], "Started red")
    s.observe(frame("lime"), 4)
    s.observe(frame("blue"), 6)
    turn = s.question("What changed?", "codex", "vision", 7)
    assert turn["first_question"] == first["message"]
    assert turn["history"][-1]["text"] == "Started red"
    sheet = Image.open(io.BytesIO(base64.b64decode(turn["screenshot_b64"])))
    assert sheet.getpixel((960, 580))[2] > 240
    assert sheet.getpixel((320, 1290))[0] > 240
    assert sheet.getpixel((960, 1290))[1] > 240
    for i in range(8, 70):
        s.observe(frame("white" if i % 2 else "black"), i)
        s.remember(str(i), "next")
    assert len(s.samples) == 6
    assert s.samples[0][0] == 0
    assert 6 in [t for t, image in s.samples]
    assert len(s.history) == 10
    assert s.first == "Track the changes"
    s.clear()
    assert not s.samples and not s.history and not s.first
    assert s.current is None and s.previous is None and s.anchor is None


def test_text_question_never_requires_a_capture():
    s = Session()
    turn = s.question("Hi", "claude", "", 0)
    assert not turn.get("screenshot_b64")
    s.remember("Hi", "Hello")
    s.observe(frame("red"), 1)
    assert s.question("Now?", "claude", "", 2)["history"][-1]["text"] == "Hello"
