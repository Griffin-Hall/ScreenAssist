"""Standalone Linux panel. No tab bridge, HTTP server or browser required."""
import asyncio
import re
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image
from PyQt6.QtCore import QEvent, QProcess, QSettings, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QStackedLayout,
    QKeySequenceEdit, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

from screen_assist import desktop, vault
from screen_assist.config import load_config
from screen_assist.native_context import Session, _clock
from screen_assist.native_portal import (
    APP_ID, SHORTCUTS, Gio, GLib, ScreenCast, Shortcuts, portal_bus,
)
from screen_assist.native_style import (
    ACCENT, BASE, DANGER, MUTED, STYLE, TEXT, Selector, empty_art, icon,
)


class Reply(QThread):
    chunk = pyqtSignal(str)
    error = pyqtSignal(str)
    notice = pyqtSignal(str)

    def __init__(self, cfg, turn):
        super().__init__()
        self.cfg, self.turn = cfg, turn
        self.loop = self.task = None
        self.emitted = False
        self.agent_used, self.model_used = turn.get("agent"), turn.get("model")

    async def answer(self):
        agent = self.cfg.agents[self.turn["agent"]]
        async for part in desktop.answer(agent, self.cfg.timeout_seconds, self.turn,
                                         text_only="screenshot_b64" not in self.turn):
            self.emitted = True
            self.chunk.emit(part)

    async def stream(self):
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        if self.isInterruptionRequested():
            return
        try:
            await self.answer()
        except desktop.AgentError as exc:
            # One subscription running out should not leave the panel mute.
            name = self.turn["agent"]
            if (self.emitted or name == "claude" or "claude" not in self.cfg.agents
                    or not desktop.is_usage_limit(exc)):
                raise
            self.notice.emit(f"{name.capitalize()} hit its usage limit. Answering with Claude.\n")
            self.turn["agent"], self.turn["model"] = "claude", None
            self.agent_used, self.model_used = "claude", None
            await self.answer()

    def run(self):
        try:
            asyncio.run(self.stream())
        except asyncio.CancelledError:
            pass
        except ValueError as exc:
            self.error.emit(str(exc))
        except desktop.AgentError as exc:
            self.error.emit(desktop.short_error(exc))
        except Exception:
            self.error.emit("Agent failed. Check the selected CLI and its sign-in.")
        finally:
            self.turn.clear()

    def cancel(self):
        self.requestInterruption()
        if self.task and self.loop and not self.loop.is_closed():
            try:
                self.loop.call_soon_threadsafe(self.task.cancel)
            except RuntimeError:
                pass  # Loop finished between the check and scheduling.


def portal_trigger(sequence):
    """Convert a Qt portable chord to the XDG modifier and keysym names."""
    *modifiers, key = sequence.split("+")
    aliases = {"Space": "space", "Esc": "Escape", "Del": "Delete", "Ins": "Insert",
               "PgUp": "Page_Up", "PgDown": "Page_Down", "Backspace": "BackSpace",
               "Enter": "KP_Enter", "CapsLock": "Caps_Lock", "ScrollLock": "Scroll_Lock"}
    if not key.isascii() or not key.isalnum() or "Num" in modifiers:
        raise ValueError("Use a letter, number, function key or navigation key.")
    key = aliases.get(key, key.lower() if len(key) == 1 else key)
    return "+".join(["LOGO" if m == "Meta" else m.upper() for m in modifiers] + [key])


