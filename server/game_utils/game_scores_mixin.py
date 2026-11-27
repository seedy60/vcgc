"""Mixin providing score checking actions for games."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..games.base import Player
    from server.core.users.base import User
    from .teams import TeamManager

from ..messages.localization import Localization


class GameScoresMixin:
    """Provide shared score/turn actions.

    Expected Game attributes:
        current_player: Player | None.
        team_manager: TeamManager.
        players: list[Player].
        get_user(player) -> User | None.
        status_box(player, lines).
    """

    def _action_whose_turn(self, player: "Player", action_id: str) -> None:
        """Announce whose turn it is."""
        user = self.get_user(player)
        if user:
            current = self.current_player
            if current:
                user.speak_l("game-turn-start", player=current.name)
            else:
                user.speak_l("game-no-turn")

    def _action_whos_at_table(self, player: "Player", action_id: str) -> None:
        """Announce who is at the table."""
        user = self.get_user(player)
        if not user:
            return
        players = [p.name for p in self.players if not p.is_spectator]
        spectators = [p.name for p in self.players if p.is_spectator]
        count = len(players)
        if count == 0:
            user.speak_l("table-no-players")
            return
        names = Localization.format_list_and(user.locale, players)
        key = "table-players-one" if count == 1 else "table-players-many"
        user.speak_l(key, count=count, players=names)
        if spectators:
            spectator_names = Localization.format_list_and(user.locale, spectators)
            user.speak_l("table-spectators", spectators=spectator_names)

    def _score_target_label(self, locale: str) -> str | None:
        """Return the localized target/winning-score option label, if any.

        Reusing each game's option metadata keeps the wording and value type
        correct for games that call it "target score" versus "winning score".
        """
        options = getattr(self, "options", None)
        get_option_metas = getattr(options, "get_option_metas", None)
        if options is None or not callable(get_option_metas):
            return None

        try:
            option_metas = get_option_metas()
        except (AttributeError, TypeError, ValueError):
            return None
        if not isinstance(option_metas, dict):
            return None

        for option_name in (
            "winning_score",
            "target_score",
            "score_to_win",
            "target_points",
        ):
            meta = option_metas.get(option_name)
            value = getattr(options, option_name, None)
            if meta is None or isinstance(value, bool) or not isinstance(value, int):
                continue
            try:
                return meta.get_label(locale, value)
            except (AttributeError, TypeError, ValueError):
                return f"{option_name.replace('_', ' ').title()}: {value}"
        return None

    def _action_check_scores(self, player: "Player", action_id: str) -> None:
        """Announce the winning score and current scores briefly."""
        user = self.get_user(player)
        if not user:
            return

        target_label = self._score_target_label(user.locale)
        if target_label:
            user.speak(target_label)

        if self.team_manager.teams:
            user.speak(self.team_manager.format_scores_brief(user.locale))
        else:
            user.speak_l("no-scores-available")

    def _action_check_scores_detailed(self, player: "Player", action_id: str) -> None:
        """Show the winning score and detailed scores in a status box."""
        user = self.get_user(player)
        if not user:
            return

        lines = []
        target_label = self._score_target_label(user.locale)
        if target_label:
            lines.append(target_label)

        if self.team_manager.teams:
            lines.extend(self.team_manager.format_scores_detailed(user.locale))
        else:
            lines.append(Localization.get(user.locale, "no-scores-available"))
        self.status_box(player, lines)
