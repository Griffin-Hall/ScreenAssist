"""Bridge between the daemon and the (single) connected extension."""
import asyncio
import uuid
from collections.abc import Awaitable, Callable

SendFn = Callable[[dict], Awaitable[None]]


class SharingOff(Exception):
    pass


class ExtensionNotConnected(Exception):
    pass


class ExtensionHub:
    def __init__(self) -> None:
        self.sharing: bool = False
        self.native_sharing = False
        self.on_sharing_changed: Callable[[bool], None] | None = None
        self._send: SendFn | None = None
        self._pending: dict[str, asyncio.Future] = {}

    def set_sharing(self, value: bool) -> None:
        """Single entry point for state changes so observers (tray) stay in sync."""
        self.sharing = bool(value)
        if not self.sharing:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(SharingOff("sharing stopped during capture"))
        if self.on_sharing_changed is not None:
            self.on_sharing_changed(self.sharing)

    @property
    def connected(self) -> bool:
        return self._send is not None

    async def attach(self, send: SendFn) -> None:
        self._send = send
        await self.push_sharing_state()

    def detach(self, send: SendFn | None = None) -> None:
        if send is not None and send is not self._send:
            return
        self._send = None
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(ExtensionNotConnected("extension disconnected"))
        self._pending.clear()

    async def push_sharing_state(self) -> None:
        if self._send is not None:
            await self._send({"type": "sharing_state", "sharing": self.sharing})

    async def request_capture(
        self, include_screenshot: bool = False, timeout: float = 15.0
    ) -> dict:
        if not self.sharing:
            raise SharingOff("sharing is off — start sharing from the tray first")
        if self._send is None:
            raise ExtensionNotConnected(
                "extension not connected — is Waterfox running with the "
                "Screen Assist extension loaded?"
            )
        req_id = str(uuid.uuid4())
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        try:
            await self._send({"type": "capture_request", "id": req_id,
                              "include_screenshot": include_screenshot})
            context = await asyncio.wait_for(fut, timeout)
            if not self.sharing:
                raise SharingOff("sharing stopped during capture")
            return context
        except asyncio.TimeoutError:
            raise TimeoutError("extension did not answer capture request") from None
        finally:
            self._pending.pop(req_id, None)

    def handle_message(self, msg: dict) -> None:
        if msg.get("type") != "capture_response":
            return
        fut = self._pending.get(msg.get("id", ""))
        if fut is None or fut.done():
            return
        if msg.get("ok"):
            fut.set_result(msg.get("context", {}))
        else:
            fut.set_exception(RuntimeError(msg.get("error", "capture failed")))
