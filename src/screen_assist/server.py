"""FastAPI app: HTTP API for MCP/curl + WebSocket for the extension."""
import asyncio
import base64
import logging

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from screen_assist.agents import AgentError
from screen_assist.assist import redact_context, run_assist
from screen_assist.config import Config
from screen_assist.hub import ExtensionHub, ExtensionNotConnected, SharingOff
from screen_assist.presets import PresetError, PresetStore
from screen_assist.prompts import ACTION_INSTRUCTIONS, CHAT_INSTRUCTION
from screen_assist.vault import VaultError, append_entries, append_note

VERSION = "0.10.0"
ACTIONS = set(ACTION_INSTRUCTIONS)
log = logging.getLogger("screen_assist")


class AssistBody(BaseModel):
    agent: str
    extra_instructions: str | None = None
    model: str | None = None


def create_app(cfg: Config, hub: ExtensionHub, store: PresetStore) -> FastAPI:
    app = FastAPI(title="Screen Assist", version=VERSION)

    @app.get("/status")
    async def status():
        return {"sharing": hub.sharing, "extension_connected": hub.connected,
                "desktop_sharing": hub.native_sharing,
                "native_sharing": hub.native_sharing,
                "version": VERSION}

    @app.post("/sharing/start")
    async def sharing_start():
        hub.set_sharing(True)
        await hub.push_sharing_state()
        return {"sharing": True}

    @app.post("/sharing/stop")
    async def sharing_stop():
        hub.set_sharing(False)
        await hub.push_sharing_state()
        return {"sharing": False}

    @app.get("/context/active-tab")
    async def active_tab(screenshot: bool = False):
        try:
            ctx = await hub.request_capture(include_screenshot=screenshot)
        except SharingOff:
            raise HTTPException(409, "sharing_off")
        except (ExtensionNotConnected, TimeoutError):
            raise HTTPException(503, "extension_not_connected")
        except RuntimeError as e:
            raise HTTPException(502, str(e))
        return redact_context(ctx)

    @app.post("/assist/{action}")
    async def assist(action: str, body: AssistBody):
        if action not in ACTIONS:
            raise HTTPException(400, f"unknown action: {action}")
        gen = run_assist(cfg, hub, ACTION_INSTRUCTIONS[action], body.agent,
                         extra_instructions=body.extra_instructions,
                         model=body.model)
        try:
            first = await anext(gen)  # surface pre-stream errors as HTTP codes
        except SharingOff:
            raise HTTPException(409, "sharing_off")
        except (ExtensionNotConnected, TimeoutError):
            raise HTTPException(503, "extension_not_connected")
        except ValueError as e:
            raise HTTPException(400, str(e))
        except AgentError as e:
            raise HTTPException(502, str(e))
        except RuntimeError as e:
            raise HTTPException(502, str(e))
        except StopAsyncIteration:
            first, gen = "", None

        async def stream():
            yield first
            if gen is not None:
                try:
                    async for chunk in gen:
                        yield chunk
                except AgentError as e:
                    yield f"\n[agent error: {e}]"

        return StreamingResponse(stream(), media_type="text/plain")

    @app.websocket("/ws/extension")
    async def ws_extension(ws: WebSocket):
        origin = ws.headers.get("origin")
        if origin and not origin.startswith("moz-extension://"):
            await ws.close(code=1008)
            return
        await ws.accept()
        send_lock = asyncio.Lock()

        async def send(msg: dict):
            async with send_lock:
                await ws.send_json(msg)

        await hub.attach(send)
        await send({"type": "agent_models", "agents": {
            name: {"models": a.models} for name, a in cfg.agents.items()
        }})
        tasks: set[asyncio.Task] = set()
        try:
            while True:
                msg = await ws.receive_json()
                mtype = msg.get("type")
                if mtype == "capture_response":
                    hub.handle_message(msg)
                elif mtype == "set_sharing":
                    hub.set_sharing(bool(msg.get("sharing")))
                    await hub.push_sharing_state()
                elif mtype in ("get_presets", "set_active_preset",
                               "save_preset", "delete_preset",
                               "upload_context", "remove_context"):
                    try:
                        if mtype == "set_active_preset":
                            store.set_active(msg.get("id", ""))
                        elif mtype == "save_preset":
                            store.upsert(msg.get("preset") or {})
                        elif mtype == "delete_preset":
                            store.delete(msg.get("id", ""))
                        elif mtype == "upload_context":
                            try:
                                raw = base64.b64decode(msg.get("data_b64", ""),
                                                       validate=True)
                            except (ValueError, TypeError) as e:
                                raise PresetError(f"invalid file data: {e}") from None
                            store.add_context(msg.get("preset_id", ""),
                                              msg.get("filename", ""), raw)
                        elif mtype == "remove_context":
                            store.remove_context(msg.get("preset_id", ""),
                                                 msg.get("filename", ""))
                        await send(store.public_message())
                    except PresetError as e:
                        await send({"type": "preset_error", "error": str(e)})
                elif mtype == "assist_request":
                    task = asyncio.create_task(
                        _panel_assist(cfg, hub, store, send, msg))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                elif mtype == "chat":
                    task = asyncio.create_task(
                        _panel_chat(cfg, hub, store, send, msg))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                elif mtype == "save_note":
                    sid = msg.get("id", "")
                    try:
                        if "entries" in msg:
                            entries = _qa_entries(msg)
                            if entries is None:
                                await send({"type": "save_error", "id": sid,
                                            "error": "invalid entries"})
                                continue
                            p = await asyncio.to_thread(
                                append_entries, cfg.vault_save_dir, entries)
                        else:
                            p = await asyncio.to_thread(
                                append_note, cfg.vault_save_dir, msg.get("title"),
                                msg.get("url"), msg.get("agent"), msg.get("model"),
                                msg.get("content"))
                        await send({"type": "save_done", "id": sid,
                                    "path": str(p)})
                    except VaultError as e:
                        await send({"type": "save_error", "id": sid,
                                    "error": str(e)})
                    except OSError as e:
                        await send({"type": "save_error", "id": sid,
                                    "error": f"write failed: {e}"})
        except WebSocketDisconnect:
            pass
        finally:
            hub.detach(send)
            for task in tasks:
                task.cancel()

    return app