class ShortcutDialog(QDialog):
    def __init__(self, parent, assignments):
        super().__init__(parent)
        self.setWindowTitle("Screen Assist Settings")
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(QLabel("<b>Global shortcuts</b>"))
        layout.addWidget(QLabel("Click a field and press a key combination.\nLeave it blank to keep the action unassigned."))
        form = QFormLayout()
        layout.addLayout(form)
        self.edits = {}
        for key, label in SHORTCUTS.items():
            edit = QKeySequenceEdit()
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            edit.setKeySequence(QKeySequence(assignments.get(key, "")))
            edit.setMinimumWidth(170)
            edit.setAccessibleName(label)
            self.edits[key] = edit
            form.addRow(label, edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        clear = buttons.addButton("Clear all", QDialogButtonBox.ButtonRole.ResetRole)
        for edit in self.edits.values():
            clear.clicked.connect(edit.clear)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        self.assignments = {key: edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
                            for key, edit in self.edits.items() if not edit.keySequence().isEmpty()}
        try:
            triggers = [portal_trigger(s) for s in self.assignments.values()]
            if len(set(triggers)) != len(triggers):
                raise ValueError("Choose a different key combination for each action.")
        except ValueError as exc:
            QMessageBox.warning(self, "Shortcut unavailable", str(exc))
            return
        super().accept()


class Panel(QWidget):
    live_changed = pyqtSignal(bool)

    def __init__(self, cfg, bus, settings=None):
        super().__init__()
        self.cfg, self.bus = cfg, bus
        self.session = Session()
        self.started = time.monotonic()
        self.cast = self.shot = self.reply = self.keys = None
        self.workers = set()
        self.source = ""
        self.settings = settings or QSettings("screen-assist", "panel")
        self.assignments = self.settings.value("shortcuts", {}) or {}
        self.setWindowTitle("Screen Assist")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setObjectName("panel")
        self.setMinimumSize(344, 320)
        self.resize(384, 460)
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 12)
        layout.setSpacing(0)

        def row(name, margins, gap=4):
            widget = QWidget(objectName=name)
            box = QHBoxLayout(widget)
            box.setContentsMargins(*margins)
            box.setSpacing(gap)
            layout.addWidget(widget)
            return box

        def button(box, name, action, tip, symbol="", *, compact=False):
            b = QPushButton("" if compact else name)
            b.setAccessibleName(name)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(30)
            if compact:
                b.setFixedSize(30, 30)
            if symbol:
                b.setIcon(icon(symbol))
                b.setIconSize(QSize(16, 16))
            b.clicked.connect(action)
            box.addWidget(b)
            return b

        top = row("header", (14, 5, 10, 6))
        self.indicator = QLabel()
        self.indicator.setFixedSize(7, 7)
        top.addWidget(self.indicator)
        top.addSpacing(2)
        self.state = QLabel(objectName="state")
        top.addWidget(self.state, 1)
        self.end = button(top, "Clear", self.reset, "End capture and clear this conversation")
        self.end.setObjectName("end")
        # In the header: the tools row is hidden while a share is live.
        self.save_btn = button(top, "Save", self.save_last, "Save last answer to Obsidian", compact=True)
        self.save_btn.setText("💾")
        self.last_entry = None
        self.pin = button(top, "Pin", self.toggle_pin, "Keep above other windows", "pin", compact=True)
        self.pin.setCheckable(True)
        self.pin.setChecked(True)
        self.pin.setIcon(icon("pin", ACCENT))
        self.shortcuts = button(top, "Settings", self.key_info,
                                "Settings · Optional global shortcuts", "settings", compact=True)

        self.views = QStackedLayout()
        layout.addLayout(self.views, 1)
        self.empty = QWidget()
        center = QVBoxLayout(self.empty)
        center.setSpacing(4)
        center.setContentsMargins(10, 0, 10, 0)
        center.addStretch()
        self.artwork = QLabel()
        self.artwork.setPixmap(empty_art())
        self.headline = QLabel(objectName="headline")
        self.subtitle = QLabel(objectName="subtitle")
        for label in (self.artwork, self.headline, self.subtitle):
            center.addWidget(label, alignment=Qt.AlignmentFlag.AlignCenter)
        center.addStretch()
        self.views.addWidget(self.empty)
        self.log = QTextBrowser()
        self.log.setAccessibleName("Conversation")
        self.log.setOpenLinks(False)
        self.log.setViewportMargins(10, 8, 10, 4)
        self.views.addWidget(self.log)
        self.log.textChanged.connect(self.sync_view)

        self.info = QLabel(objectName="info")
        self.info.setContentsMargins(16, 4, 16, 6)
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.info)
        tools = row("tools", (10, 2, 10, 6), 2)
        self.tools = tools.parentWidget()
        self.region = button(tools, "Screenshot", self.screenshot, "Drag to capture a rectangle", "capture")
        self.display = button(tools, "Share screen", lambda: self.share(1), "Share a display", "display")
        self.window_btn = button(tools, "Window", lambda: self.share(2), "Share one window", "window")

        self.composer = QWidget(objectName="composer")
        frame = QVBoxLayout(self.composer)
        frame.setContentsMargins(8, 6, 8, 8)
        frame.setSpacing(4)
        self.input = QLineEdit(objectName="question")
        self.input.setMinimumHeight(30)
        self.input.setAccessibleName("Question")
        self.input.setPlaceholderText("Ask about your screen…")
        self.input.setMaxLength(4000)
        self.input.returnPressed.connect(self.ask)
        self.input.installEventFilter(self)
        self.empty.installEventFilter(self)
        frame.addWidget(self.input)
        options = QHBoxLayout()
        options.setSpacing(4)
        frame.addLayout(options)
        self.agent, self.model = Selector("Agent"), Selector("Model")
        options.addWidget(self.agent, 4)
        options.addWidget(self.model, 5)
        for name, agent in cfg.agents.items():
            self.agent.addItem(name.capitalize() + (" · Vision" if agent.supports_images else " · Text"), name)
        preferred = next((name for name, a in cfg.agents.items() if a.supports_images), None)
        if "claude" in cfg.agents and cfg.agents["claude"].supports_images:
            preferred = "claude"
        self.agent.setCurrentIndex(max(0, self.agent.findData(preferred)))
        self.agent.currentIndexChanged.connect(self.models)
        self.send = button(options, "Ask", self.ask, "Send question (Enter)", compact=True)
        self.send.setObjectName("ask")
        self.send.setIcon(icon("send", BASE))
        self.send.setIconSize(QSize(18, 18))
        inset = QHBoxLayout()
        inset.setContentsMargins(12, 0, 12, 0)
        inset.addWidget(self.composer)
        layout.addLayout(inset)
        self.models()
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.sample)
        if self.assignments:
            self.bind()

    def eventFilter(self, obj, event):
        if obj is self.empty and event.type() == QEvent.Type.Resize:
            self.artwork.setVisible(event.size().height() >= 140)
        if obj is self.input and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.composer.setProperty("editing", event.type() == QEvent.Type.FocusIn)
            self.composer.style().polish(self.composer)
        return super().eventFilter(obj, event)

    def sync_view(self):
        view = self.empty if self.log.document().isEmpty() else self.log
        if view is not self.views.currentWidget():
            self.views.setCurrentWidget(view)

    def models(self):
        self.model.clear()
        self.model.addItem("Default model", "")
        agent = self.cfg.agents.get(self.agent.currentData())
        if agent:
            for name in agent.models:
                self.model.addItem(name, name)
        self.refresh()

    def seconds(self):
        return int(time.monotonic() - self.started)

    def refresh(self, notice=""):
        live = self.cast is not None
        waiting = live and not self.source
        self.tools.setVisible(not live)
        self.region.setEnabled(not live and not self.shot)
        self.display.setEnabled(not live and not self.shot)
        self.window_btn.setEnabled(not live and not self.shot)
        self.end.setText("Stop sharing" if self.source else "Cancel" if waiting else "Clear")
        self.end.setAccessibleName(self.end.text())
        if self.end.property("live") != bool(self.source):
            self.end.setProperty("live", bool(self.source))
            self.end.style().polish(self.end)
        self.end.setEnabled(bool(live or self.reply or self.session.samples or not self.log.document().isEmpty()))
        self.end.setVisible(self.end.isEnabled())
        self.save_btn.setEnabled(bool(self.last_entry) and not self.reply)
        for widget in (self.input, self.send, self.agent, self.model):
            widget.setEnabled(not (self.reply or waiting or self.shot) and bool(self.cfg.agents))
        attached = self.session.current is not None
        if self.source:
            status = f"{self.source} live  ·  {_clock(int(time.monotonic() - self.live_start))}"
            headline = "Sharing your " + self.source.lower()
            subtitle = "Ask about what you see or what changed."
        elif waiting:
            status = "Choosing a source…"
            headline = "Choose a source"
            subtitle = "Select a display or window in KDE."
        elif attached:
            status = "Screenshot attached"
            headline = "Screenshot ready"
            subtitle = "Ask a question about this image."
        else:
            status = "No screen shared"
            headline = "How can I help?"
            subtitle = "Ask a question or share what you see."
        dot = ACCENT if self.source or attached else MUTED
        self.indicator.setStyleSheet(f"background:{dot}; border-radius:3px;")
        self.headline.setText(headline)
        self.subtitle.setText(subtitle)
        self.state.setText(status)
        agent = self.cfg.agents.get(self.agent.currentData())
        hint = ""
        if live or attached:
            if agent and agent.supports_images:
                hint = ("Your question includes current and earlier views."
                        if live or len(self.session.samples) > 1 else "Your question includes this screenshot.")
            else:
                hint = "Only extracted text is sent. Use Vision for charts."
        self.state.setToolTip((hint + " Check for private details before sending.")
                              if hint else "Only questions and chat are sent.")
        self.info.setText(notice or ("Waiting for the agent…" if self.reply else hint))
        self.info.setVisible(bool(self.info.text()))

    def reveal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def toggle_pin(self, checked):
        self.pin.setIcon(icon("pin", ACCENT if checked else MUTED))
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, checked)
        self.reveal()

    def bind(self, assignments=None):
        if self.keys:
            self.keys.close()
            self.keys = None
        if assignments is not None:
            self.assignments = assignments
            self.settings.setValue("shortcuts", assignments)
            self.settings.sync()
        if not self.assignments:
            self.refresh()
            return
        self.keys = Shortcuts(self.bus, self.keys_failed, self.shortcut, self.keys_changed)
        self.keys.bind({key: portal_trigger(seq) for key, seq in self.assignments.items()})

    def keys_changed(self, bindings):
        active = {key: props.get("trigger_description") for key, props in bindings
                  if key in self.assignments}
        if not active:
            self.keys_failed("No shortcuts were assigned.")
            return
        self.shortcuts.setToolTip("\n".join(f"{SHORTCUTS[k]} — {v}" for k, v in active.items()))
        self.refresh("Some requested shortcuts are unavailable." if len(active) < len(self.assignments) else "")

    def keys_failed(self, reason):
        self.bind({})
        self.refresh("Shortcuts off. " + reason)

    def key_info(self):
        dialog = ShortcutDialog(self, self.assignments)
        if dialog.exec() and dialog.assignments != self.assignments:
            self.shortcuts.setToolTip("Configure optional global shortcuts")
            self.bind(dialog.assignments)

    def shortcut(self, key):
        if key == "panel":
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.reveal()
        elif key == "region":
            self.screenshot()
        elif key == "share":
            self.reveal()
            self.share(3)
        elif key == "stop":
            self.reset()

    def screenshot(self):
        if self.shot or self.cast:
            self.reveal()
            return
        folder = tempfile.TemporaryDirectory(prefix="screen-assist-")
        path = Path(folder.name) / "region.png"
        proc = self.shot = QProcess(self)
        self.hide()

        def finished(*_):
            if self.shot is not proc:
                return
            self.shot = None
            notice = ""
            try:
                if path.is_file():
                    with Image.open(path) as image:
                        self.session.observe(image, self.seconds())
                else:
                    notice = "Screenshot cancelled or unavailable. Check KDE Spectacle."
            except (OSError, ValueError):
                notice = "Screenshot could not be read."
            finally:
                folder.cleanup()
                proc.deleteLater()
            self.refresh(notice)
            self.reveal()

        proc.finished.connect(finished)
        proc.errorOccurred.connect(finished)
        proc.start("spectacle", ["-b", "-n", "-r", "-k", "-d", "180", "-o", str(path)])

    def share(self, types):
        if self.cast or self.shot:
            return
        self.cast = ScreenCast(self.bus, self.reset, self.streaming)
        self.refresh("Choose only what your agent should see. Audio is off.")
        self.cast.start(types)

    def streaming(self, source):
        self.live_start = time.monotonic()
        self.source = source
        self.live_changed.emit(True)
        self.received = False
        self.poll.start(150)
        self.refresh()

    def sample(self):
        if not self.source:
            return
        try:
            image = self.cast.frame()
            if image is not None:
                self.session.observe(image, self.seconds())
                self.received = True
                self.poll.setInterval(2000)
            if not self.received and time.monotonic() - self.live_start > 12:
                raise RuntimeError("No video received. Check PipeWire and the selected window.")
            self.refresh()
        except (RuntimeError, ValueError, OSError, GLib.Error) as exc:
            self.reset(str(exc))

    def write(self, text, color=TEXT, bold=False, *, answer=False):
        cursor = QTextCursor(self.log.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        style = QTextCharFormat()
        style.setForeground(QColor(color))
        style.setFontWeight(650 if bold else 400)
        if answer:
            # Only the unfinished line can contain a marker split across chunks.
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cursor.removeSelectedText()
            strong = QTextCharFormat(style)
            strong.setFontWeight(700)
            end = 0
            for match in re.finditer(r"`[^`\n]*`|\*\*([^*\n]+)\*\*", text):
                cursor.insertText(text[end:match.start()], style)
                if match[1] is None:
                    cursor.insertText(match[0], style)
                else:
                    cursor.insertText(match[1], strong)
                end = match.end()
            text = text[end:]
        cursor.insertText(text, style)

    def ask(self):
        message = self.input.text().strip()
        if not message or not self.send.isEnabled():
            return
        if self.source:
            self.sample()
            if not self.source or not self.received:
                return
        agent = self.agent.currentData()
        turn = self.session.question(message, agent, self.model.currentData(), self.seconds())
        self.write("You\n", "#87adff", True)
        self.write(message + "\n\n")
        heading = self.log.document().lastBlock()
        self.write(agent.capitalize() + " · " + self.model.currentText() + "\n", ACCENT, True)
        self.input.clear()
        if "screenshot_b64" not in turn:
            context = "Desktop · no capture"
        elif self.source:
            context = (f"Desktop · shared window/screen "
                       f"({max(0, len(self.session.samples) - 1)} earlier views)")
        else:
            context = "Desktop · screenshot"
        self.last_entry = None  # 💾 must never save an earlier answer for this turn
        worker = self.reply = Reply(self.cfg, turn)
        self.workers.add(worker)
        self.parts = []
        self.failure = ""
        unfinished = ""
        self.refresh()
        bar = self.log.verticalScrollBar()
        bar.setValue(bar.maximum())

        def append_reply(text, color=TEXT, *, answer=False):
            # Follow new lines only until the reply heading reaches the top.
            following = bar.value() == bar.maximum()
            self.write(text, color, answer=answer)
            if following:
                top = self.log.cursorRect(QTextCursor(heading)).top()
                if top > 0:
                    bar.setValue(bar.value() + top)

        def chunk(text):
            nonlocal unfinished
            if worker is self.reply:
                self.parts.append(text)
                combined = unfinished + text
                append_reply(combined, answer=True)
                unfinished = combined.rpartition("\n")[2]

        def error(text):
            if worker is self.reply:
                self.failure = text

        def finish():
            self.workers.discard(worker)
            worker.deleteLater()
            if worker is not self.reply:
                return
            self.reply = None
            if self.parts and not self.failure:
                self.session.remember(message, "".join(self.parts))
                self.last_entry = dict(question=message, answer="".join(self.parts),
                                       context=context, agent=worker.agent_used,
                                       model=worker.model_used)
            else:
                self.input.setText(message)
                append_reply(self.failure or "No reply received.", DANGER)
            append_reply("\n\n")
            self.refresh()
            self.input.setFocus()

        worker.chunk.connect(chunk)
        worker.error.connect(error)
        worker.notice.connect(lambda text: worker is self.reply and append_reply(text, MUTED))
        worker.finished.connect(finish)
        worker.start()

    def save_last(self):
        if not self.last_entry:
            return
        try:
            path = vault.append_entries(self.cfg.vault_save_dir, [self.last_entry])
            self.save_btn.setText("✓")
            self.save_btn.setToolTip(f"Saved to {path}")
        except (vault.VaultError, OSError) as exc:
            self.save_btn.setText("⚠")
            self.save_btn.setToolTip(f"⚠ {exc}")
        QTimer.singleShot(2000, lambda: self.save_btn.setText("💾"))

    def reset(self, reason=""):
        self.last_entry = None
        self.poll.stop()
        if self.cast:
            self.cast.close()
            self.cast = None
            self.live_changed.emit(False)
        if self.shot:
            self.shot.kill()
        if self.reply:
            self.reply.cancel()
            self.reply = None
        self.source = ""
        self.session.clear()
        self.parts = []
        self.log.clear()
        self.input.clear()
        self.started = time.monotonic()
        self.refresh(reason if isinstance(reason, str) else "")

    def closeEvent(self, event):
        self.reset()
        if self.keys:
            self.keys.close()
        for worker in list(self.workers):
            worker.wait()
        event.accept()


def main():
    app = QApplication(["screen-assist-panel", *sys.argv[1:]])
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[2] / "linux/screen-assist.svg")))
    bus = portal_bus()
    instance = Gio.Application(application_id=APP_ID)
    instance.register(None)
    if instance.get_is_remote():
        instance.activate()
        return
    panel = Panel(load_config(), bus)
    instance.connect("activate", lambda *_: panel.reveal())
    stop = Gio.SimpleAction.new_stateful("stop", None, GLib.Variant("b", False))
    stop.connect("activate", lambda *_: panel.reset())
    panel.live_changed.connect(lambda live: stop.set_state(GLib.Variant("b", live)))
    instance.add_action(stop)
    panel.reveal()
    app.aboutToQuit.connect(panel.close)
    app.exec()


if __name__ == "__main__":
    main()
