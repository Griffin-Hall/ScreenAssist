"""Screen Assist MCP server — thin stdio client over the local daemon.

Register with: <project>/.venv/bin/python <project>/mcp_server.py
"""
import base64

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.utilities.types import Image

BASE = "http://127.0.0.1:8765"
mcp = FastMCP("screen-assist")


def _get(path: str, **params) -> dict:
    try:
        r = httpx.get(f"{BASE}{path}", params=params, timeout=30.0)
    except httpx.ConnectError:
        raise RuntimeError(
            "Screen Assist daemon is not running. Start it with: screen-assist"
        ) from None
    if r.status_code == 409:
        raise RuntimeError("Sharing is OFF. Ask the user to start sharing "
                           "from the Screen Assist tray icon.")
    if r.status_code == 503:
        raise RuntimeError("Extension not connected. Is Waterfox running "
                           "with the Screen Assist extension loaded?")
    r.raise_for_status()
    return r.json()


def _assist(action: str, agent: str, extra: str | None = None) -> str:
    try:
        with httpx.stream("POST", f"{BASE}/assist/{action}",
                          json={"agent": agent, "extra_instructions": extra},
                          timeout=180.0) as r:
            if r.status_code != 200:
                r.read()
                if r.status_code == 409:
                    raise RuntimeError(
                        "Sharing is OFF. Ask the user to start sharing "
                        "from the Screen Assist tray icon.")
                if r.status_code == 503:
                    raise RuntimeError(
                        "Extension not connected. Is Waterfox running "
                        "with the Screen Assist extension loaded?")
                raise RuntimeError(f"daemon error {r.status_code}: {r.text}")
            return "".join(r.iter_text())
    except httpx.ConnectError:
        raise RuntimeError(
            "Screen Assist daemon is not running. Start it with: screen-assist"
        ) from None


@mcp.tool()
def get_sharing_status() -> dict:
    """Check whether the user is currently sharing their browser tab."""
    return _get("/status")


@mcp.tool()
def get_active_tab_context() -> dict:
    """Get the user's active Waterfox tab: URL, title, selected text, visible
    text (secrets redacted). Requires sharing to be ON."""
    ctx = _get("/context/active-tab")
    ctx.pop("screenshot_b64", None)
    return ctx


@mcp.tool()
def get_screenshot() -> Image:
    """Get a viewport screenshot of the user's active Waterfox tab.
    Requires sharing to be ON."""
    ctx = _get("/context/active-tab", screenshot="true")
    b64 = ctx.get("screenshot_b64")
    if not b64:
        raise RuntimeError("extension returned no screenshot")
    return Image(data=base64.b64decode(b64), format="jpeg")


@mcp.tool()
def explain_page(agent: str = "claude") -> str:
    """Have an agent CLI (claude|codex) explain the current page."""
    return _assist("explain", agent)


@mcp.tool()
def summarize_page(agent: str = "claude") -> str:
    """Have an agent CLI (claude|codex) summarize the current page."""
    return _assist("summarize", agent)


@mcp.tool()
def suggest_response(agent: str = "claude", instructions: str = "") -> str:
    """Draft a reply to the message shown on the current page."""
    return _assist("suggest-response", agent, instructions or None)


@mcp.tool()
def next_action(agent: str = "claude") -> str:
    """Suggest the user's sensible next steps on the current page (advisory)."""
    return _assist("next-action", agent)


if __name__ == "__main__":
    mcp.run()
