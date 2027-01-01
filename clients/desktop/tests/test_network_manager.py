import asyncio
import json
import ssl
import types

import pytest
import websockets

import network_manager as nm_mod
from certificate_prompt import CertificateInfo
from network_manager import NetworkManager, TLSUserDeclinedError


class DummyWebsocket:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class DummyAsyncWebsocket(DummyWebsocket):
    def __init__(self):
        super().__init__()
        self.sent = []

    async def send(self, message):
        self.sent.append(message)

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise websockets.exceptions.ConnectionClosed(1000, "closed")


class DummyConfigManager:
    def __init__(self):
        self.set_calls = []
        self.trusted_entry = None

    def set_trusted_certificate(self, server_id, data):
        self.set_calls.append((server_id, data))
        self.trusted_entry = data

    def get_trusted_certificate(self, server_id):
        return self.trusted_entry


class DummyMainWindow:
    def __init__(self):
        self.server_id = "server-123"
        self.config_manager = DummyConfigManager()


PACKET_TO_HANDLER = {
    "authorize_success": "on_authorize_success",
    "refresh_session_success": "on_authorize_success",
    "speak": "on_server_speak",
    "play_sound": "on_server_play_sound",
    "play_music": "on_server_play_music",
    "play_ambience": "on_server_play_ambience",
    "stop_ambience": "on_server_stop_ambience",
    "add_playlist": "on_server_add_playlist",
    "start_playlist": "on_server_start_playlist",
    "remove_playlist": "on_server_remove_playlist",
    "get_playlist_duration": "on_server_get_playlist_duration",
    "menu": "on_server_menu",
    "request_input": "on_server_request_input",
    "clear_ui": "on_server_clear_ui",
    "game_list": "on_server_game_list",
    "disconnect": "on_server_disconnect",
    "update_options_lists": "on_update_options_lists",
    "open_client_options": "on_open_client_options",
    "open_server_options": "on_open_server_options",
    "open_account_settings": "on_open_account_settings",
    "email_change_pending": "on_email_change_pending",
    "email_change_complete": "on_email_change_complete",
    "email_change_failed": "on_email_change_failed",
    "table_create": "on_table_create",
    "pong": "on_server_pong",
    "chat": "on_receive_chat",
    "server_status": "on_server_status",
}


class RecordingMainWindow(DummyMainWindow):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.refresh_failures = []
        self.connection_lost = 0
        for method in PACKET_TO_HANDLER.values():
            setattr(self, method, self._build_handler(method))

    def _build_handler(self, method_name):
        def handler(packet):
            self.calls.append((method_name, packet.get("type")))

        return handler

    def on_refresh_session_failure(self, message):
        self.refresh_failures.append(message)

    def on_connection_lost(self):
        self.connection_lost += 1

    def add_history(self, *args, **kwargs):
        pass


@pytest.fixture(autouse=True)
def callafter_immediate(monkeypatch):
    monkeypatch.setattr(nm_mod.wx, "CallAfter", lambda func, *a, **k: func(*a, **k))


@pytest.fixture(autouse=True)
def skip_packet_validation(monkeypatch):
    monkeypatch.setattr(nm_mod, "validate_incoming", lambda packet: None)
    monkeypatch.setattr(nm_mod, "validate_outgoing", lambda packet: None)


def make_certificate_info(**overrides):
    defaults = dict(
        host="example.com",
        common_name="Example",
        sans=("example.com",),
        issuer="CA",
        valid_from="2025",
        valid_to="2026",
        fingerprint="AA:BB",
        fingerprint_hex="AABB",
        pem="---",
        matches_host=True,
    )
    defaults.update(overrides)
    return CertificateInfo(**defaults)


def test_verify_pinned_certificate_accepts_matching():
    nm = NetworkManager(main_window=DummyMainWindow())
    nm._extract_peer_certificate = lambda ws: ("AABB", {}, "pem")  # type: ignore[attr-defined]
    nm._get_trusted_certificate_entry = lambda: {"fingerprint": "aabb"}  # type: ignore[attr-defined]
    ws = DummyWebsocket()
    asyncio.run(nm._verify_pinned_certificate(ws, "wss://example.com"))
    assert ws.closed is False


def test_verify_pinned_certificate_rejects_mismatch():
    nm = NetworkManager(main_window=DummyMainWindow())
    nm._extract_peer_certificate = lambda ws: ("FFFF", {}, "pem")  # type: ignore[attr-defined]
    nm._get_trusted_certificate_entry = lambda: {"fingerprint": "1111"}  # type: ignore[attr-defined]
    ws = DummyWebsocket()
    with pytest.raises(ssl.SSLError):
        asyncio.run(nm._verify_pinned_certificate(ws, "wss://example.com"))
    assert ws.closed is True


