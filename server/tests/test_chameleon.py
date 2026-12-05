"""Tests for the Chameleon party game."""

from __future__ import annotations

from pathlib import Path
import random

from server.core.users.bot import Bot
from server.core.users.test_user import MockUser
from server.games.chameleon.game import ChameleonGame, _trim_clue
from server.game_utils.game_status import GameStatus
from server.games.registry import GameRegistry
from server.messages.localization import Localization


def _make_game(names=("Alice", "Bob", "Cara"), target_score: int = 5):
    """Create a lobby with one host and the remaining players seated."""
    game = ChameleonGame()
    game.options.target_score = target_score
    users = {}
    host = MockUser(names[0])
    game.initialize_lobby(names[0], host)
    users[names[0]] = host
    for name in names[1:]:
        user = MockUser(name)
        users[name] = user
        game.add_player(name, user)
    return game, users


def _start_game(monkeypatch, names=("Alice", "Bob", "Cara"), target_score: int = 5):
    """Start a game with deterministic choices (first player is the Chameleon)."""
    monkeypatch.setattr(random, "choice", lambda options: options[0])
    game, users = _make_game(names=names, target_score=target_score)
    game.on_start()
    return game, users


def _give_clues(game, clue: str = "creamy") -> None:
    """Have every active player give the same clue."""
    for player in list(game.get_active_players()):
        game.execute_action(player, "give_clue", clue)


def _vote(game, votes: dict[str, str]) -> None:
    """Cast votes by player name in turn order."""
    for player in list(game.get_active_players()):
        target = votes[player.name]
        game.execute_action(player, "vote", target)


def test_chameleon_registered_and_metadata() -> None:
    """The game registers itself with the expected metadata and locale keys."""
    assert GameRegistry.get("chameleon") is ChameleonGame
    assert ChameleonGame.get_type() == "chameleon"
    assert ChameleonGame.get_name() == "Chameleon"
    assert ChameleonGame.get_category() == "category-party-games"
    assert ChameleonGame.get_min_players() == 3
    assert ChameleonGame.get_max_players() == 8
    assert Localization.get("en", ChameleonGame.get_name_key()) == "Chameleon"
    assert Localization.get("en", "category-party-games") == "Party Games"


def test_trim_clue_keeps_only_the_first_word() -> None:
    """Clues are limited to a single word."""
    assert _trim_clue("  creamy  ") == "creamy"
    assert _trim_clue("sweet creamy dessert") == "sweet"
    assert _trim_clue("   ") == ""


def test_on_start_sets_up_first_round(monkeypatch) -> None:
    """Starting the game creates a card, a Chameleon, and private info."""
    game, users = _start_game(monkeypatch)

    assert game.status == "playing"
    assert game.game_active is True
    assert game.round == 1
    assert game.phase == "clue"
    assert game.current_card is not None
    assert game.current_card["word"] == "Tiramisu"
    assert game.chameleon_id == game.players[0].id
    assert [player.is_chameleon_round for player in game.players] == [True, False, False]
    assert game.current_player is game.players[0]

    alice_messages = users["Alice"].get_spoken_messages()
    bob_messages = users["Bob"].get_spoken_messages()
    assert any("chameleon" in message.lower() for message in alice_messages)
    assert all("Tiramisu" not in message for message in alice_messages)
    assert any("Tiramisu" in message for message in bob_messages)


def test_clues_advance_to_vote_phase(monkeypatch) -> None:
    """Each player gives one clue, then voting begins."""
    game, _ = _start_game(monkeypatch)

    game.execute_action(game.players[0], "give_clue", "sweet")
    assert game.clues[game.players[0].id] == "sweet"
    assert game.phase == "clue"
    assert game.current_player is game.players[1]

    game.execute_action(game.players[1], "give_clue", "cold")
    game.execute_action(game.players[2], "give_clue", "layered")

    assert len(game.clues) == 3
    assert game.phase == "vote"
    assert game.current_player is game.players[0]


