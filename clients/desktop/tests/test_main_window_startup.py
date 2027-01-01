import types

import pytest

from playpalace_version import __version__
from ui import main_window as main_mod


class DummySoundManager:
    def __init__(self):
        self.play_calls = []
        self.music_calls = []
        self.stop_calls = []

    def play(self, name, volume=1.0):
        self.play_calls.append((name, volume))

    def music(self, name):
        self.music_calls.append(name)

    def stop_music(self, fade=False):
        self.stop_calls.append(fade)

    def set_music_volume(self, *_args, **_kwargs):
        pass

    def set_ambience_volume(self, *_args, **_kwargs):
        pass


class DummyNetworkManager:
    def __init__(self, should_connect=True):
        self.calls = []
        self.should_connect = should_connect
        self.connected = False
        self.awaiting_auth = False
        self.disconnect_calls = []
        self.connect_calls = 0

    def is_awaiting_authorization(self):
        return self.awaiting_auth

    def connect(self, url, username, password, refresh_token=None, refresh_expires_at=None):
        self.calls.append((url, username, password, refresh_token, refresh_expires_at))
        self.connect_calls += 1
        return self.should_connect

    def disconnect(self, wait=False, timeout=3.0):
        self.disconnect_calls.append(wait)


class DummyCallLater:
    def __init__(self, delay, callback):
        self.delay = delay
        self.callback = callback
        self.stopped = False

    def Stop(self):
        self.stopped = True


@pytest.fixture(autouse=True)
def stub_call_later(monkeypatch):
    created = []

    def fake_call_later(delay, callback, *args, **kwargs):
        call = DummyCallLater(delay, lambda: callback(*args, **kwargs))
        created.append(call)
        return call

    monkeypatch.setattr(main_mod.wx, "CallLater", fake_call_later)
    yield created


def make_window_stub(monkeypatch, should_connect=True):
    window = main_mod.MainWindow.__new__(main_mod.MainWindow)
    window.credentials = {
        "username": "alice",
        "password": "secret",
        "server_url": "wss://demo.example:443",
    }
    window.server_id = "srv-1"
    window.config_manager = types.SimpleNamespace(
        get_client_options=lambda server_id: {"audio": {"music_volume": 40, "ambience_volume": 20}}
    )
    window.sound_manager = DummySoundManager()
    window.network = DummyNetworkManager(should_connect=should_connect)
    window.expecting_reconnect = False
    window.returning_to_login = False
    window.connection_timeout_timer = None
    window.connected = False
    window.client_options = {}
    window.reconnect_attempts = 0
    window.max_reconnect_attempts = 30
    window._apply_client_audio_options = lambda: None
    window.add_history_calls = []
    window.add_history = lambda text, buffer="misc", *_: window.add_history_calls.append(
        (text, buffer)
    )
    window._show_connection_error_calls = []
    window._show_connection_error = lambda message, return_to_login=False: (
        window._show_connection_error_calls.append(message)
    )
    window.Close = lambda: None
    return window


def test_auto_connect_uses_credentials(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)

    window._auto_connect()

    assert window.sound_manager.music_calls == ["connectloop.ogg"]
    assert window.add_history_calls[0][0].startswith("Connecting to wss://demo.example:443")
    assert ("wss://demo.example:443", "alice", "secret", None, None) in window.network.calls
    assert stub_call_later, "CallLater should schedule timeout"
    assert stub_call_later[0].delay == 10000


def test_auto_connect_reports_failure(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=False)

    window._auto_connect()

    assert window.network.calls
    assert not stub_call_later, "No timeout should be scheduled on failure"
    assert window._show_connection_error_calls == ["Failed to start connection to server."]