def test_store_and_get_trusted_certificate_round_trip():
    window = DummyMainWindow()
    nm = NetworkManager(main_window=window)
    info = make_certificate_info()

    nm._store_trusted_certificate(info)
    stored_server, stored_payload = window.config_manager.set_calls[0]
    assert stored_server == "server-123"
    assert stored_payload["fingerprint"] == "AABB"

    entry = nm._get_trusted_certificate_entry()
    assert entry["host"] == "example.com"


def test_store_trusted_certificate_noop_without_manager():
    class NoConfigWindow:
        server_id = None
        config_manager = None

    nm = NetworkManager(main_window=NoConfigWindow())
    nm._store_trusted_certificate(make_certificate_info())
    assert nm._get_trusted_certificate_entry() is None


def test_build_certificate_info_matches_host():
    nm = NetworkManager(main_window=DummyMainWindow())
    cert_dict = {
        "subject": ((("commonName", "example.com"),),),
        "issuer": ((("organizationName", "Example CA"),),),
        "subjectAltName": (("DNS", "example.com"), ("DNS", "alt.example.com")),
        "notBefore": "2025",
        "notAfter": "2026",
    }
    info = nm._build_certificate_info(cert_dict, "AABBCCDDEE1122", pem="", host="example.com")
    assert info.matches_host is True
    assert info.fingerprint == "AA:BB:CC:DD:EE:11:22"


def test_build_certificate_info_detects_hostname_mismatch():
    nm = NetworkManager(main_window=DummyMainWindow())
    cert_dict = {
        "subject": ((("commonName", "other.example.com"),),),
        "subjectAltName": (("DNS", "alt.example.com"),),
        "issuer": (),
        "notBefore": "",
        "notAfter": "",
    }
    info = nm._build_certificate_info(cert_dict, "ABCD", pem="", host="example.com")
    assert info.matches_host is False
    assert info.common_name == "other.example.com"


def test_get_server_host_parses_url():
    nm = NetworkManager(main_window=DummyMainWindow())
    assert nm._get_server_host("wss://playpalace.example:8443") == "playpalace.example"
    assert nm._get_server_host("not a url") == ""


def test_prefer_ipv4_loopback_url_rewrites_insecure_localhost():
    assert nm_mod._prefer_ipv4_loopback_url("ws://localhost:8000") == "ws://127.0.0.1:8000"
    assert (
        nm_mod._prefer_ipv4_loopback_url("ws://LOCALHOST:8000/path?x=1")
        == "ws://127.0.0.1:8000/path?x=1"
    )
    assert nm_mod._prefer_ipv4_loopback_url("ws://example.com:8000") == "ws://example.com:8000"
    assert nm_mod._prefer_ipv4_loopback_url("wss://localhost:8000") == "wss://localhost:8000"


def test_open_connection_prefers_ipv4_for_insecure_localhost(monkeypatch):
    nm = NetworkManager(main_window=DummyMainWindow())
    calls = []

    async def fake_connect(uri, **kwargs):
        calls.append(uri)
        return DummyWebsocket()

    monkeypatch.setattr(nm_mod, "connect", fake_connect)
    asyncio.run(nm._open_connection("ws://localhost:8000"))

    assert calls == ["ws://127.0.0.1:8000"]


def test_handle_packet_dispatches_to_main_window():
    window = RecordingMainWindow()
    nm = NetworkManager(main_window=window)
    for packet_type in PACKET_TO_HANDLER:
        nm._handle_packet({"type": packet_type})
    assert len(window.calls) == len(PACKET_TO_HANDLER)
    assert {name for name, _ in window.calls} == set(PACKET_TO_HANDLER.values())


def test_send_packet_requires_connection():
    nm = NetworkManager(main_window=RecordingMainWindow())
    assert nm.send_packet({"type": "ping"}) is False


def test_send_packet_submits_to_loop(monkeypatch):
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    loop = asyncio.new_event_loop()
    manager.loop = loop
    manager.connected = True

    class DummyWebsocket:
        def __init__(self):
            self.messages = []

        def send(self, message):
            self.messages.append(message)

            async def _done():
                return None

            return _done()

    ws = DummyWebsocket()
    manager.ws = ws

    def fake_run_coroutine_threadsafe(coro, used_loop):
        assert used_loop is loop
        used_loop.run_until_complete(coro)

        class DummyFuture:
            def result(self, timeout=None):
                return None

        return DummyFuture()

    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", fake_run_coroutine_threadsafe)
    try:
        assert manager.send_packet({"type": "ping", "data": 1}) is True
    finally:
        loop.close()

    assert len(ws.messages) == 1
    payload = json.loads(ws.messages[0])
    assert payload["type"] == "ping"
    assert payload["data"] == 1