def test_caught_chameleon_correct_guess_scores_three(monkeypatch) -> None:
    """A caught Chameleon who guesses the word earns three points."""
    game, users = _start_game(monkeypatch)
    _give_clues(game)
    _vote(game, {"Alice": "Bob", "Bob": "Alice", "Cara": "Alice"})

    assert game.phase == "guess"
    assert game.current_player is game.players[0]

    game.execute_action(game.players[0], "guess_word", "tiramisu")

    assert game.players[0].score == 3
    assert [player.score for player in game.players] == [3, 0, 0]
    assert game.round == 2
    assert game.phase == "clue"
    assert any(
        "guessed the secret word correctly" in message
        for message in users["Alice"].get_spoken_messages()
    )


def test_caught_chameleon_wrong_guess_gives_point_to_everyone_else(monkeypatch) -> None:
    """A caught Chameleon who misses gives each other player one point."""
    game, users = _start_game(monkeypatch)
    _give_clues(game)
    _vote(game, {"Alice": "Bob", "Bob": "Alice", "Cara": "Alice"})
    game.execute_action(game.players[0], "guess_word", "pudding")

    assert game.players[0].score == 0
    assert [player.score for player in game.players] == [0, 1, 1]
    assert game.round == 2
    assert any(
        "guessed the wrong word" in message for message in users["Alice"].get_spoken_messages()
    )


def test_uncaught_chameleon_scores_two(monkeypatch) -> None:
    """The Chameleon scores two points when somebody else gets the most votes."""
    game, users = _start_game(monkeypatch)
    _give_clues(game)
    _vote(game, {"Alice": "Bob", "Bob": "Cara", "Cara": "Bob"})

    assert game.players[0].score == 2
    assert game.players[1].score == 0
    assert game.round == 2
    assert any(
        "escaped suspicion" in message for message in users["Alice"].get_spoken_messages()
    )


def test_tied_vote_does_not_catch_chameleon(monkeypatch) -> None:
    """A tied vote leaves the Chameleon uncaught."""
    game, users = _start_game(
        monkeypatch, names=("Alice", "Bob", "Cara", "Dana"), target_score=5
    )
    _give_clues(game)
    _vote(game, {"Alice": "Bob", "Bob": "Alice", "Cara": "Dana", "Dana": "Cara"})

    assert game.players[0].score == 2
    assert game.round == 2
    assert any(
        "escaped suspicion" in message for message in users["Alice"].get_spoken_messages()
    )


def test_top_vote_target_reports_ties(monkeypatch) -> None:
    """The vote tally helper flags tied accusations."""
    game, _ = _start_game(monkeypatch)
    game.votes = {"a": "Bob", "b": "Alice", "c": "Bob", "d": "Alice"}

    target, tied = game._top_vote_target()
    assert tied is True
    assert target in {"Alice", "Bob"}

    game.votes = {"a": "Bob", "b": "Bob", "c": "Alice"}
    target, tied = game._top_vote_target()
    assert target == "Bob"
    assert tied is False


def test_finish_game_builds_result_and_end_screen(monkeypatch) -> None:
    """Reaching the target score finishes the game with a persisted result."""
    game, _ = _start_game(monkeypatch, target_score=3)
    _give_clues(game)
    _vote(game, {"Alice": "Bob", "Bob": "Alice", "Cara": "Alice"})
    game.execute_action(game.players[0], "guess_word", "tiramisu")

    assert game.status == "finished"
    assert game.game_active is False
    result = game._last_game_result
    assert result.game_type == "chameleon"
    assert result.custom_data["winner_name"] == "Alice"
    assert result.custom_data["winner_score"] == 3
    assert result.custom_data["caught"] is True
    assert result.custom_data["guess_correct"] is True
    assert result.custom_data["word"] == "Tiramisu"

    end_screen = game.format_end_screen(result, "en")
    assert any("Tiramisu" in line for line in end_screen)
    assert any("Alice" in line for line in end_screen)


def test_bot_chameleon_clue_comes_from_the_topic(monkeypatch) -> None:
    """The Chameleon bot must not use card hints a human Chameleon cannot see."""
    game, _ = _start_game(monkeypatch)
    chameleon = game.players[0]
    clue = game._bot_input_clue(chameleon)

    assert chameleon.id == game.chameleon_id
    assert clue == game.current_card["topic"].split()[0].lower()
    assert clue not in game.current_card["hints"]


