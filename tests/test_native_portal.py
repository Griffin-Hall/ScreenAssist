"""Portal contract tests without capture permission or a desktop session."""
from screen_assist.native_portal import GLib, SHORTCUTS, ScreenCast, Shortcuts


class Bus:
    def __init__(self):
        self.handlers = {}
        self.calls = []

    def get_unique_name(self):
        return ":1.45"

    def signal_subscribe(self, sender, interface, signal, path, arg, flags, callback):
        self.handlers[signal] = (path, callback)
        return signal

    def signal_unsubscribe(self, sub):
        self.handlers.pop(sub)

    def call_sync(self, service, root, interface, method, args, *unused):
        self.calls.append((method, args.unpack()))

    def call(self, service, path, interface, method, *unused):
        self.calls.append((method, path))

    def emit(self, signal, *data):
        path, callback = self.handlers[signal]
        callback(self, None, path, None, signal, GLib.Variant(*data))

    def respond(self, code=0, **results):
        self.emit("Response", "(ua{sv})", (code, results))


def test_window_only_request_and_user_cancel():
    bus = Bus()
    failures = []
    cast = ScreenCast(bus, failures.append, lambda *_: None)
    cast.start(2)
    assert bus.calls[-1][0] == "CreateSession"
    bus.respond(session_handle=GLib.Variant("s", "/test"))
    method, (session, options) = bus.calls[-1]
    assert method == "SelectSources" and session == "/test"
    assert options["types"] == 2 and options["persist_mode"] == 0 and not options["multiple"]
    bus.respond()
    assert bus.calls[-1][0] == "Start"
    bus.respond(1)
    assert failures == ["Permission cancelled"] and cast.pipeline is None
    cast.close()
    assert not bus.handlers and bus.calls[-1] == ("Close", "/test")


def test_shortcuts_only_activate_in_the_registered_session():
    bus = Bus()
    events, changes = [], []
    keys = Shortcuts(bus, print, events.append, changes.append)
    keys.bind({})
    assert not bus.calls
    keys.bind({"region": "CTRL+SHIFT+8"})
    bus.respond(session_handle=GLib.Variant("s", "/keys"))
    method, (session, bindings, parent, options) = bus.calls[-1]
    assert method == "BindShortcuts" and session == "/keys"
    assert bindings == [("region", {"description": SHORTCUTS["region"], "preferred_trigger": "CTRL+SHIFT+8"})]
    bus.respond(shortcuts=GLib.Variant("a(sa{sv})", [
        ("region", {"trigger_description": GLib.Variant("s", "Ctrl+Shift+8")})]))
    assert changes[0][0][1]["trigger_description"] == "Ctrl+Shift+8"
    bus.emit("Activated", "(osta{sv})", ("/keys", "stop", 0, {}))
    for path in ("/other", "/keys"):
        bus.emit("Activated", "(osta{sv})", (path, "region", 0, {}))
    assert events == ["region"]
    keys.close()
    assert not bus.handlers