def test_send_packet_failure_notifies_window(monkeypatch):
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    manager.connected = True
    manager.loop = asyncio.new_event_loop()
    manager.ws = object()

    def fail_run_coroutine_threadsafe(*_):
        raise RuntimeError("boom")

    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", fail_run_coroutine_threadsafe)
    try:
        assert manager.send_packet({"type": "ping"}) is False
    finally:
        manager.loop.close()

    assert manager.connected is False
    assert window.connection_lost == 1


def test_stale_connection_attempt_cannot_touch_new_session(monkeypatch):
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    stale_token = manager._begin_connection()
    live_socket = object()
    manager.ws = live_socket
    manager.connected = True
    websocket = DummyAsyncWebsocket()

    async def fake_open(_):
        # A newer attempt replaces this one while the socket is opening.
        manager._begin_connection()
        return websocket

    monkeypatch.setattr(manager, "_open_connection", fake_open)
    asyncio.run(
        manager._connect_and_listen("wss://example", "alice", "pw", stale_token)
    )

    assert websocket.closed is True, "Stale socket should be closed"
    assert manager.connected is True
    assert manager.ws is live_socket
    assert window.connection_lost == 0


def test_superseded_attempt_never_opens_a_socket(monkeypatch):
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    stale_token = manager._begin_connection()
    manager._begin_connection()
    opened = []

    async def fake_open(_):
        opened.append(True)
        return DummyAsyncWebsocket()

    monkeypatch.setattr(manager, "_open_connection", fake_open)
    asyncio.run(
        manager._connect_and_listen("wss://example", "alice", "pw", stale_token)
    )

    assert opened == []
    assert window.connection_lost == 0


def test_stale_attempt_cannot_clear_live_session_tokens(monkeypatch):
    class RefreshFailureSocket(DummyAsyncWebsocket):
        async def recv(self):
            return json.dumps({"type": "refresh_session_failure"})

    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    token = manager._begin_connection()
    manager.session_token = "live-session"
    manager.session_expires_at = 9999999999
    manager.refresh_token = "live-refresh"
    manager.refresh_expires_at = 9999999999
    websocket = RefreshFailureSocket()

    async def fake_open(_):
        return websocket

    async def fake_send_refresh(ws, username):
        # A newer attempt starts while the refresh response is in flight.
        manager._begin_connection()

    monkeypatch.setattr(manager, "_open_connection", fake_open)
    monkeypatch.setattr(manager, "_send_refresh_session", fake_send_refresh)
    asyncio.run(manager._connect_and_listen("wss://example", "alice", "pw", token))

    assert manager.session_token == "live-session"
    assert manager.refresh_token == "live-refresh"
    assert websocket.closed is True


def test_stale_attempt_does_not_close_live_loop():
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    stale_token = manager._begin_connection()
    manager._begin_connection()
    live_loop = asyncio.new_event_loop()
    manager.loop = live_loop
    try:
        manager._run_async_loop("wss://example", "alice", "pw", stale_token)
        assert manager.loop is live_loop
        assert live_loop.is_closed() is False
    finally:
        live_loop.close()


def test_is_awaiting_authorization_tracks_live_attempt():
    manager = NetworkManager(main_window=RecordingMainWindow())
    token = manager._begin_connection()
    manager._mark_auth_request(token)
    assert manager.is_awaiting_authorization() is True

    manager._begin_connection()
    assert manager.is_awaiting_authorization() is False

    new_token = manager._begin_connection()
    manager._mark_auth_request(new_token)
    manager._auth_request_sent_at = 0
    assert manager.is_awaiting_authorization() is False


def test_dispatch_ignores_packets_from_stale_connection():
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    stale_token = manager._begin_connection()
    manager._begin_connection()

    manager._dispatch_packet({"type": "menu"}, stale_token)

    assert window.calls == []


def test_replaced_manager_packets_are_ignored():
    window = RecordingMainWindow()
    old_manager = NetworkManager(main_window=window)
    window.network = NetworkManager(main_window=window)

    old_manager._handle_packet({"type": "disconnect"})

    assert window.calls == []