def test_tied_target_score_keeps_playing_without_announcing_a_winner(monkeypatch) -> None:
    """A tie at the target starts another round instead of naming a champion."""
    game, _ = _start_game(monkeypatch, target_score=3)
    game.players[0].score = 3
    game.players[1].score = 2
    game.players[2].score = 2
    broadcasts: list[str] = []
    monkeypatch.setattr(
        game,
        "broadcast_l",
        lambda key, **kwargs: broadcasts.append(key),
    )

    game._resolve_round(caught=True, guess_correct=False)

    assert [player.score for player in game.players] == [3, 3, 3]
    assert "chameleon-game-winner" not in broadcasts
    assert game.status == GameStatus.PLAYING
    assert game.round == 2


def test_tied_finish_has_no_single_winner(monkeypatch) -> None:
    """When the top score is shared, no player is named as the winner."""
    game, _ = _start_game(monkeypatch, target_score=5)
    game.players[0].score = 5
    game.players[1].score = 5
    game.players[2].score = 1

    game.finish_game()
    result = game._last_game_result

    assert result.custom_data["winner_name"] is None
    assert result.custom_data["winner_score"] == 5
    rankings = game.get_rankings_for_rating(result)
    assert [set(group) for group in rankings] == [
        {game.players[0].id, game.players[1].id},
        {game.players[2].id},
    ]


def test_detailed_scores_do_not_reveal_the_secret_word(monkeypatch) -> None:
    """Detailed standings must not leak the secret word during play."""
    game, users = _start_game(monkeypatch)
    game._action_check_scores_detailed(game.players[0], "check_scores_detailed")

    items = users["Alice"].get_current_menu_items("transient_display")
    assert items is not None
    rendered = [item.text if hasattr(item, "text") else str(item) for item in items]
    assert all("Tiramisu" not in line for line in rendered)


def test_bots_play_a_full_game() -> None:
    """Bots can resolve clues, votes, and guesses until there is a winner."""
    game = ChameleonGame()
    game.options.target_score = 3
    host = Bot("BotAlice")
    game.initialize_lobby("BotAlice", host)
    game.add_player("BotBob", Bot("BotBob"))
    game.add_player("BotCara", Bot("BotCara"))

    random_state = random.getstate()
    random.seed(2026)
    try:
        game.on_start()
        for _ in range(20000):
            if game.status == "finished":
                break
            game.on_tick()
    finally:
        random.setstate(random_state)

    assert game.status == "finished"
    result = game._last_game_result
    assert len(result.player_results) == 3
    assert result.custom_data["winner_name"]


def test_serialization_round_trip(monkeypatch) -> None:
    """Round state survives a JSON round trip."""
    game, _ = _start_game(monkeypatch)
    _give_clues(game)

    loaded = ChameleonGame.from_json(game.to_json())
    loaded.rebuild_runtime_state()

    assert loaded.phase == "vote"
    assert loaded.round == 1
    assert loaded.chameleon_id == game.chameleon_id
    assert loaded.current_card == game.current_card
    assert loaded.clues == game.clues
    assert [player.score for player in loaded.players] == [player.score for player in game.players]


def test_every_locale_defines_the_same_chameleon_keys() -> None:
    """All locale files carry the same Chameleon message ids."""
    locales_dir = Path(__file__).resolve().parents[1] / "locales"

    def message_ids(path: Path) -> set[str]:
        ids: set[str] = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith(("#", " ", "\t")) or "=" not in line:
                continue
            ids.add(line.split("=", 1)[0].strip())
        return ids

    reference = message_ids(locales_dir / "en" / "chameleon.ftl")
    assert "game-name-chameleon" in reference
    assert "chameleon-secret-word" in reference

    for locale_dir in sorted(locales_dir.iterdir()):
        if not locale_dir.is_dir():
            continue
        locale_file = locale_dir / "chameleon.ftl"
        assert locale_file.is_file(), f"missing Chameleon locale for {locale_dir.name}"
        assert message_ids(locale_file) == reference, f"key mismatch in {locale_dir.name}"
