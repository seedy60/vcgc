"""Table manager for tracking all active tables."""

from typing import TYPE_CHECKING, Any
import uuid

from server.game_utils.game_status import GameStatus

from .table import Table

if TYPE_CHECKING:
    from server.core.users.base import User


class TableManager:
    """Manage all active tables on the server."""

    def __init__(self):
        """Initialize the table registry."""
        self._tables: dict[str, Table] = {}
        self._server: Any = None  # Reference to server for destroy/save notifications

    def create_table(
        self,
        game_type: str,
        host_username: str,
        host_user: "User",
    ) -> Table:
        """Create a new table and add the host as a member.

        Args:
            game_type: Game type identifier.
            host_username: Username of the host.
            host_user: Host User instance.

        Returns:
            Newly created Table instance.
        """
        table_id = str(uuid.uuid4())[:8]
        table = Table(
            table_id=table_id,
            game_type=game_type,
            host=host_username,
        )
        table._manager = self
        table._server = self._server
        if self._server:
            table._db = self._server._db
        table.add_member(host_username, host_user, as_spectator=False)
        self._tables[table_id] = table
        return table

    def get_table(self, table_id: str) -> Table | None:
        """Get a table by ID."""
        return self._tables.get(table_id)

    def remove_table(self, table_id: str) -> None:
        """Remove a table by id."""
        self._tables.pop(table_id, None)

    def get_all_tables(self) -> list[Table]:
        """Get all tables."""
        return list(self._tables.values())

    def get_tables_by_type(self, game_type: str) -> list[Table]:
        """Get all tables of a specific game type."""
        return [t for t in self._tables.values() if t.game_type == game_type]

    def get_waiting_tables(self, game_type: str | None = None) -> list[Table]:
        """Get tables that can accept new players.

        A table is not joinable once its game finished. ``finish_game()``
        updates the table status, so finished tables normally drop out through
        the status check alone; the game check is a fallback for tables
        restored from older saves and for games that set their status directly.

        Args:
            game_type: Optional game type to filter by.

        Returns:
            Waiting tables whose game is still live.
        """
        tables = self._tables.values()
        if game_type:
            tables = [t for t in tables if t.game_type == game_type]
        return [
            t
            for t in tables
            if t.status == GameStatus.WAITING
            and not (
                t.game
                and (
                    t.game.status == GameStatus.FINISHED
                    or getattr(t.game, "_destroyed", False)
                )
            )
        ]

    def find_user_table(self, username: str) -> Table | None:
        """Find the table a user is currently in."""
        for table in self._tables.values():
            for member in table.members:
                if member.username == username:
                    return table
        return None

    def on_tick(self) -> None:
        """Tick all active tables and destroy empty ones."""
        for table in list(self._tables.values()):
            if not table.members:
                table.destroy()
                continue
            table.on_tick()

    def add_table(self, table: Table) -> None:
        """Add an existing table (e.g., loaded from database)."""
        table._manager = self
        table._server = self._server
        if self._server:
            table._db = self._server._db
        self._tables[table.table_id] = table

    def save_all(self) -> list[Table]:
        """Save all tables' game state and return them."""
        for table in self._tables.values():
            table.save_game_state()
        return list(self._tables.values())

    def on_table_destroy(self, table: Table) -> None:
        """Handle table destruction. Called by Table.destroy()."""
        self.remove_table(table.table_id)
        if self._server:
            self._server.on_table_destroy(table)
