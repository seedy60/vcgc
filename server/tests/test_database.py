"""Tests for persistence.database.Database."""

import json

import pytest

from server.persistence.database import Database
from server.core.tables.table import Table, TableMember
from server.core.users.base import TrustLevel


@pytest.fixture
def db(tmp_path):
    database = Database(db_path=tmp_path / "test.db")
    database.connect()
    try:
        yield database
    finally:
        database.close()


def _insert_user(db: Database, username: str, trust=None, approved=1):
    cursor = db._conn.cursor()
    cursor.execute(
        "INSERT INTO users (username, password_hash, uuid, trust_level, approved) VALUES (?, ?, ?, ?, ?)",
        (username, "hash", f"uuid-{username}", trust, approved),
    )
    db._conn.commit()


def test_initialize_trust_levels_promotes_first_user(db):
    _insert_user(db, "owner", trust=None)

    promoted = db.initialize_trust_levels()

    assert promoted == "owner"
    cursor = db._conn.cursor()
    cursor.execute("SELECT trust_level FROM users WHERE username = ?", ("owner",))
    assert cursor.fetchone()[0] == TrustLevel.SERVER_OWNER.value


def test_initialize_trust_levels_defaults_to_user(db):
    _insert_user(db, "alice", trust=None)
    _insert_user(db, "bob", trust=None)

    promoted = db.initialize_trust_levels()

    assert promoted is None
    cursor = db._conn.cursor()
    cursor.execute("SELECT username, trust_level FROM users ORDER BY username")
    levels = {row[0]: row[1] for row in cursor.fetchall()}
    assert levels == {"alice": TrustLevel.USER.value, "bob": TrustLevel.USER.value}


def test_save_and_load_table_round_trip(db):
    table = Table(
        table_id="table-1",
        game_type="pig",
        host="host",
        members=[TableMember("host"), TableMember("spectator", is_spectator=True)],
        game_json=json.dumps({"state": "playing"}),
        status="playing",
    )

    db.save_table(table)
    loaded = db.load_table("table-1")

    assert loaded is not None
    assert loaded.table_id == table.table_id
    assert loaded.game_type == "pig"
    assert loaded.host == "host"
    assert loaded.status == "playing"
    assert [m.username for m in loaded.members] == ["host", "spectator"]
    assert loaded.members[1].is_spectator is True


def test_delete_all_tables_removes_saved_entries(db):
    table = Table(
        table_id="table-2",
        game_type="pig",
        host="host",
        members=[TableMember("host")],
    )

    db.save_table(table)
    assert db.load_table("table-2") is not None

    db.delete_all_tables()

    assert db.load_all_tables() == []


def test_save_user_table_and_get_list(db):
    rec1 = db.save_user_table(
        "player",
        "first",
        "pig",
        json.dumps({"state": 1}),
        json.dumps([{"username": "player"}]),
    )
    rec2 = db.save_user_table(
        "player",
        "second",
        "pig",
        json.dumps({"state": 2}),
        json.dumps([{"username": "player"}]),
    )

    saved = db.get_user_saved_tables("player")
    assert [record.save_name for record in saved] == [rec2.save_name, rec1.save_name]


def test_get_and_delete_saved_table(db):
    rec = db.save_user_table(
        "player",
        "snapshot",
        "pig",
        json.dumps({"state": 42}),
        json.dumps([{"username": "player"}]),
    )

    fetched = db.get_saved_table(rec.id)
    assert fetched is not None and fetched.save_name == "snapshot"

    db.delete_saved_table(rec.id)
    assert db.get_saved_table(rec.id) is None


def test_update_user_preferences_and_locale(db):
    _insert_user(db, "prefUser", trust=TrustLevel.USER.value, approved=1)
    prefs = json.dumps({"play_turn_sound": False})

    db.update_user_preferences("prefUser", prefs)
    db.update_user_locale("prefUser", "pl")

    cursor = db._conn.cursor()
    cursor.execute("SELECT preferences_json, locale FROM users WHERE username = ?", ("prefUser",))
    row = cursor.fetchone()
    assert row[0] == prefs
    assert row[1] == "pl"


def test_revoke_user_refresh_tokens_revokes_only_target(db):
    db.store_refresh_token("alice", "tok-a1", 100, 1)
    db.store_refresh_token("Alice", "tok-a2", 100, 1)
    db.store_refresh_token("bob", "tok-b1", 100, 1)

    db.revoke_user_refresh_tokens("alice", 50)

    assert db.get_refresh_token("tok-a1").revoked_at == 50
    assert db.get_refresh_token("tok-a2").revoked_at == 50
    assert db.get_refresh_token("tok-b1").revoked_at is None


def test_fluent_languages_default_empty(db):
    user = db.create_user("alice", "hash", approved=True)
    assert user.fluent_languages == []


def test_set_and_get_fluent_languages(db):
    db.create_user("alice", "hash", approved=True)
    db.set_user_fluent_languages("alice", ["en", "fr"])
    assert db.get_user_fluent_languages("alice") == ["en", "fr"]

    db.set_user_fluent_languages("alice", ["de"])
    assert db.get_user_fluent_languages("alice") == ["de"]


def test_fluent_languages_in_user_record(db):
    db.create_user("alice", "hash", approved=True)
    db.set_user_fluent_languages("alice", ["en", "es"])
    user = db.get_user("alice")
    assert user.fluent_languages == ["en", "es"]


