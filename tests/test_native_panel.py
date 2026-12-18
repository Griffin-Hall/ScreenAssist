"""Offscreen Qt integration. No actual monitor, browser, agent or account."""
import asyncio
import base64
import io
import time

import pytest
from PIL import Image
from PyQt6.QtCore import Qt, QSettings
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from screen_assist import native
from screen_assist.config import AgentConfig, Config, DEFAULT_VAULT_DIR


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication(["test", "-platform", "offscreen"])


@pytest.fixture
def panel(app, tmp_path):
    cfg = Config(port=0, text_cap=8000, timeout_seconds=5, vault_save_dir=DEFAULT_VAULT_DIR,
                 agents={"fake": AgentConfig(command=["unused"], image_flag="-i")})
    p = native.Panel(cfg, None, QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
    p.show()
    yield p
    p.close()


def until(test):
    end = time.monotonic() + 4
    while not test() and time.monotonic() < end:
        QTest.qWait(30)
    assert test()


def test_desktop_vision_choices_from_legacy_config(app, tmp_path):
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('[agents.claude]\ncommand=["claude", "-p"]\n'
                        '[agents.codex]\ncommand=["codex", "exec"]\nimage_flag="-i"\n'
                        '[agents.hermes]\ncommand=["hermes"]\n')
    panel = native.Panel(native.load_config(cfg_path), None,
                         QSettings(str(tmp_path / "panel.ini"), QSettings.Format.IniFormat))
    try:
        assert [panel.agent.itemText(i) for i in range(panel.agent.count())] == [
            "Claude · Vision", "Codex · Vision"]
        assert panel.agent.currentData() == "claude"
        panel.agent.setCurrentIndex(1)
        assert panel.agent.currentData() == "codex"
    finally:
        panel.close()


def test_compact_panel_preserves_capture_and_chat_access(panel, app):
    assert panel.width() <= 390 and panel.height() <= 470
    assert panel.empty.isVisible() and not panel.end.isVisible()
    for width, height in [(344, 320), (434, 548)]:
        panel.resize(width, height)
        app.processEvents()
        assert panel.width() == width and panel.height() == height
        assert panel.input.width() > 200
        for control in (panel.pin, panel.shortcuts, panel.region, panel.display,
                        panel.window_btn, panel.agent, panel.model, panel.input, panel.send):
            assert control.isVisible() and min(control.width(), control.height()) >= 24
            assert control.accessibleName()
        panel.write("A real conversation")
        app.processEvents()
        assert panel.log.isVisible() and not panel.empty.isVisible()
        assert panel.log.height() >= height - 200
        panel.reset()
        app.processEvents()
        assert panel.empty.isVisible()


def test_bold_in_streamed_answer_leaves_user_text_and_history_intact(panel, monkeypatch):
    async def agent(*args, **kwargs):
        yield "Try *"
        yield "*WORD** and **two "
        yield "words**.\nKeep `**literal**` and <tag> *unfinished"

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    panel.input.setText("Show **example**")
    panel.send.click()
    until(lambda: panel.reply is None)
    doc = panel.log.document()
    assert "Show **example**" in doc.toPlainText()
    assert "Try WORD and two words.\nKeep `**literal**` and <tag> *unfinished" in doc.toPlainText()
    assert doc.find("WORD").charFormat().fontWeight() >= 700
    assert doc.find("two words").charFormat().fontWeight() >= 700
    assert doc.find("and").charFormat().fontWeight() == 400
    assert "**WORD**" in panel.session.history[-1]["text"]


def test_long_replies_open_at_the_answer_and_keep_manual_scroll(panel, monkeypatch):
    resume = False

    async def agent(*args, **kwargs):
        yield "Start here\n" + "More detail\n" * 40
        while not resume:
            await asyncio.sleep(0.01)
        yield "Last line"

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    bar = panel.log.verticalScrollBar()
    for question in ("First?", "Second?"):
        panel.input.setText(question)
        panel.send.click()
        until(lambda: panel.log.toPlainText().endswith("More detail\n"))
        doc = panel.log.document()
        first = doc.find("Start here", doc.find(question))
        assert panel.log.viewport().rect().contains(panel.log.cursorRect(first))
        position = bar.maximum() // 2
        bar.setValue(position)
        resume = True
        until(lambda: panel.reply is None)
        assert bar.value() == position
        assert panel.session.history[-1]["text"].endswith("Last line")
        resume = False


def test_no_default_keys_and_custom_binding_is_optional(panel, monkeypatch):
    calls = []
    def bind(keys, assignments):
        calls.append(assignments)
        keys.changed([("region", {"trigger_description": "Ctrl+Shift+8"})])

    monkeypatch.setattr(native.Shortcuts, "bind", bind)
    panel.bind()
    assert panel.keys is None and not calls
    dialog = native.ShortcutDialog(panel, {})
    assert all(e.keySequence().isEmpty() for e in dialog.edits.values())
    dialog.edits["region"].setKeySequence(QKeySequence("Ctrl+Shift+8"))
    dialog.accept()
    panel.bind(dialog.assignments)
    assert calls == [{"region": "CTRL+SHIFT+8"}]
    saved = QSettings(panel.settings.fileName(), QSettings.Format.IniFormat)
    restored = native.Panel(panel.cfg, None, saved)
    assert calls[-1] == calls[0] and len(calls) == 2
    restored.bind({})
    restored.close()
    disabled = native.Panel(panel.cfg, None, saved)
    assert disabled.keys is None and len(calls) == 2
    disabled.close()


def test_standalone_share_context_stop_and_shortcuts(panel, monkeypatch):
    seen = []

    async def agent(cfg, prompt, timeout, image_path, model):
        seen.append((Image.open(image_path).getpixel((960, 580)), prompt))
        yield "previous answer"

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    sources = []

    def start(self, types):
        sources.append(types)
        self.play("videotestsrc pattern=red is-live=true ! video/x-raw,width=321,height=181,framerate=5/1")
        self.ready("Window")

    monkeypatch.setattr(native.ScreenCast, "start", start)
    assert panel.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    panel.pin.click()
    assert not panel.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    panel.window_btn.click()
    until(lambda: panel.session.current is not None)
    assert panel.end.isVisible() and panel.end.text() == "Stop sharing"
    assert not panel.tools.isVisible() and "live" in panel.state.text()
    panel.input.setText("What color?")
    panel.send.click()
    until(lambda: panel.reply is None)
    assert seen[0][0][0] > 230
    panel.shortcut("panel")
    assert not panel.isVisible()
    panel.shortcut("panel")
    assert panel.isVisible()
    panel.input.setText("What did I ask?")
    panel.send.click()
    until(lambda: panel.reply is None)
    assert "What color?" in seen[-1][1] and "previous answer" in seen[-1][1]
    panel.shortcut("stop")
    assert panel.cast is None and not panel.poll.isActive()
    assert panel.tools.isVisible() and not panel.end.isVisible()
    assert not panel.session.samples and not panel.session.history
    assert panel.log.document().isEmpty()
    panel.display.click()
    panel.end.click()
    panel.shortcut("share")
    assert sources == [2, 1, 3]


def test_screenshot_uses_release_selector_and_forgets_temp_file(panel, monkeypatch):
    files = []

    def synthetic(self, process, args):
        assert process == "spectacle"
        assert all(arg in args for arg in ("-k", "-r", "-b", "-n"))
        assert panel.isHidden()
        path = native.Path(args[args.index("-o") + 1])
        files.append(path)
        Image.new("RGB", (120, 100), "lime").save(path)
        self.finished.emit(0, native.QProcess.ExitStatus.NormalExit)

    monkeypatch.setattr(native.QProcess, "start", synthetic)
    panel.shortcut("region")
    assert not files[0].exists()
    assert panel.isVisible() and panel.session.current.size == (120, 100)
    panel.end.click()
    assert panel.session.current is None


def test_stop_cancels_pending_reply(panel, monkeypatch):
    async def slow(*args, **kwargs):
        yield "partial"
        await asyncio.sleep(30)
        yield "stale"

    monkeypatch.setattr(native.desktop, "run_agent", slow)
    panel.input.setText("Hello")
    panel.send.click()
    until(lambda: "partial" in panel.log.toPlainText())
    panel.end.click()
    until(lambda: not panel.workers)
    assert panel.log.document().isEmpty() and not panel.session.history


def _two_agent_panel(tmp_path):
    cfg = Config(port=0, text_cap=8000, timeout_seconds=5, vault_save_dir=DEFAULT_VAULT_DIR,
                 agents={"claude": AgentConfig(command=["claude", "-p"]),
                         "codex": AgentConfig(command=["codex", "exec"], image_flag="-i")})
    p = native.Panel(cfg, None, QSettings(str(tmp_path / "two.ini"), QSettings.Format.IniFormat))
    p.show()
    p.agent.setCurrentIndex(p.agent.findData("codex"))
    return p


def test_codex_usage_limit_falls_back_to_claude(app, tmp_path, monkeypatch):
    calls = []

    async def agent(a, prompt, **kwargs):
        calls.append(a.command[0])
        if a.command[0] == "codex":
            raise native.desktop.AgentError(
                "agent exited with code 1: warning: x\nERROR: You've hit your usage limit.")
        yield "Claude answer"

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    panel = _two_agent_panel(tmp_path)
    try:
        panel.input.setText("What is this?")
        panel.send.click()
        until(lambda: panel.reply is None)
        text = panel.log.document().toPlainText()
        assert calls == ["codex", "claude"]
        assert "usage limit" in text and "Claude" in text
        assert "Claude answer" in text
        assert panel.session.history[-1]["text"] == "Claude answer"
    finally:
        panel.close()


def test_other_agent_errors_show_the_cli_message_without_fallback(app, tmp_path, monkeypatch):
    calls = []

    async def agent(a, prompt, **kwargs):
        calls.append(a.command[0])
        raise native.desktop.AgentError("agent exited with code 2: ERROR: model not found")
        yield

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    panel = _two_agent_panel(tmp_path)
    try:
        panel.input.setText("What is this?")
        panel.send.click()
        until(lambda: panel.reply is None)
        assert calls == ["codex"]
        assert "model not found" in panel.log.document().toPlainText()
    finally:
        panel.close()


def _vault_panel(tmp_path, save_dir):
    cfg = Config(port=0, text_cap=8000, timeout_seconds=5, vault_save_dir=str(save_dir),
                 agents={"fake": AgentConfig(command=["unused"], image_flag="-i")})
    p = native.Panel(cfg, None, QSettings(str(tmp_path / "v.ini"), QSettings.Format.IniFormat))
    p.show()
    return p


def _ask(panel, text="What is this?"):
    panel.input.setText(text)
    panel.send.click()
    until(lambda: panel.reply is None)


def test_save_disabled_until_answer(app, tmp_path):
    panel = _vault_panel(tmp_path, tmp_path / "SA")
    try:
        assert not panel.save_btn.isEnabled()
    finally:
        panel.close()


def test_save_last_writes_question_context_answer(app, tmp_path, monkeypatch):
    async def agent(*args, **kwargs):
        yield "An answer"

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    panel = _vault_panel(tmp_path, tmp_path / "SA")
    try:
        _ask(panel)
        assert panel.save_btn.isEnabled()
        panel.save_btn.click()
        [note] = (tmp_path / "SA").glob("*.md")
        text = note.read_text()
        assert "· What is this?" in text
        assert "**Context:** Desktop · no capture · fake/default" in text
        assert "An answer" in text
        assert panel.save_btn.text() == "✓"
    finally:
        panel.close()


def test_failed_answer_keeps_save_disabled(app, tmp_path, monkeypatch):
    async def agent(*args, **kwargs):
        raise native.desktop.AgentError("ERROR: x")
        yield

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    panel = _vault_panel(tmp_path, tmp_path / "SA")
    try:
        _ask(panel)
        assert not panel.save_btn.isEnabled()
    finally:
        panel.close()


def test_save_unreachable_vault_shows_warning(app, tmp_path, monkeypatch):
    async def agent(*args, **kwargs):
        yield "An answer"

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    panel = _vault_panel(tmp_path, tmp_path / "gone" / "SA")
    try:
        _ask(panel)
        panel.save_btn.click()
        assert panel.save_btn.text() == "⚠"
        assert "vault not reachable" in panel.save_btn.toolTip()
    finally:
        panel.close()


def test_failure_after_success_disables_save(app, tmp_path, monkeypatch):
    replies = iter(["ok", None])

    async def agent(*args, **kwargs):
        if next(replies) is None:
            raise native.desktop.AgentError("ERROR: x")
        yield "First answer"

    monkeypatch.setattr(native.desktop, "run_agent", agent)
    panel = _vault_panel(tmp_path, tmp_path / "SA")
    try:
        _ask(panel, "One?")
        assert panel.save_btn.isEnabled()
        _ask(panel, "Two?")
        assert not panel.save_btn.isEnabled()
    finally:
        panel.close()
