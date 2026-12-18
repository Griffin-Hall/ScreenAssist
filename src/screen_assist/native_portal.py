"""KDE / XDG portal sessions. Qt's GLib dispatcher delivers Gio signals."""
import os
import uuid

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst

from PIL import Image

SERVICE = "org.freedesktop.portal.Desktop"
APP_ID = "org.screenassist.Panel"
ROOT = "/org/freedesktop/portal/desktop"
PREFIX = "org.freedesktop.portal."
CAST = PREFIX + "ScreenCast"
KEYS = PREFIX + "GlobalShortcuts"
SHORTCUTS = {
    "panel": "Show or hide Screen Assist",
    "region": "Capture a rectangle",
    "share": "Share a display or window",
    "stop": "Stop capture and clear session",
}
V = GLib.Variant


def portal_bus():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    try:
        bus.call_sync(SERVICE, ROOT, "org.freedesktop.host.portal.Registry",
                      "Register", V("(sa{sv})", (APP_ID, {})), None,
                      Gio.DBusCallFlags.NONE, 3000, None)
    except GLib.Error as exc:
        # Already identified by a desktop launcher, or an older portal.
        # CreateSession reports if the portal cannot identify the client.
        print("Portal registration:", exc.message)
    return bus


class Portal:
    def __init__(self, bus, interface, failed):
        self.bus = bus
        self.interface = interface
        self.failed = failed
        self.session = self.pending = None
        self.subscriptions = []

    def listen(self, interface, signal, path, callback):
        sub = self.bus.signal_subscribe(SERVICE, interface, signal, path, None,
                                        Gio.DBusSignalFlags.NONE, callback)
        self.subscriptions.append(sub)
        return sub

    def request(self, method, signature, args, options, callback):
        token = "screenassist" + uuid.uuid4().hex
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{ROOT}/request/{sender}/{token}"
        options["handle_token"] = V("s", token)

        def response(bus, sender, obj, interface, signal, params, *unused):
            if self.pending != obj:
                return
            self.pending = None
            self.bus.signal_unsubscribe(sub)
            self.subscriptions.remove(sub)
            code, results = params.unpack()
            if code:
                self.failed("Permission cancelled" if code == 1 else "Portal request declined")
                return
            try:
                callback(results)
            except (GLib.Error, KeyError, IndexError, OSError, RuntimeError) as exc:
                self.failed(str(exc))

        self.pending = path
        sub = self.listen(PREFIX + "Request", "Response", path, response)
        try:
            self.bus.call_sync(SERVICE, ROOT, self.interface, method,
                               V(signature, (*args, options)), None,
                               Gio.DBusCallFlags.NONE, 4000, None)
        except GLib.Error as exc:
            self.failed(exc.message)

    def create(self, ready):
        def created(result):
            self.session = result["session_handle"]
            self.listen(PREFIX + "Session", "Closed", self.session,
                        lambda *_: self.failed("Session ended by the desktop"))
            ready()
        self.request("CreateSession", "(a{sv})", (),
                     {"session_handle_token": V("s", "sa" + uuid.uuid4().hex)}, created)

    def close(self):
        for sub in self.subscriptions:
            self.bus.signal_unsubscribe(sub)
        self.subscriptions.clear()
        for path, interface in ((self.pending, "Request"), (self.session, "Session")):
            if path:
                self.bus.call(SERVICE, path, PREFIX + interface, "Close", None, None,
                              Gio.DBusCallFlags.NONE, 2000, None, None)
        self.pending = self.session = None


class Shortcuts(Portal):
    def __init__(self, bus, failed, activate, changed):
        super().__init__(bus, KEYS, failed)
        self.activate = activate
        self.changed = changed

    def bind(self, assignments):
        self.assignments = assignments
        if not assignments:
            return
        self.create(self._bind)

    def _bind(self):
        def signal(bus, sender, path, interface, name, params, *unused):
            session, value, *_ = params.unpack()
            if session != self.session:
                return
            if name == "Activated":
                if value in self.assignments:
                    self.activate(value)
            else:
                self.changed(value)

        for name in ("Activated", "ShortcutsChanged"):
            self.listen(KEYS, name, ROOT, signal)
        bindings = [(key, {"description": V("s", SHORTCUTS[key]), "preferred_trigger": V("s", trigger)})
                    for key, trigger in self.assignments.items()]
        self.request("BindShortcuts", "(oa(sa{sv})sa{sv})",
                     (self.session, bindings, ""), {}, lambda r: self.changed(r["shortcuts"]))


class ScreenCast(Portal):
    def __init__(self, bus, failed, ready):
        super().__init__(bus, CAST, failed)
        self.ready = ready
        self.fd = self.pipeline = self.sink = None

    def start(self, types):
        # XDG source types: monitor = 1, window = 2, either = 3.
        self.create(lambda: self.request(
            "SelectSources", "(oa{sv})", (self.session,),
            {"types": V("u", types), "multiple": V("b", False), "persist_mode": V("u", 0)},
            lambda _: self.request("Start", "(osa{sv})", (self.session, ""), {}, self._stream)))

    def _stream(self, results):
        node, props = results["streams"][0]
        result, fds = self.bus.call_with_unix_fd_list_sync(
            SERVICE, ROOT, CAST, "OpenPipeWireRemote", V("(oa{sv})", (self.session, {})),
            None, Gio.DBusCallFlags.NONE, 4000, None, None)
        self.fd = fds.get(result.unpack()[0])
        serial = props.get("pipewire-serial")
        target = f"target-object={int(serial)}" if serial else f"path={int(node)}"
        self.play(f"pipewiresrc fd={self.fd} {target} do-timestamp=true")
        self.ready("Window" if props.get("source_type") == 2 else "Display")

    def play(self, source):
        Gst.init(None)
        self.pipeline = Gst.parse_launch(
            source + " ! queue max-size-buffers=1 leaky=downstream ! videoconvert "
            "! video/x-raw,format=RGB ! appsink name=frames max-buffers=1 drop=true sync=false")
        self.sink = self.pipeline.get_by_name("frames")
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError("Could not start PipeWire capture")

    def frame(self):
        if self.sink is None:
            return None
        event = self.pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
        if event:
            raise RuntimeError("Screen stream ended. Choose a source again.")
        sample = self.sink.emit("try-pull-sample", 0)
        if sample is None:
            return None
        info = sample.get_caps().get_structure(0)
        width, height = info.get_value("width"), info.get_value("height")
        buf = sample.get_buffer()
        size = buf.get_size()
        return Image.frombytes("RGB", (width, height), buf.extract_dup(0, size),
                               "raw", "RGB", size // height)

    def close(self):
        if self.pipeline is not None:
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = self.sink = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        super().close()