def test_check_connection_timeout_triggers_error(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connection_timeout_timer = None
    window.expecting_reconnect = False
    window.returning_to_login = False
    window.connected = False
    window.auto_reconnect = False

    window._check_connection_timeout()

    assert window._show_connection_error_calls == [
        "Connection timeout: Could not connect to server."
    ]


def test_on_server_disconnect_reconnect_flow(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = False
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)
    reconnect_calls = []
    monkeypatch.setattr(
        main_mod.wx,
        "CallLater",
        lambda delay, func, *args, **kwargs: reconnect_calls.append((delay, func, args, kwargs)),
    )

    window.on_server_disconnect({"reconnect": True})

    assert reconnect_calls, "Reconnection callbacks should be scheduled"
    delays = [call[0] for call in reconnect_calls]
    assert 3000 in delays, "Initial reconnect delay expected"


def test_on_server_disconnect_status_mode(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = False
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)
    window.last_server_status_packet = {
        "message": "Maintenance in progress.",
        "resume_at": "2026-02-07T18:00:00Z",
    }
    reconnect_calls = []
    monkeypatch.setattr(
        main_mod.wx,
        "CallLater",
        lambda delay, func, *args, **kwargs: reconnect_calls.append((delay, func, args, kwargs)),
    )

    window.on_server_disconnect({"status_mode": "maintenance", "retry_after": 10})

    assert window._show_connection_error_calls == []
    assert reconnect_calls
    assert reconnect_calls[0][0] == 10000


def test_on_server_disconnect_logout_returns_to_login(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.returning_to_login = False
    calls = []
    window._return_to_login = lambda: calls.append(window.returning_to_login)

    window.on_server_disconnect({"return_to_login": True})

    assert calls == [True]
    assert window._show_connection_error_calls == []
    assert window.sound_manager.stop_calls == [False]


def test_on_server_disconnect_uses_packet_message(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = False
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)

    window.on_server_disconnect({"show_message": True, "message": "Please contact support."})

    assert window._show_connection_error_calls[-1] == "Please contact support."


def test_on_server_disconnect_falls_back_to_last_server_message(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = False
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)
    window.last_server_message = "Account banned."

    window.on_server_disconnect({"show_message": True})

    assert window._show_connection_error_calls[-1] == "Account banned."


def test_do_reconnect_resets_after_max_attempts(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=False)
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)
    window.expecting_reconnect = True

    for _ in range(window.max_reconnect_attempts + 1):
        window._do_reconnect("ws://demo", "alice", "secret")

    assert window.expecting_reconnect is False
    assert window.reconnect_attempts == 0


def test_do_reconnect_schedules_followup_when_connecting(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.expecting_reconnect = True
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)

    window._do_reconnect("ws://demo", "alice", "secret")

    assert window.network.connect_calls == 1
    assert stub_call_later[-1].delay == 3000


def test_do_reconnect_noop_when_already_connected(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = True
    window.expecting_reconnect = True
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)

    window._do_reconnect("ws://demo", "alice", "secret")

    assert window.expecting_reconnect is False
    assert window.reconnect_attempts == 0
    assert not window.network.calls


def test_on_connection_lost_schedules_reconnect_with_backoff(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)
    window.auto_reconnect = True

    window.on_connection_lost()

    assert window._show_connection_error_calls == []
    assert window.expecting_reconnect is True
    assert stub_call_later and stub_call_later[0].delay == 3000


def test_on_connection_lost_ignores_stale_notification_while_connected(
    monkeypatch, stub_call_later
):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = True
    window.network.connected = True

    window.on_connection_lost()

    assert window.connected is True
    assert window.expecting_reconnect is False
    assert not stub_call_later


def test_on_connection_lost_errors_when_auto_reconnect_disabled(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.auto_reconnect = False

    window.on_connection_lost()

    assert window._show_connection_error_calls == ["Connection lost!"]


def test_on_connection_lost_stops_retry_after_fatal_error(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.network.last_fatal_error = "TLS certificate was not trusted; connection aborted."
    window.expecting_reconnect = True

    window.on_connection_lost()

    assert window._show_connection_error_calls == [window.network.last_fatal_error]
    assert window.expecting_reconnect is False
    assert not stub_call_later


def test_fatal_error_cancels_pending_reconnect(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)
    window.on_connection_lost()
    pending = window.reconnect_timer

    window.network.last_fatal_error = "TLS certificate was not trusted; connection aborted."
    window.on_connection_lost()

    assert pending.stopped is True
    assert window.reconnect_timer is None
    assert window._show_connection_error_calls == [window.network.last_fatal_error]


def test_connection_timeout_waits_for_certificate_decision(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.network.awaiting_certificate_decision = True
    window.connection_timeout_timer = None

    window._check_connection_timeout()

    assert window._show_connection_error_calls == []
    assert stub_call_later and stub_call_later[0].delay == 2000


def test_connection_timeout_waits_for_pending_authorization(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.network.awaiting_auth = True
    window.connection_timeout_timer = None

    window._check_connection_timeout()

    assert window._show_connection_error_calls == []
    assert window.expecting_reconnect is False
    assert stub_call_later and stub_call_later[0].delay == 2000


def test_check_connection_timeout_retries_when_auto_reconnect_enabled(
    monkeypatch, stub_call_later
):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)
    window.connection_timeout_timer = None
    window.expecting_reconnect = False
    window.returning_to_login = False
    window.connected = False
    window.auto_reconnect = True

    window._check_connection_timeout()

    assert window._show_connection_error_calls == []
    assert window.expecting_reconnect is True
    assert stub_call_later and stub_call_later[0].delay == 3000


def test_do_reconnect_waits_when_authorization_is_pending(monkeypatch, stub_call_later):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.expecting_reconnect = True
    window.network.awaiting_auth = True

    window._do_reconnect("ws://demo", "alice", "secret")

    assert window.network.connect_calls == 0
    assert window.reconnect_attempts == 0
    assert window.expecting_reconnect is True
    assert stub_call_later and stub_call_later[-1].delay == 3000


def test_on_close_disconnects_before_exit(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = False
    pending = DummyCallLater(3000, lambda: None)
    window.reconnect_timer = pending

    class Event:
        def __init__(self):
            self.skipped = False

        def Skip(self):
            self.skipped = True

    event = Event()
    window.on_close(event)

    assert window.network.disconnect_calls == [True]
    assert pending.stopped is True
    assert window.reconnect_timer is None
    assert event.skipped is True


def test_refresh_session_failure_clears_stale_saved_token(monkeypatch, stub_call_later):
    """A rejected refresh token is removed from memory and from the saved account."""
    window = make_window_stub(monkeypatch, should_connect=True)
    updates = []
    window.config_manager.update_account = (
        lambda server_id, account_id, **kwargs: updates.append(
            (server_id, account_id, kwargs)
        )
    )
    window.credentials.update(
        {
            "account_id": "acct-1",
            "refresh_token": "stale-token",
            "refresh_expires_at": 9999999999,
        }
    )

    window.on_refresh_session_failure("Refresh token expired. Please log in again.")

    assert window.credentials["refresh_token"] == ""
    assert window.credentials["refresh_expires_at"] is None
    assert updates == [
        ("srv-1", "acct-1", {"refresh_token": "", "refresh_expires_at": 0})
    ]
    assert window._show_connection_error_calls == []

    window._auto_connect()
    assert window.network.calls[-1] == (
        "wss://demo.example:443",
        "alice",
        "secret",
        "",
        None,
    )


def test_on_authorize_success_resets_menu_cache(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = False

    window.on_authorize_success({"version": __version__, "username": "alice"})

    assert window.connected is True
    assert window._force_menu_apply is True


def test_duplicate_authorize_success_plays_welcome_once(monkeypatch):
    """A second login answer on one connection must not replay the welcome."""
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = False

    window.on_authorize_success({"version": __version__, "username": "alice"})
    window.on_authorize_success({"version": __version__, "username": "alice"})

    welcome_plays = [
        call for call in window.sound_manager.play_calls if call[0] == "welcome.ogg"
    ]
    assert len(welcome_plays) == 1
    assert len(window.add_history_calls) == 1


def test_reconnect_marks_window_disconnected_until_login_succeeds(monkeypatch, stub_call_later):
    """Scheduling a retry clears the live-session flag before the new login."""
    window = make_window_stub(monkeypatch, should_connect=True)
    window.connected = True
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)

    window._schedule_reconnect_after(3, "Connection lost. Reconnecting...")

    assert window.connected is False
    assert window.expecting_reconnect is True


def test_do_reconnect_prefers_live_refresh_token(monkeypatch, stub_call_later):
    """Reconnect uses the rotated token kept by the network manager.

    The saved credentials can still hold the token that the previous refresh
    rotated away; replaying it makes the server reject the refresh and send a
    disconnect, bouncing the user back to the login dialog.
    """
    window = make_window_stub(monkeypatch, should_connect=True)
    window.expecting_reconnect = True
    window.speaker = types.SimpleNamespace(speak=lambda *args, **kwargs: None)
    window.credentials["refresh_token"] = "stale-token"
    window.credentials["refresh_expires_at"] = 1
    window.network.refresh_token = "live-token"
    window.network.refresh_expires_at = 9999999999

    window._do_reconnect("ws://demo", "alice", "secret")

    assert window.network.calls[-1] == (
        "ws://demo",
        "alice",
        "secret",
        "live-token",
        9999999999,
    )


def test_reconnect_delay_uses_exponential_backoff(monkeypatch):
    window = make_window_stub(monkeypatch, should_connect=True)
    window.reconnect_initial_delay = 3
    window.reconnect_max_delay = 20
    window.reconnect_backoff_multiplier = 2.0

    delays = [window._reconnect_delay_for_attempt(n) for n in (1, 2, 3, 4, 5)]

    assert delays == [3, 6, 12, 20, 20]
