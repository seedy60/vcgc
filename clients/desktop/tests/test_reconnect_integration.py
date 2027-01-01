"""End-to-end reconnect coverage against a real local websocket server."""

import asyncio
import json
import queue
import threading
import time
import types

import pytest
from websockets.asyncio.server import serve

import network_manager as nm_mod
from network_manager import NetworkManager
from ui.main_window import MainWindow


class FakeWindow:
    """Minimal main window that records packets the client dispatches."""

    def __init__(self):
        self.server_id = "srv-test"
        self.config_manager = None
        self.network = None
        self.connected = False
        self.lost = 0
        self.menus = queue.Queue()
        self.speaks = queue.Queue()

    def on_authorize_success(self, packet):
        self.connected = True

    def on_server_menu(self, packet):
        items = packet.get("items", [])
        self.menus.put((packet.get("menu_id"), [item.get("id") for item in items]))

    def on_server_speak(self, packet):
        self.speaks.put(packet.get("text"))

    def on_connection_lost(self):
        self.connected = False
        self.lost += 1

    def add_history(self, *args, **kwargs):
        pass


class ServerHarness:
    """Run a websocket server on its own loop so the client thread can use it."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.ready = threading.Event()
        self.error = None
        self.server = None
        self.port = None
        self.connections = set()
        self.selections = queue.Queue()
        self.auth_types = queue.Queue()
        self.reject_refreshes = False

    def start(self):
        self.thread.start()
        if not self.ready.wait(5):
            raise RuntimeError("test websocket server did not start")
        if self.error is not None:
            raise self.error

    def _run(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._listen())
        except Exception as exc:  # pragma: no cover - startup failure path
            self.error = exc
            self.ready.set()
            return
        self.ready.set()
        self.loop.run_forever()

    async def _listen(self):
        self.server = await serve(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def _handle(self, websocket):
        self.connections.add(websocket)
        try:
            async for message in websocket:
                packet = json.loads(message)
                packet_type = packet.get("type")
                if packet_type in {"authorize", "refresh_session"}:
                    self.auth_types.put(packet_type)
                if packet_type == "refresh_session" and self.reject_refreshes:
                    await websocket.send(
                        json.dumps(
                            {
                                "type": "refresh_session_failure",
                                "message": "Refresh token expired. Please log in again.",
                            }
                        )
                    )
                    continue
                if packet_type in {"authorize", "refresh_session"}:
                    await websocket.send(
                        json.dumps(
                            {
                                "type": "authorize_success",
                                "username": "alice",
                                "version": "test",
                                "session_token": "session-1",
                                "session_expires_at": 9999999999,
                                "refresh_token": "refresh-1",
                                "refresh_expires_at": 9999999999,
                            }
                        )
                    )
                    await websocket.send(
                        json.dumps(
                            {
                                "type": "menu",
                                "menu_id": "main_menu",
                                "items": [{"text": "Play", "id": "play"}],
                                "multiletter_enabled": True,
                                "escape_behavior": "keybind",
                                "grid_enabled": False,
                                "grid_width": 1,
                            }
                        )
                    )
                elif packet.get("type") == "menu":
                    self.selections.put(packet.get("selection_id"))
                    await websocket.send(
                        json.dumps({"type": "speak", "text": "play-selected"})
                    )
        finally:
            self.connections.discard(websocket)

    def drop_connections(self):
        """Simulate losing the link while the server keeps listening."""

        async def _drop():
            for websocket in list(self.connections):
                await websocket.close()

        asyncio.run_coroutine_threadsafe(_drop(), self.loop).result(5)

    def stop(self):
        try:
            if self.loop.is_running():
                future = asyncio.run_coroutine_threadsafe(self._shutdown(), self.loop)
                future.result(5)
                self.loop.call_soon_threadsafe(self.loop.stop)
        finally:
            self.thread.join(5)
            if not self.loop.is_closed():
                self.loop.close()

    async def _shutdown(self):
        for websocket in list(self.connections):
            await websocket.close()
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()


@pytest.fixture
def server_harness():
    harness = ServerHarness()
    harness.start()
    yield harness
    harness.stop()


def test_reconnect_restores_session_and_menu_selection(monkeypatch, server_harness):
    monkeypatch.setattr(nm_mod.wx, "CallAfter", lambda func, *args: func(*args))
    monkeypatch.setattr(nm_mod, "validate_incoming", lambda packet: None)
    monkeypatch.setattr(nm_mod, "validate_outgoing", lambda packet: None)

    window = FakeWindow()
    manager = NetworkManager(main_window=window)
    window.network = manager
    url = f"ws://127.0.0.1:{server_harness.port}"

    assert manager.connect(url, "alice", "pw")
    assert window.menus.get(timeout=5) == ("main_menu", ["play"])

    server_harness.drop_connections()
    deadline = time.monotonic() + 5
    while window.lost == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert window.lost >= 1
    assert manager.connected is False

    # This is what the reconnect loop does: replace the dead socket, reusing
    # the refresh token from the previous session.
    assert manager.connect(
        url, "alice", "pw", manager.refresh_token, manager.refresh_expires_at
    )
    assert window.menus.get(timeout=5) == ("main_menu", ["play"])

    # A late finalizer from the previous socket must not clobber the new one.
    for _ in range(3):
        time.sleep(0.05)
        assert manager.connected is True
        assert manager.ws is not None

    assert (
        manager.send_packet(
            {
                "type": "menu",
                "menu_id": "main_menu",
                "selection": 1,
                "selection_id": "play",
            }
        )
        is True
    )
    assert server_harness.selections.get(timeout=5) == "play"
    assert window.speaks.get(timeout=5) == "play-selected"
    assert manager.connected is True

    manager.disconnect(wait=True)


class RecordingConfig:
    """Record account updates made by the real MainWindow handler."""

    def __init__(self):
        self.updates = []

    def update_account(self, server_id, account_id, **kwargs):
        self.updates.append((server_id, account_id, kwargs))


def test_rejected_refresh_falls_back_to_password_and_clears_saved_token(
    monkeypatch, server_harness
):
    """A stale saved refresh token must not block the password login.

    Mirrors a client whose saved token is unknown to the server (a moved or
    replaced database) or revoked (a password reset): the refresh fails, the
    password login on the same socket succeeds, and the rejected token is
    forgotten instead of being retried on every login.
    """
    monkeypatch.setattr(nm_mod.wx, "CallAfter", lambda func, *args: func(*args))
    monkeypatch.setattr(nm_mod, "validate_incoming", lambda packet: None)
    monkeypatch.setattr(nm_mod, "validate_outgoing", lambda packet: None)
    server_harness.reject_refreshes = True

    window = FakeWindow()
    window.config_manager = RecordingConfig()
    window.credentials = {
        "account_id": "acct-1",
        "refresh_token": "stale-refresh-token",
        "refresh_expires_at": 9999999999,
    }
    window.on_refresh_session_failure = types.MethodType(
        MainWindow.on_refresh_session_failure, window
    )
    manager = NetworkManager(main_window=window)
    window.network = manager
    url = f"ws://127.0.0.1:{server_harness.port}"

    assert manager.connect(url, "alice", "pw", "stale-refresh-token", 9999999999)
    assert window.menus.get(timeout=5) == ("main_menu", ["play"])

    assert server_harness.auth_types.get(timeout=5) == "refresh_session"
    assert server_harness.auth_types.get(timeout=5) == "authorize"
    assert window.credentials["refresh_token"] == ""
    assert window.credentials["refresh_expires_at"] is None
    assert window.config_manager.updates == [
        ("srv-test", "acct-1", {"refresh_token": "", "refresh_expires_at": 0})
    ]
    assert manager.refresh_token == "refresh-1"
    assert manager.connected is True

    manager.disconnect(wait=True)
