import asyncio
import pytest
from screen_assist.hub import ExtensionHub, ExtensionNotConnected, SharingOff


async def test_stop_sharing_rejects_inflight_capture():
    hub = ExtensionHub()
    hub.set_sharing(True)

    async def send(msg):
        if msg["type"] == "capture_request":
            hub.set_sharing(False)
            hub.handle_message({"type": "capture_response", "id": msg["id"],
                                "ok": True, "context": {"title": "late"}})

    await hub.attach(send)
    with pytest.raises(SharingOff):
        await hub.request_capture()


async def test_capture_refused_when_sharing_off():
    hub = ExtensionHub()
    await hub.attach(lambda msg: asyncio.sleep(0))
    hub.sharing = False
    with pytest.raises(SharingOff):
        await hub.request_capture()


async def test_capture_refused_when_disconnected():
    hub = ExtensionHub()
    hub.sharing = True
    with pytest.raises(ExtensionNotConnected):
        await hub.request_capture()


async def test_capture_roundtrip():
    hub = ExtensionHub()
    sent = []

    async def fake_send(msg):
        sent.append(msg)
        if msg.get("type") == "capture_request":
            hub.handle_message({
                "type": "capture_response", "id": msg["id"], "ok": True,
                "context": {"url": "https://x.test", "capture_mode": "text"},
            })

    await hub.attach(fake_send)
    hub.sharing = True
    ctx = await hub.request_capture(include_screenshot=True)
    assert ctx["url"] == "https://x.test"
    assert sent[1]["type"] == "capture_request"
    assert sent[1]["include_screenshot"] is True


async def test_capture_error_response_raises():
    hub = ExtensionHub()

    async def fake_send(msg):
        if msg.get("type") == "capture_request":
            hub.handle_message({"type": "capture_response", "id": msg["id"],
                                "ok": False, "error": "no active tab"})

    await hub.attach(fake_send)
    hub.sharing = True
    with pytest.raises(RuntimeError, match="no active tab"):
        await hub.request_capture()


async def test_capture_timeout():
    hub = ExtensionHub()
    await hub.attach(lambda msg: asyncio.sleep(0))
    hub.sharing = True
    with pytest.raises(TimeoutError):
        await hub.request_capture(timeout=0.05)


async def test_set_sharing_fires_callback():
    hub = ExtensionHub()
    seen = []
    hub.on_sharing_changed = seen.append
    hub.set_sharing(True)
    hub.set_sharing(False)
    assert seen == [True, False]
    assert hub.sharing is False
