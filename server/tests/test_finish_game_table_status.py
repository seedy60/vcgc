"""Regression tests for table status updates when a game finishes."""

from __future__ import annotations

from server.core.tables.manager import TableManager
from server.core.users.test_user import MockUser
from server.game_utils.game_status import GameStatus
from server.games.chameleon.game import ChameleonGame
from server.games.lightturret.game import LightTurretGame
from server.games.sorry.game import SorryGame


def test_finish_game_updates_table_status_centrally() -> None:
    """finish_game() marks the owning table finished and unjoinable."""
    manager = TableManager()
    alice = MockUser("Alice")
    table = manager.create_table("chameleon", "Alice", alice)
    game = ChameleonGame()
    game.initialize_lobby("Alice", alice)
    game.add_player("Bob", MockUser("Bob"))
    game.add_player("Cara", MockUser("Cara"))
    game.on_start()
    table.game = game
    game._table = table

    game.finish_game()

    assert game.status == GameStatus.FINISHED
    assert table.status == GameStatus.FINISHED
    assert manager.get_waiting_tables("chameleon") == []
    assert manager.get_waiting_tables() == []


def test_sorry_finish_updates_table_status() -> None:
    """Sorry ends without calling finish_game(), so its path must sync too."""
    manager = TableManager()
    alice = MockUser("Alice")
    table = manager.create_table("sorry", "Alice", alice)
    game = SorryGame()
    game.add_player("Alice", alice)
    game.add_player("Bob", MockUser("Bob"))
    game.on_start()
    table.game = game
    game._table = table

    game._finish_game(game.players[0])

    assert game.status == GameStatus.FINISHED
    assert table.status == GameStatus.FINISHED
    assert manager.get_waiting_tables("sorry") == []


def test_lightturret_end_game_updates_table_status_before_finish_game() -> None:
    """Light Turret delays finish_game() while sounds play; the table closes now."""
    manager = TableManager()
    alice = MockUser("Alice")
    table = manager.create_table("lightturret", "Alice", alice)
    game = LightTurretGame()
    game.add_player("Alice", alice)
    game.add_player("Bob", MockUser("Bob"))
    game.on_start()
    table.game = game
    game._table = table
    # Pending sounds keep finish_game() from running yet.
    game.scheduled_sounds = [[10_000, "noop.ogg", 100, 0, 100]]

    game._end_game()

    assert game._pending_finish is True
    assert game.status == GameStatus.FINISHED
    assert table.status == GameStatus.FINISHED
    assert manager.get_waiting_tables("lightturret") == []