def _qa_entries(msg: dict) -> list[dict] | None:
    """Validate a save_note entries list; add the Waterfox context line."""
    entries = msg.get("entries")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 50:
        return None
    title = " ".join(str(msg.get("title") or "").split()) or "(untitled)"
    url = str(msg.get("url") or "")
    context = f"Waterfox · {title}" + (f" ({url})" if url else "")
    out = []
    for e in entries:
        if not (isinstance(e, dict) and isinstance(e.get("question"), str)
                and isinstance(e.get("answer"), str)
                and all(isinstance(e.get(k), (str, type(None)))
                        for k in ("excerpt", "agent", "model"))):
            return None
        out.append({k: e.get(k) for k in ("question", "answer", "excerpt", "agent", "model")}
                   | {"context": context})
    return out


async def _panel_assist(cfg: Config, hub: ExtensionHub, store: PresetStore,
                        send, msg: dict):
    req_id = msg.get("id", "")
    try:
        action = store.resolve_action(msg.get("preset_id", ""),
                                      msg.get("action_index"))
        contexts, missing = store.read_contexts(msg.get("preset_id", ""))
    except PresetError as e:
        await send({"type": "assist_error", "id": req_id, "error": str(e)})
        return
    try:
        for name in missing:
            await send({"type": "assist_chunk", "id": req_id,
                        "text": f"[note: context file {name} is missing]\n"})
        async for chunk in run_assist(cfg, hub, action["instruction"],
                                      msg.get("agent", ""),
                                      user_contexts=contexts,
                                      extra_instructions=msg.get("extra_instructions"),
                                      model=msg.get("model")):
            await send({"type": "assist_chunk", "id": req_id, "text": chunk})
        await send({"type": "assist_done", "id": req_id})
    except Exception as e:  # noqa: BLE001 — every failure must reach the panel
        log.warning("panel assist failed: %s", e)
        await send({"type": "assist_error", "id": req_id, "error": str(e)})


_HISTORY_MAX_ENTRIES = 40


def _clamp_history(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = [t for t in raw if isinstance(t, dict)]
    return out[-_HISTORY_MAX_ENTRIES:]


async def _panel_chat(cfg: Config, hub: ExtensionHub, store: PresetStore,
                      send, msg: dict):
    req_id = msg.get("id", "")
    message = str(msg.get("message") or "").strip()
    if not message:
        await send({"type": "assist_error", "id": req_id,
                    "error": "empty message"})
        return
    try:
        contexts, missing = store.read_contexts(msg.get("preset_id", ""))
    except PresetError:
        contexts, missing = [], []
    try:
        for name in missing:
            await send({"type": "assist_chunk", "id": req_id,
                        "text": f"[note: context file {name} is missing]\n"})
        async for chunk in run_assist(
                cfg, hub, CHAT_INSTRUCTION, msg.get("agent", ""),
                user_contexts=contexts,
                model=msg.get("model"),
                history=_clamp_history(msg.get("history")),
                chat_message=message):
            await send({"type": "assist_chunk", "id": req_id, "text": chunk})
        await send({"type": "assist_done", "id": req_id})
    except Exception as e:  # noqa: BLE001 — every failure must reach the panel
        log.warning("panel chat failed: %s", e)
        await send({"type": "assist_error", "id": req_id, "error": str(e)})
