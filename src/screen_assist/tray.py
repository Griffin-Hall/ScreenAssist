"""KDE StatusNotifier tray icon. Runs in its own thread; uvicorn owns the main thread."""
import asyncio
import logging
import subprocess
import sys
import threading
from collections.abc import Callable

import pystray
from PIL import Image, ImageDraw

from screen_assist.hub import ExtensionHub

log = logging.getLogger("screen_assist")

GREEN = (46, 204, 113, 255)
GREY = (128, 128, 128, 255)


class _NullIcon:
    """No-op stand-in returned when the tray icon fails to start, so the
    HTTP server keeps running headless instead of the whole process dying."""

    def stop(self) -> None:
        pass


def _dot(color) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((8, 8, 56, 56), fill=color)
    return img


def start_tray(hub: ExtensionHub, loop: asyncio.AbstractEventLoop,
               on_quit: Callable[[], None]) -> pystray.Icon:
    actions = None

    def open_panel():
        # Launch in a separate user unit so a bridge restart leaves the panel running.
        subprocess.Popen(["systemd-run", "--user", "--collect", "--quiet",
                          sys.executable, "-m", "screen_assist.native", "-platform", "xcb"])

    def render(value: bool):
        value = value or hub.native_sharing
        icon.icon = _dot(GREEN if value else GREY)
        icon.title = "Screen Assist - " + ("SHARING" if value else "idle")

    def set_sharing(value: bool):
        if not value and hub.native_sharing and actions is not None:
            actions.activate_action("stop", None)
        def _apply():
            hub.set_sharing(value)
            asyncio.ensure_future(hub.push_sharing_state())
        loop.call_soon_threadsafe(_apply)

    try:
        icon = pystray.Icon(
            "screen-assist",
            icon=_dot(GREY),
            title="Screen Assist - idle",
            menu=pystray.Menu(
                pystray.MenuItem("Open desktop panel", open_panel),
                pystray.MenuItem("Start tab sharing", lambda: set_sharing(True)),
                pystray.MenuItem("Stop Sharing", lambda: set_sharing(False)),
                pystray.MenuItem("Quit", lambda: on_quit()),
            ),
        )
        # Blocking run() in a daemon thread: run_detached() never starts the
        # GLib loop for the appindicator backend, so the icon silently never
        # registers with the StatusNotifierWatcher.
        threading.Thread(target=icon.run, name="tray", daemon=True).start()
        # Every state change (tray, HTTP, toolbar button) recolors the dot.
        hub.on_sharing_changed = render
        try:
            from gi.repository import Gio
            actions = Gio.DBusActionGroup.get(
                Gio.bus_get_sync(Gio.BusType.SESSION, None),
                "org.screenassist.Panel", "/org/screenassist/Panel")

            def native_changed(group, name, *_):
                if name != "stop":
                    return
                state = group.get_action_state("stop")
                hub.native_sharing = bool(state and state.unpack())
                render(hub.sharing)

            actions.connect("action-added", native_changed)
            actions.connect("action-state-changed", native_changed)
            actions.connect("action-removed", native_changed)
            actions.list_actions()  # Start asynchronous D-Bus discovery.
        except Exception:
            log.warning("Native panel status unavailable", exc_info=True)
        return icon
    except Exception:
        log.warning("Tray icon unavailable; continuing without it", exc_info=True)
        return _NullIcon()
