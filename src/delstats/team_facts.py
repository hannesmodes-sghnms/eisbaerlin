"""League-relative, opponent-facing team facts from the completed DEL games.

Rankings use the same team_season_stats view as the dashboard. Per-game rates
are calculated before rounding; missing source values are never treated as zero.
DEL Insight is intentionally excluded because its team coverage may be partial.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import ceil, isclose, isfinite
from typing import Any


@dataclass(frozen=True)
class TeamFactSpec:
    key: str
    label: str
    category: str
    source: str
    higher_is_better: bool
    top_context: str
    bottom_context: str
    kind: str = "decimal"
    per_game: bool = True


TEAM_FACT_SPECS: tuple[TeamFactSpec, ...] = (
    TeamFactSpec("goals_for_per_game", "Tore / Spiel", "Offensive", "goals_for", True,
                 "meiste Tore pro Spiel", "wenigste Tore pro Spiel"),
    TeamFactSpec("goals_against_per_game", "Gegentore / Spiel", "Defensive", "goals_against", False,
                 "wenigste Gegentore pro Spiel", "meiste Gegentore pro Spiel"),
    TeamFactSpec("goal_diff_per_game", "Tordifferenz / Spiel", "Bilanz", "goal_diff", True,
                 "beste Tordifferenz pro Spiel", "schwächste Tordifferenz pro Spiel"),
    TeamFactSpec("corsi_5v5_pct", "Corsi-Anteil 5v5", "Spielkontrolle", "corsi_5v5_pct", True,
                 "höchster Corsi-Anteil bei 5v5", "niedrigster Corsi-Anteil bei 5v5",
                 kind="percent", per_game=False),
    TeamFactSpec("shots_on_goal_for_per_game", "Schüsse aufs Tor / Spiel", "Offensive", "shots_on_goal_for", True,
                 "meiste Schüsse aufs Tor pro Spiel", "wenigste Schüsse aufs Tor pro Spiel"),
    TeamFactSpec("shots_on_goal_against_per_game", "Gegner-SOG / Spiel", "Defensive", "shots_on_goal_against", False,
                 "wenigste zugelassene Schüsse aufs Tor", "meiste zugelassene Schüsse aufs Tor"),
    TeamFactSpec("slot_5v5_for_per_game", "Slotversuche 5v5 / Spiel", "Spielkontrolle", "slot_attempts_5v5_for", True,
                 "meiste eigene Slotversuche bei 5v5", "wenigste eigene Slotversuche bei 5v5"),
    TeamFactSpec("slot_5v5_against_per_game", "Gegner-Slotversuche 5v5 / Spiel", "Defensive", "slot_attempts_5v5_against", False,
                 "wenigste zugelassene 5v5-Slotversuche", "meiste zugelassene 5v5-Slotversuche"),
    TeamFactSpec("shooting_pct_5v5", "Schussquote 5v5", "Effizienz", "shooting_pct_5v5", True,
                 "höchste Schussquote bei 5v5", "niedrigste Schussquote bei 5v5",
                 kind="percent", per_game=False),
    TeamFactSpec("save_pct_5v5", "Fangquote 5v5", "Effizienz", "save_pct_5v5", True,
                 "höchste Team-Fangquote bei 5v5", "niedrigste Team-Fangquote bei 5v5",
                 kind="percent", per_game=False),
    TeamFactSpec("pdo_5v5", "PDO 5v5", "Effizienz", "pdo_5v5", True,
                 "höchster 5v5-PDO", "niedrigster 5v5-PDO",
                 per_game=False),
    TeamFactSpec("pp_goals_for_per_game", "Powerplay-Tore / Spiel", "Special Teams", "pp_goals_for", True,
                 "meiste Powerplay-Tore pro Spiel", "wenigste Powerplay-Tore pro Spiel"),
    TeamFactSpec("pp_goals_against_per_game", "PP-Gegentore / Spiel", "Special Teams", "pp_goals_against", False,
                 "wenigste Gegentore im gegnerischen Powerplay", "meiste Gegentore im gegnerischen Powerplay"),
    TeamFactSpec("time_leading_per_game_s", "Führungszeit / Spiel", "Spielverlauf", "time_leading_s", True,
                 "längste Führungszeit pro Spiel", "kürzeste Führungszeit pro Spiel", kind="time"),
    TeamFactSpec("time_trailing_per_game_s", "Rückstandszeit / Spiel", "Spielverlauf", "time_trailing_s", False,
                 "kürzeste Rückstandszeit pro Spiel", "längste Rückstandszeit pro Spiel", kind="time"),
)


def _stat_value(row: dict[str, Any], spec: TeamFactSpec) -> float | None:
    games = int(row.get("games_played") or 0)
    if games <= 0:
        return None
    if spec.source == "goal_diff":
        goals_for, goals_against = row.get("goals_for"), row.get("goals_against")
        if goals_for is None or goals_against is None:
            return None
        raw = float(goals_for) - float(goals_against)
    else:
        raw = row.get(spec.source)
        if raw is None:
            return None
        raw = float(raw)
    value = raw / games if spec.per_game else raw
    return value if isfinite(value) else None


def build_league_team_facts(
    season_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return all qualifying top/bottom-three flags, without picking any opponent.

    A team must have >=5 games and >=70% of the most-played team's games.
    For a meaningful league comparison at least seven teams and six distinct
    values per metric are required. Shared ranks at the cut-off are retained.
    """
    eligible_rows = [row for row in season_rows if int(row.get("games_played") or 0) > 0]
    max_games = max((int(row["games_played"]) for row in eligible_rows), default=0)
    min_games = max(5, ceil(max_games * 0.70))
    eligible = [
        row for row in eligible_rows
        if int(row["games_played"]) >= min_games and row.get("team_id") is not None
    ]
    n_teams = len(eligible)
    by_team: dict[int, list[dict[str, Any]]] = {
        int(row["team_id"]): [] for row in eligible
    }
    meta = {
        "league_size": n_teams,
        "min_games": min_games,
        "metrics_analyzed": len(TEAM_FACT_SPECS),
        "by_team": by_team,
    }
    if n_teams < 7:
        return meta

    for spec in TEAM_FACT_SPECS:
        measurements = [
            (int(row["team_id"]), value)
            for row in eligible
            if (value := _stat_value(row, spec)) is not None
        ]
        if len(measurements) < 7:
            continue
        values = [value for _team_id, value in measurements]
        if len(set(values)) < 6:
            # Excessively tied values (e.g. everyone has zero SH goals)
            # should not generate artificial "top-three" stories.
            continue
        for team_id, value in measurements:
            # Rank #1 always means the statistically preferable direction:
            # many goals scored, but few goals conceded, for example.
            if spec.higher_is_better:
                better = sum(other > value for other in values)
                worse = sum(other < value for other in values)
            else:
                better = sum(other < value for other in values)
                worse = sum(other > value for other in values)
            top_rank, bottom_rank = 1 + better, 1 + worse
            if top_rank <= 3:
                tier, context = "top3", spec.top_context
            elif bottom_rank <= 3:
                tier, context = "bottom3", spec.bottom_context
            else:
                continue
            tied = sum(1 for other in values if isclose(other, value, rel_tol=0.0, abs_tol=1e-10)) > 1
            by_team[team_id].append({
                "key": spec.key,
                "label": spec.label,
                "category": spec.category,
                "tier": tier,
                "rank": top_rank,
                "league_size": len(measurements),
                "kind": spec.kind,
                "value": round(value, 3),
                "context": context,
                "shared_rank": tied,
            })
    for flags in by_team.values():
        flags.sort(key=lambda flag: (flag["tier"] != "top3", flag["rank"], flag["key"]))
    return meta