def test_disconnect_drops_inflight_connection_without_notifying(monkeypatch):
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    token = manager._begin_connection()
    websocket = DummyAsyncWebsocket()

    async def fake_open(_):
        return websocket

    opened = []

    async def tracking_open(_):
        opened.append(True)
        return websocket

    monkeypatch.setattr(manager, "_open_connection", tracking_open)
    manager.disconnect()
    asyncio.run(manager._connect_and_listen("wss://example", "alice", "pw", token))

    assert opened == [], "A disconnected attempt should not open a socket"
    assert manager.connected is False
    assert window.connection_lost == 0


def test_disconnect_waits_for_thread(monkeypatch):
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    loop = asyncio.new_event_loop()
    manager.loop = loop
    manager.ws = DummyWebsocket()
    manager.connected = True

    class DummyThread:
        def __init__(self):
            self.join_called = False
            self.alive = True

        def is_alive(self):
            return self.alive

        def join(self, timeout=None):
            self.join_called = True
            self.alive = False

    dummy_thread = DummyThread()
    manager.thread = dummy_thread

    run_calls = []

    def fake_run_coroutine_threadsafe(coro, used_loop):
        used_loop.run_until_complete(coro)
        run_calls.append((coro, used_loop))

        class DummyFuture:
            def result(self, timeout=None):
                return None

        return DummyFuture()

    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", fake_run_coroutine_threadsafe)
    try:
        manager.disconnect(wait=True)
    finally:
        loop.close()

    assert manager.should_stop is True
    assert dummy_thread.join_called is True
    assert run_calls, "Websocket close coroutine should be scheduled"


def test_disconnect_without_thread(monkeypatch):
    manager = NetworkManager(main_window=RecordingMainWindow())
    manager.loop = asyncio.new_event_loop()
    manager.ws = DummyWebsocket()

    def fake_threadsafe(coro, used_loop):
        used_loop.run_until_complete(coro)

        class DummyFuture:
            def result(self, timeout=None):
                return None

        return DummyFuture()

    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", fake_threadsafe)
    try:
        manager.disconnect(wait=False)
    finally:
        manager.loop.close()

    assert manager.thread is None


def test_connect_uses_refresh_when_access_expired(monkeypatch):
    window = RecordingMainWindow()
    nm = NetworkManager(main_window=window)
    ws = DummyAsyncWebsocket()

    async def fake_open_connection(_):
        return ws

    monkeypatch.setattr(nm, "_open_connection", fake_open_connection)

    nm.session_token = "expired-token"
    nm.session_expires_at = 1
    nm.refresh_token = "refresh-token"
    nm.refresh_expires_at = 9999999999

    asyncio.run(nm._connect_and_listen("wss://example", "alice", "pw"))

    assert ws.sent, "Expected refresh packet to be sent"
    packet = json.loads(ws.sent[0])
    assert packet["type"] == "refresh_session"
    assert packet["refresh_token"] == "refresh-token"


def test_connect_prefers_refresh_when_session_and_refresh_valid(monkeypatch):
    window = RecordingMainWindow()
    nm = NetworkManager(main_window=window)
    ws = DummyAsyncWebsocket()

    async def fake_open_connection(_):
        return ws

    monkeypatch.setattr(nm, "_open_connection", fake_open_connection)

    nm.session_token = "session-token"
    nm.session_expires_at = 9999999999
    nm.refresh_token = "refresh-token"
    nm.refresh_expires_at = 9999999999

    asyncio.run(nm._connect_and_listen("wss://example", "alice", "pw"))

    assert ws.sent, "Expected refresh packet to be sent first"
    packet = json.loads(ws.sent[0])
    assert packet["type"] == "refresh_session"
    assert packet["refresh_token"] == "refresh-token"


def test_connect_falls_back_to_password_when_refresh_expired(monkeypatch):
    window = RecordingMainWindow()
    nm = NetworkManager(main_window=window)
    ws = DummyAsyncWebsocket()

    async def fake_open_connection(_):
        return ws

    monkeypatch.setattr(nm, "_open_connection", fake_open_connection)

    nm.session_token = "expired-token"
    nm.session_expires_at = 1
    nm.refresh_token = "refresh-token"
    nm.refresh_expires_at = 1

    asyncio.run(nm._connect_and_listen("wss://example", "alice", "pw"))

    assert ws.sent, "Expected authorize packet to be sent"
    packet = json.loads(ws.sent[0])
    assert packet["type"] == "authorize"
    assert packet["password"] == "pw"


class ScriptedSocket:
    """Replay a scripted set of messages, then close like a dropped link."""

    def __init__(self, messages, delay=0.0):
        self.sent = []
        self.messages = list(messages)
        self.delay = delay

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def recv(self):
        if self.messages:
            if self.delay:
                await asyncio.sleep(self.delay)
            message = self.messages.pop(0)
            if isinstance(message, Exception):
                raise message
            return json.dumps(message)
        raise websockets.exceptions.ConnectionClosed(None, None)

    async def close(self):
        pass