def test_add_and_get_transcriber_assignments(db):
    db.create_user("alice", "hash", approved=True)
    assert db.add_transcriber_assignment("alice", "en") is True
    assert db.add_transcriber_assignment("alice", "fr") is True
    assert db.get_transcriber_languages("alice") == ["en", "fr"]


def test_get_transcribers_for_language(db):
    db.create_user("alice", "hash", approved=True)
    db.create_user("bob", "hash", approved=True)
    db.add_transcriber_assignment("alice", "en")
    db.add_transcriber_assignment("bob", "en")
    db.add_transcriber_assignment("alice", "fr")

    assert db.get_transcribers_for_language("en") == ["alice", "bob"]
    assert db.get_transcribers_for_language("fr") == ["alice"]
    assert db.get_transcribers_for_language("de") == []


def test_remove_transcriber_assignment(db):
    db.create_user("alice", "hash", approved=True)
    db.add_transcriber_assignment("alice", "en")
    assert db.remove_transcriber_assignment("alice", "en") is True
    assert db.get_transcriber_languages("alice") == []
    assert db.remove_transcriber_assignment("alice", "en") is False


def test_transcriber_cascade_on_user_delete(db):
    db.create_user("alice", "hash", approved=True)
    db.add_transcriber_assignment("alice", "en")
    db.add_transcriber_assignment("alice", "fr")
    db.delete_user("alice")
    # Assignments should be gone due to ON DELETE CASCADE
    cursor = db._conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM transcriber_assignments")
    assert cursor.fetchone()[0] == 0


def test_duplicate_transcriber_assignment(db):
    db.create_user("alice", "hash", approved=True)
    assert db.add_transcriber_assignment("alice", "en") is True
    assert db.add_transcriber_assignment("alice", "en") is False


def test_get_all_transcribers(db):
    db.create_user("alice", "hash", approved=True)
    db.create_user("bob", "hash", approved=True)
    db.add_transcriber_assignment("alice", "en")
    db.add_transcriber_assignment("alice", "fr")
    db.add_transcriber_assignment("bob", "de")
    result = db.get_all_transcribers()
    assert result == {"alice": ["en", "fr"], "bob": ["de"]}


def test_approve_and_delete_user(db):
    _insert_user(db, "pending", trust=TrustLevel.USER.value, approved=0)

    assert db.approve_user("pending") is True
    cursor = db._conn.cursor()
    cursor.execute("SELECT approved FROM users WHERE username = ?", ("pending",))
    assert cursor.fetchone()[0] == 1

    assert db.delete_user("pending") is True
    assert db.get_user("pending") is None


def test_get_unverified_users_and_mark_verified(db):
    db.create_user("alice", "hash", approved=True, email="alice@example.com")
    db.create_user(
        "bob", "hash", approved=True, email="bob@example.com", email_verified=True
    )
    db.create_user("carol", "hash", approved=True)

    assert [user.username for user in db.get_unverified_users()] == ["alice"]
    assert db.mark_email_verified("alice") is True
    assert db.get_unverified_users() == []
    alice = db.get_user("alice")
    assert alice is not None and alice.email_verified is True


def test_delete_user_completely_removes_associated_data(db):
    alice = db.create_user("alice", "hash", approved=True)
    bob = db.create_user("bob", "hash", approved=True)
    db.add_transcriber_assignment("alice", "en")
    db.create_email_token("alice", "reset", "token-hash", 9999999999, 100)
    db.store_refresh_token("alice", "refresh-token", 9999999999, 100)
    db.save_user_table(
        "alice",
        "snapshot",
        "pig",
        json.dumps({"state": 1}),
        json.dumps([{"username": "alice"}]),
    )
    db.set_player_rating(alice.uuid, "pig", 25.0, 8.0)
    shared_result = db.save_game_result(
        "pig",
        "2026-01-01T00:00:00",
        10,
        [
            (alice.uuid, "alice", False, False),
            (bob.uuid, "bob", False, False),
        ],
    )
    solo_result = db.save_game_result(
        "pig",
        "2026-01-02T00:00:00",
        10,
        [(alice.uuid, "alice", False, False)],
    )

    assert db.delete_user_completely("alice") is True

    cursor = db._conn.cursor()
    assert db.get_user("alice") is None
    cursor.execute("SELECT COUNT(*) FROM transcriber_assignments")
    assert cursor.fetchone()[0] == 0
    cursor.execute("SELECT COUNT(*) FROM email_tokens WHERE username = 'alice'")
    assert cursor.fetchone()[0] == 0
    cursor.execute("SELECT COUNT(*) FROM refresh_tokens WHERE username = 'alice'")
    assert cursor.fetchone()[0] == 0
    cursor.execute("SELECT COUNT(*) FROM saved_tables WHERE username = 'alice'")
    assert cursor.fetchone()[0] == 0
    cursor.execute("SELECT COUNT(*) FROM player_ratings WHERE player_id = ?", (alice.uuid,))
    assert cursor.fetchone()[0] == 0
    cursor.execute(
        "SELECT COUNT(*) FROM game_result_players WHERE player_id = ?", (alice.uuid,)
    )
    assert cursor.fetchone()[0] == 0
    cursor.execute("SELECT COUNT(*) FROM game_results WHERE id = ?", (solo_result,))
    assert cursor.fetchone()[0] == 0
    cursor.execute("SELECT COUNT(*) FROM game_results WHERE id = ?", (shared_result,))
    assert cursor.fetchone()[0] == 1

    assert db.delete_user_completely("alice") is False
