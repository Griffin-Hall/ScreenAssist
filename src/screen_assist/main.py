"""Entrypoint: config + hub + tray + uvicorn, single instance via port bind."""
import asyncio
import logging
import os
import signal
import socket
import sys

import uvicorn

from screen_assist.config import CONFIG_DIR, load_config
from screen_assist.hub import ExtensionHub
from screen_assist.presets import PresetStore
from screen_assist.server import create_app
from screen_assist.tray import start_tray

log = logging.getLogger("screen_assist")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    cfg = load_config()

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind(("127.0.0.1", cfg.port))
    except OSError:
        print(f"screen-assist already running on port {cfg.port} (or port taken)",
              file=sys.stderr)
        sys.exit(1)
    finally:
        probe.close()

    hub = ExtensionHub()
    store = PresetStore(CONFIG_DIR / "presets.json", CONFIG_DIR / "contexts")
    app = create_app(cfg, hub, store)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def on_quit():
        os.kill(os.getpid(), signal.SIGINT)  # let uvicorn shut down cleanly

    icon = start_tray(hub, loop, on_quit)
    try:
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=cfg.port, loop="asyncio",
            log_level="info"))
        loop.run_until_complete(server.serve())
    finally:
        icon.stop()


if __name__ == "__main__":
    main()