def test_slow_refresh_response_does_not_send_a_second_login(monkeypatch):
    """A delayed refresh reply must not make the client authorize twice.

    The server can be slow to answer while it retires a dead socket. Sending a
    password authorize after a timeout produced two successful logins on one
    connection, replaying the login handshake and the welcome sound.
    """
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    manager.refresh_token = "refresh-token"
    manager.refresh_expires_at = 9999999999
    socket = ScriptedSocket(
        [
            {
                "type": "refresh_session_success",
                "username": "alice",
                "session_token": "session-1",
                "session_expires_at": 9999999999,
                "refresh_token": "refresh-2",
                "refresh_expires_at": 9999999999,
            }
        ],
        delay=0.2,
    )

    async def fake_open(_):
        return socket

    monkeypatch.setattr(manager, "_open_connection", fake_open)
    asyncio.run(manager._connect_and_listen("wss://example", "alice", "pw"))

    assert [packet["type"] for packet in socket.sent] == ["refresh_session"]
    assert ("on_authorize_success", "refresh_session_success") in window.calls


def test_expired_refresh_wait_does_not_send_a_second_login(monkeypatch):
    """The old blocking refresh wait expiring must not trigger an authorize.

    A recv that raises TimeoutError models the removed 10-second first read
    expiring while the refresh reply is still on its way. The previous code
    answered that timeout with a password authorize on the same socket, which
    gave the server two successful logins and replayed the welcome sound.
    """
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    manager.refresh_token = "refresh-token"
    manager.refresh_expires_at = 9999999999
    socket = ScriptedSocket(
        [
            asyncio.TimeoutError(),
            {
                "type": "refresh_session_success",
                "username": "alice",
                "session_token": "session-1",
                "session_expires_at": 9999999999,
                "refresh_token": "refresh-2",
                "refresh_expires_at": 9999999999,
            },
        ]
    )

    async def fake_open(_):
        return socket

    monkeypatch.setattr(manager, "_open_connection", fake_open)
    asyncio.run(manager._connect_and_listen("wss://example", "alice", "pw"))

    assert [packet["type"] for packet in socket.sent] == ["refresh_session"]
    assert ("on_authorize_success", "refresh_session_success") in window.calls


def test_deferred_refresh_failure_falls_back_to_one_authorize(monkeypatch):
    """A rejected refresh sends exactly one password authorize afterwards."""
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    manager.refresh_token = "stale-refresh"
    manager.refresh_expires_at = 9999999999
    socket = ScriptedSocket(
        [
            {"type": "refresh_session_failure", "message": "Session expired."},
            {"type": "authorize_success", "username": "alice", "version": "test"},
        ]
    )

    async def fake_open(_):
        return socket

    monkeypatch.setattr(manager, "_open_connection", fake_open)
    asyncio.run(manager._connect_and_listen("wss://example", "alice", "pw"))

    assert [packet["type"] for packet in socket.sent] == ["refresh_session", "authorize"]
    assert window.refresh_failures == ["Session expired."]
    assert ("on_authorize_success", "authorize_success") in window.calls
    assert ("on_server_disconnect", "disconnect") not in window.calls


def test_refresh_failure_keeps_pending_login_guard():
    """A refresh failure must not reopen the retry window during the fallback."""
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)
    token = manager._begin_connection()
    manager._mark_auth_request(token)

    manager._handle_packet({"type": "refresh_session_failure", "message": "expired"})

    assert manager.is_awaiting_authorization() is True


def test_tls_trust_decline_marks_failure_as_fatal(monkeypatch):
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)

    async def fail_open(_):
        raise TLSUserDeclinedError("declined")

    monkeypatch.setattr(manager, "_open_connection", fail_open)

    asyncio.run(manager._connect_and_listen("wss://example", "alice", "pw"))

    assert "TLS certificate was not trusted" in manager.last_fatal_error
    assert window.connection_lost == 1


def test_certificate_verification_error_marks_failure_as_fatal(monkeypatch):
    window = RecordingMainWindow()
    manager = NetworkManager(main_window=window)

    async def fail_open(_):
        raise ssl.SSLCertVerificationError("bad certificate")

    monkeypatch.setattr(manager, "_open_connection", fail_open)

    asyncio.run(manager._connect_and_listen("wss://example", "alice", "pw"))

    assert "verification failed" in manager.last_fatal_error
    assert window.connection_lost == 1
