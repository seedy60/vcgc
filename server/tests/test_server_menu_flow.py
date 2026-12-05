"""Tests for chat and keybind flows in core.server.Server."""

from types import SimpleNamespace

import pytest

from server.core.server import Server
from server.core.users.network_user import NetworkUser
from server.core.users.base import TrustLevel


class DummyConnection:
    def __init__(self):
        self.sent = []

    async def send(self, payload):
        self.sent.append(payload)


def make_network_user(name="Player", locale="en", trust=TrustLevel.USER, approved=True):
    user = NetworkUser(name, locale, DummyConnection(), approved=approved)
    user.set_trust_level(trust)
    user.set_approved(approved)
    return user


@pytest.fixture
def server(tmp_path):
    db_path = tmp_path / "menu.db"
    srv = Server(db_path=str(db_path), locales_dir="locales", config_path=tmp_path / "missing.toml")
    return srv


@pytest.mark.asyncio
async def test_handle_chat_local_not_in_table_reaches_lobby(server):
    host = make_network_user("Host")
    lobby_friend = make_network_user("LobbyFriend")
    in_table = make_network_user("InTable")
    pending = make_network_user("Pending", approved=False)
    server._users = {
        host.username: host,
        lobby_friend.username: lobby_friend,
        in_table.username: in_table,
        pending.username: pending,
    }

    class DummyTable:
        def __init__(self):
            self.members = [SimpleNamespace(username="InTable")]

    table = DummyTable()

    def find_user_table(username):
        return table if username == "InTable" else None

    server._tables = SimpleNamespace(
        find_user_table=find_user_table,
        get_all_tables=lambda: [],
    )

    client = SimpleNamespace(username=host.username)
    await server._handle_chat(client, {"convo": "local", "message": "hi"})

    assert lobby_friend.connection.sent
    assert lobby_friend.connection.sent[-1]["type"] == "chat"
    assert lobby_friend.connection.sent[-1]["message"] == "hi"
    assert host.connection.sent
    assert host.connection.sent[-1]["type"] == "chat"
    assert host.connection.sent[-1]["message"] == "hi"
    assert not in_table.connection.sent
    assert not pending.connection.sent


def test_auto_join_finished_table_sends_back_to_tables_menu(server):
    """Joining a finished game must not seat the user in an empty menu."""
    from server.core.tables.manager import TableManager
    from server.core.tables.table import Table
    from server.game_utils.game_status import GameStatus

    manager = TableManager()
    manager._server = server
    server._tables = manager

    table = Table(table_id="t1", game_type="chameleon", host="Host")
    table._manager = manager
    table._server = server

    class FinishedGame:
        status = GameStatus.FINISHED
        _destroyed = False

        def to_json(self) -> str:
            return "{}"

    table._game = FinishedGame()
    manager._tables["t1"] = table

    user = make_network_user("Late")
    shown: list[str] = []
    server._show_tables_menu = lambda target, game_type: shown.append(game_type) or True

    server._auto_join_table(user, table, "chameleon")

    assert shown == ["chameleon"]
    assert table.members == []
    assert user.username not in server._user_states


@pytest.mark.asyncio
async def test_handle_keybind_whos_at_table_when_not_in_game(server):
    caller = make_network_user("Caller")
    lobby_friend = make_network_user("LobbyFriend")
    in_table = make_network_user("InTable")
    server._users = {
        caller.username: caller,
        lobby_friend.username: lobby_friend,
        in_table.username: in_table,
    }

    class DummyTable:
        pass

    table = DummyTable()

    def find_user_table(username):
        return table if username == "InTable" else None

    server._tables = SimpleNamespace(
        find_user_table=find_user_table,
        get_all_tables=lambda: [],
    )

    client = SimpleNamespace(username=caller.username)
    await server._handle_keybind(
        client,
        {"key": "w", "control": True},
    )

    messages = caller.get_queued_messages()
    assert messages, "expected speak message for ctrl+w"
    assert messages[-1]["type"] == "speak"
    assert "Caller" in messages[-1]["text"]
    assert "LobbyFriend" in messages[-1]["text"]
    assert "user" in messages[-1]["text"].lower()
