"""Regression tests for restoring table state when a user logs in.

A table can keep a member entry after that user's player has left its game
(for example when they disconnect from a waiting lobby, or when the game they
were spectating ends). Restoring that membership used to return "restored"
without showing any menu, so the user could chat but never see the main menu
until the server was restarted.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from server.core.server import Server
from server.core.users.base import TrustLevel
from server.game_utils.game_status import GameStatus


class DummyUser:
    """Minimal user object supporting the callbacks used during login."""

    def __init__(self, username: str = "alice", uuid: str = "uuid-alice"):
        self.username = username
        self.uuid = uuid
        self.locale = "en"
        self.approved = True
        self.trust_level = TrustLevel.USER
        self.is_bot = False
        self.menus: list[str] = []
        self.spoken: list[tuple[str, dict]] = []

    def show_menu(self, menu_id: str, *args, **kwargs) -> None:
        self.menus.append(menu_id)

    def speak_l(self, message_id: str, buffer: str = "misc", **kwargs) -> None:
        self.spoken.append((message_id, kwargs))

    def speak(self, text: str, buffer: str = "misc") -> None:
        pass

    def play_sound(self, name: str, *args, **kwargs) -> None:
        pass

    def play_music(self, name: str, looping: bool = True) -> None:
        pass

    def stop_ambience(self) -> None:
        pass


class DummyGame:
    """Minimal game exposing the methods table restoration uses."""

    def __init__(self, status=GameStatus.WAITING, players=None):
        self.status = status
        self.players = list(players or [])
        self._users: dict[str, DummyUser] = {}
        self._destroyed = False
        self.rebuilt: list[str] = []

    def clear_transient_display(self, player) -> None:
        pass

    def get_player_by_id(self, player_id: str):
        return next((p for p in self.players if p.id == player_id), None)

    def attach_user(self, player_id: str, user: DummyUser) -> None:
        self._users[player_id] = user

    def rebuild_player_menu(self, player, **kwargs) -> None:
        self.rebuilt.append(player.id)
        user = self._users.get(player.id)
        if user:
            user.show_menu("turn_menu")

    def rebuild_all_menus(self) -> None:
        pass

    def broadcast_l(self, *args, **kwargs) -> None:
        pass

    def broadcast_sound(self, *args, **kwargs) -> None:
        pass

    def to_json(self) -> str:
        return "{}"


class DummyTable:
    """Minimal table object tracking members and removals."""

    def __init__(self, table_id="t1", game=None, members=None):
        self.table_id = table_id
        self.game_type = "mock"
        self.host = "host"
        self.game = game
        self.members = list(members or [])
        self._users: dict[str, DummyUser] = {}
        self.removed: list[str] = []

    def add_member(self, username: str, user: DummyUser, as_spectator: bool = False) -> None:
        for member in self.members:
            if member.username == username:
                member.is_spectator = as_spectator
                self._users[username] = user
                return
        self.members.append(SimpleNamespace(username=username, is_spectator=as_spectator))
        self._users[username] = user

    def attach_user(self, username: str, user: DummyUser) -> None:
        self._users[username] = user

    def remove_member(self, username: str) -> None:
        self.removed.append(username)
        self.members = [member for member in self.members if member.username != username]
        self._users.pop(username, None)


class FakeTables:
    """Table manager stub backed by a plain dict."""

    def __init__(self, tables: dict[str, DummyTable] | None = None):
        self.tables = dict(tables or {})

    def find_user_table(self, username: str):
        for table in self.tables.values():
            if any(member.username == username for member in table.members):
                return table
        return None

    def get_all_tables(self):
        return list(self.tables.values())

    def get_table(self, table_id: str):
        return self.tables.get(table_id)

    def remove_table(self, table_id: str) -> None:
        self.tables.pop(table_id, None)


class DummyClient:
    """Minimal client connection used by the login flow."""

    def __init__(self):
        self.username = "alice"
        self.authenticated = True
        self.address = "test"
        self.client_type = ""
        self.platform = ""

    async def send(self, payload: dict) -> None:
        pass


@pytest.fixture
def server(tmp_path, monkeypatch):
    srv = Server(host="127.0.0.1", port=0, db_path=tmp_path / "db.sqlite", preload_locales=True)
    monkeypatch.setattr(
        "server.messages.localization.Localization.get",
        lambda _locale, key, **kwargs: key,
    )
    return srv


def test_restore_login_table_without_player_drops_stale_membership(server):
    user = DummyUser()
    game = DummyGame(status=GameStatus.WAITING, players=[])
    table = DummyTable(
        game=game,
        members=[
            SimpleNamespace(username="host", is_spectator=False),
            SimpleNamespace(username="alice", is_spectator=False),
        ],
    )
    server._tables = FakeTables({"t1": table})

    restored = server._restore_login_table(user, "alice")

    assert restored is False
    assert table.removed == ["alice"]
    assert [member.username for member in table.members] == ["host"]
    assert user.menus == []
    assert game.rebuilt == []


def test_restore_login_table_with_finished_game_drops_membership(server):
    player = SimpleNamespace(id="uuid-alice", name="alice", is_bot=False, is_spectator=False)
    game = DummyGame(status=GameStatus.FINISHED, players=[player])
    table = DummyTable(
        game=game,
        members=[
            SimpleNamespace(username="host", is_spectator=False),
            SimpleNamespace(username="alice", is_spectator=False),
        ],
    )
    server._tables = FakeTables({"t1": table})
    user = DummyUser()

    restored = server._restore_login_table(user, "alice")

    assert restored is False
    assert table.removed == ["alice"]
    assert user.menus == []


def test_restore_login_table_takes_over_bot_and_shows_game_menu(server):
    player = SimpleNamespace(id="uuid-alice", name="alice", is_bot=True, is_spectator=False)
    game = DummyGame(status=GameStatus.PLAYING, players=[player])
    table = DummyTable(
        game=game,
        members=[SimpleNamespace(username="alice", is_spectator=True)],
    )
    server._tables = FakeTables({"t1": table})
    user = DummyUser()

    restored = server._restore_login_table(user, "alice")

    assert restored is True
    assert player.is_bot is False
    assert game.rebuilt == ["uuid-alice"]
    assert user.menus == ["turn_menu"]
    assert server._user_states["alice"] == {"menu": "in_game", "table_id": "t1"}
    member = table.members[0]
    assert member.is_spectator is False


def test_restore_login_table_keeps_spectator_status(server):
    player = SimpleNamespace(id="uuid-alice", name="alice", is_bot=False, is_spectator=True)
    game = DummyGame(status=GameStatus.PLAYING, players=[player])
    table = DummyTable(game=game, members=[SimpleNamespace(username="alice", is_spectator=True)])
    server._tables = FakeTables({"t1": table})
    user = DummyUser()

    assert server._restore_login_table(user, "alice") is True
    assert table.members[0].is_spectator is True


def test_login_drops_membership_for_table_without_game(server):
    """A table with no game cannot host anyone, so its ghost member is dropped."""
    table = DummyTable(
        game=None,
        members=[
            SimpleNamespace(username="host", is_spectator=False),
            SimpleNamespace(username="alice", is_spectator=False),
        ],
    )
    server._tables = FakeTables({"t1": table})
    user = DummyUser()

    assert server._restore_login_table(user, "alice") is False
    assert table.removed == ["alice"]


def test_login_prefers_live_table_over_game_less_membership(server):
    """A stale game-less table must not shadow a live table the user is in."""
    live_player = SimpleNamespace(id="uuid-alice", name="alice", is_bot=False, is_spectator=False)
    live_game = DummyGame(status=GameStatus.PLAYING, players=[live_player])
    live_table = DummyTable(
        table_id="live",
        game=live_game,
        members=[SimpleNamespace(username="alice", is_spectator=False)],
    )
    ghost_table = DummyTable(
        table_id="ghost",
        game=None,
        members=[
            SimpleNamespace(username="host", is_spectator=False),
            SimpleNamespace(username="alice", is_spectator=False),
        ],
    )
    server._tables = FakeTables({"ghost": ghost_table, "live": live_table})
    user = DummyUser()

    restored = server._restore_login_table(user, "alice")

    assert restored is True
    assert ghost_table.removed == ["alice"]
    assert live_table.removed == []
    assert user.menus == ["turn_menu"]
    assert server._user_states["alice"] == {"menu": "in_game", "table_id": "live"}


def test_restore_login_closes_transient_display(server):
    """A status box left open by a disconnect must not suppress the new menu."""
    from server.core.tables.manager import TableManager
    from server.core.tables.table import Table
    from server.core.users.test_user import MockUser
    from server.games.pig.game import PigGame

    manager = TableManager()
    manager._server = server
    server._tables = manager

    table = Table(table_id="t1", game_type="pig", host="Alice")
    table._manager = manager
    table._server = server
    game = PigGame()
    table.game = game
    manager._tables["t1"] = table

    alice = MockUser("Alice")
    bob = MockUser("Bob")
    game.initialize_lobby("Alice", alice)
    game.add_player("Bob", bob)
    table.add_member("Alice", alice)
    table.add_member("Bob", bob)
    game.status = GameStatus.PLAYING
    game.game_active = True

    alice_player = game.get_player_by_id(alice.uuid)
    game.status_box(alice_player, ["detail"])
    assert game._is_transient_display_open(alice_player)

    game._perform_leave_game(alice_player)
    assert not game._is_transient_display_open(alice_player)
    assert alice_player.is_bot is True

    restored = server._restore_login_table(alice, "Alice")

    assert restored is True
    assert alice_player.is_bot is False
    assert "turn_menu" in alice.menus


def test_login_removes_stale_finished_table_from_manager(server):
    """Logging into a lingering finished table destroys it once it is empty."""
    from server.core.tables.manager import TableManager
    from server.core.tables.table import Table

    manager = TableManager()
    manager._server = server
    server._tables = manager

    table = Table(table_id="t1", game_type="mock", host="host")
    table._manager = manager
    table._server = server
    table.game = DummyGame(status=GameStatus.FINISHED, players=[])
    manager._tables["t1"] = table
    table.add_member("alice", DummyUser())

    restored = server._restore_login_table(DummyUser(), "alice")

    assert restored is False
    assert manager.get_table("t1") is None


def test_reported_finished_table_then_host_starts_another(server):
    """The reported sequence: game ends, host makes a new table, member logs in."""
    from server.core.tables.manager import TableManager
    from server.core.tables.table import Table
    from server.core.users.test_user import MockUser
    from server.games.chameleon.game import ChameleonGame

    manager = TableManager()
    manager._server = server
    server._tables = manager

    old_table = Table(table_id="old", game_type="chameleon", host="Alice")
    old_table._manager = manager
    old_table._server = server
    game = ChameleonGame()
    old_table.game = game
    manager._tables["old"] = old_table

    alice = MockUser("Alice")
    bob = MockUser("Bob")
    game.initialize_lobby("Alice", alice)
    game.add_player("Bob", bob)
    old_table.add_member("Alice", alice)
    old_table.add_member("Bob", bob)

    game.finish_game()
    old_table.remove_member("Alice")
    new_table = Table(table_id="new", game_type="chameleon", host="Alice")
    new_table._manager = manager
    new_table._server = server
    new_table.add_member("Alice", alice)
    manager._tables["new"] = new_table

    restored = server._restore_login_table(bob, "Bob")

    assert game.status == GameStatus.FINISHED
    assert restored is False
    assert manager.get_table("old") is None
    assert manager.get_table("new") is new_table
    assert [member.username for member in new_table.members] == ["Alice"]


def test_finalize_login_shows_main_menu_for_stale_table_membership(server, monkeypatch):
    user = DummyUser()
    game = DummyGame(status=GameStatus.PLAYING, players=[])
    table = DummyTable(
        game=game,
        members=[
            SimpleNamespace(username="host", is_spectator=False),
            SimpleNamespace(username="alice", is_spectator=False),
        ],
    )
    server._tables = FakeTables({"t1": table})

    async def fake_attach(client, username, user_record, preferences):
        return user, True

    async def no_op(*args, **kwargs):
        return None

    async def not_banned(_user):
        return False

    monkeypatch.setattr(server, "_attach_or_update_user", fake_attach)
    monkeypatch.setattr(server, "_send_login_success", no_op)
    monkeypatch.setattr(server, "_send_game_list", no_op)
    monkeypatch.setattr(server, "_handle_banned_login", not_banned)
    monkeypatch.setattr(server, "_handle_unapproved_login", lambda _user: False)
    monkeypatch.setattr(server, "_broadcast_login_presence", lambda _user: None)
    monkeypatch.setattr(server, "_notify_pending_account_requests", lambda _user: None)
    monkeypatch.setattr(
        server,
        "_auth",
        SimpleNamespace(get_user=lambda _username: SimpleNamespace(preferences_json=None)),
    )

    asyncio.run(
        server._finalize_login(
            DummyClient(),
            "alice",
            locale="en",
            session_token="token",
            session_expires_at=0,
            refresh_token="refresh",
            refresh_expires_at=0,
        )
    )

    assert user.menus == ["main_menu"]
    assert server._user_states["alice"] == {"menu": "main_menu"}


@pytest.mark.asyncio
async def test_menu_selection_repairs_stale_membership(server):
    user = DummyUser()
    game = DummyGame(status=GameStatus.PLAYING, players=[])
    table = DummyTable(
        game=game,
        members=[
            SimpleNamespace(username="host", is_spectator=False),
            SimpleNamespace(username="alice", is_spectator=False),
        ],
    )
    server._tables = FakeTables({"t1": table})
    server._users = {"alice": user}
    server._user_states = {"alice": {"menu": "in_game", "table_id": "t1"}}
    client = SimpleNamespace(username="alice")

    await server._handle_menu(
        client,
        {"type": "menu", "menu_id": "main_menu", "selection_id": "play"},
    )

    assert table.removed == ["alice"]
    assert user.menus == ["main_menu"]
    assert server._user_states["alice"] == {"menu": "main_menu"}


@pytest.mark.asyncio
async def test_disconnect_removes_membership_when_player_leaves(server):
    user = DummyUser()
    player = SimpleNamespace(id="uuid-alice", name="alice", is_bot=False, is_spectator=False)
    game = DummyGame(status=GameStatus.WAITING, players=[player])

    def leave_game(target):
        game.players.remove(target)

    game._perform_leave_game = leave_game  # type: ignore[attr-defined]
    table = DummyTable(
        game=game,
        members=[
            SimpleNamespace(username="host", is_spectator=False),
            SimpleNamespace(username="alice", is_spectator=False),
        ],
    )
    server._tables = FakeTables({"t1": table})
    server._users = {"alice": user}
    client = SimpleNamespace(
        username="alice",
        address="test",
        replaced=False,
    )

    await server._on_client_disconnect(client)

    assert table.removed == ["alice"]
    assert [member.username for member in table.members] == ["host"]
    assert "alice" not in server._users


@pytest.mark.asyncio
async def test_disconnect_keeps_membership_when_player_becomes_bot(server):
    user = DummyUser()
    player = SimpleNamespace(id="uuid-alice", name="alice", is_bot=False, is_spectator=False)
    game = DummyGame(status=GameStatus.PLAYING, players=[player])

    def replace_with_bot(target):
        target.is_bot = True

    game._perform_leave_game = replace_with_bot  # type: ignore[attr-defined]
    table = DummyTable(
        game=game,
        members=[
            SimpleNamespace(username="host", is_spectator=False),
            SimpleNamespace(username="alice", is_spectator=False),
        ],
    )
    server._tables = FakeTables({"t1": table})
    server._users = {"alice": user}
    client = SimpleNamespace(
        username="alice",
        address="test",
        replaced=False,
    )

    await server._on_client_disconnect(client)

    assert table.removed == []
    assert any(member.username == "alice" for member in table.members)
