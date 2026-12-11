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
    # PP%/PK% require real opportunity denominators, not just PP goals.
    # Opportunity counts are reconstructed from the DEL penalty event intervals.
    TeamFactSpec("pp_pct", "PP% (rekonstr.)", "Special Teams", "pp_pct_reconstructed", True,
                 "höchste Powerplay-Erfolgsquote", "niedrigste Powerplay-Erfolgsquote",
                 kind="percent", per_game=False),
    TeamFactSpec("pk_pct", "PK% (rekonstr.)", "Special Teams", "pk_pct_reconstructed", True,
                 "höchste Unterzahl-Erfolgsquote", "niedrigste Unterzahl-Erfolgsquote",
                 kind="percent", per_game=False),
    TeamFactSpec("pp_situations_per_game", "Überzahlsituationen / Spiel", "Special Teams", "pp_situations", True,
                 "meiste rekonstruierte Überzahlsituationen", "wenigste rekonstruierte Überzahlsituationen"),
    TeamFactSpec("pk_situations_per_game", "Unterzahlsituationen / Spiel", "Special Teams", "pk_situations", False,
                 "wenigste rekonstruierte Unterzahlsituationen", "meiste rekonstruierte Unterzahlsituationen"),
    TeamFactSpec("two_min_penalties_per_game", "2-Min.-Strafen / Spiel", "Disziplin", "two_min_penalties", False,
                 "wenigste Zwei-Minuten-Strafen", "meiste Zwei-Minuten-Strafen"),
    TeamFactSpec("pdo_all", "PDO alle Situationen", "Effizienz", "pdo_all", True,
                 "höchster PDO über alle Spielsituationen", "niedrigster PDO über alle Spielsituationen",
                 per_game=False),
    TeamFactSpec("slot_sog_for_per_game", "Slot Shots / Spiel", "Slot Shots", "slot_sog_for", True,
                 "meiste Schüsse aufs Tor aus dem Slot", "wenigste Schüsse aufs Tor aus dem Slot"),
    TeamFactSpec("slot_sog_against_per_game", "Gegner-Slot Shots / Spiel", "Slot Shots", "slot_sog_against", False,
                 "wenigste zugelassene Slot Shots", "meiste zugelassene Slot Shots"),
    TeamFactSpec("slot_sog_5v5_for_per_game", "Slot Shots 5v5 / Spiel", "Slot Shots", "slot_sog_5v5_for", True,
                 "meiste Slot Shots bei 5v5", "wenigste Slot Shots bei 5v5"),
    TeamFactSpec("slot_sog_5v5_against_per_game", "Gegner-Slot Shots 5v5 / Spiel", "Slot Shots", "slot_sog_5v5_against", False,
                 "wenigste zugelassene 5v5-Slot Shots", "meiste zugelassene 5v5-Slot Shots"),
    TeamFactSpec("forward_goals_per_game", "Stürmer-Tore / Spiel", "Scoring", "forward_goals", True,
                 "meiste Tore durch Stürmer", "wenigste Tore durch Stürmer"),
    TeamFactSpec("defense_goals_per_game", "Verteidiger-Tore / Spiel", "Scoring", "defense_goals", True,
                 "meiste Tore durch Verteidiger", "wenigste Tore durch Verteidiger"),
    TeamFactSpec("forward_points_per_game", "Stürmer-Punkte / Spiel", "Scoring", "forward_points", True,
                 "meiste Scorerpunkte durch Stürmer", "wenigste Scorerpunkte durch Stürmer"),
    TeamFactSpec("defense_points_per_game", "Verteidiger-Punkte / Spiel", "Scoring", "defense_points", True,
                 "meiste Scorerpunkte durch Verteidiger", "wenigste Scorerpunkte durch Verteidiger"),
    TeamFactSpec("defense_points_share", "Verteidiger-Anteil Punkte", "Scoring", "defense_points_share", True,
                 "größter Verteidigeranteil am Scoring", "geringster Verteidigeranteil am Scoring",
                 kind="percent", per_game=False),
    TeamFactSpec("primary_points_per_game", "Primary Scoring (Top 6) / Spiel", "Scoring", "primary_points", True,
                 "höchstes Scoring der sechs punktbesten Spieler", "niedrigstes Scoring der sechs punktbesten Spieler"),
    TeamFactSpec("secondary_points_per_game", "Secondary Scoring (Rest) / Spiel", "Scoring", "secondary_points", True,
                 "meiste Scorerpunkte außerhalb der Top 6", "wenigste Scorerpunkte außerhalb der Top 6"),
    TeamFactSpec("secondary_points_share", "Secondary-Scoring-Anteil", "Scoring", "secondary_points_share", True,
                 "größter Scoringanteil jenseits der Top 6", "geringster Scoringanteil jenseits der Top 6",
                 kind="percent", per_game=False),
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
    *,
    comparison_team_id: int | None = None,
) -> dict[str, Any]:
    """Return all qualifying top/bottom-three flags, without picking any opponent.

    A team must have >=5 games and >=70% of the most-played team's games.
    For a meaningful league comparison at least seven teams and six distinct
    values per metric are required. Shared ranks at the cut-off are retained.
    When a comparison team is supplied, only flags with a valid baseline
    for that team are emitted, so every displayed flag has a direct comparator.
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

        ranks: dict[int, dict[str, Any]] = {}
        for team_id, value in measurements:
            # Rank #1 always means the statistically preferable direction:
            # many goals scored, but few goals conceded, for example.
            if spec.higher_is_better:
                better = sum(other > value for other in values)
                worse = sum(other < value for other in values)
            else:
                better = sum(other < value for other in values)
                worse = sum(other > value for other in values)
            ranks[team_id] = {
                "value": round(value, 3),
                "rank": 1 + better,
                "bottom_rank": 1 + worse,
                "shared_rank": sum(
                    isclose(other, value, rel_tol=0.0, abs_tol=1e-10)
                    for other in values
                ) > 1,
            }

        comparison = ranks.get(comparison_team_id) if comparison_team_id is not None else None
        if comparison_team_id is not None and comparison is None:
            # No misleading opponent-only flag if EBB has no usable value.
            continue
        for team_id, value in measurements:
            team_rank = ranks[team_id]
            if team_rank["rank"] <= 3:
                tier, context = "top3", spec.top_context
            elif team_rank["bottom_rank"] <= 3:
                tier, context = "bottom3", spec.bottom_context
            else:
                continue
            by_team[team_id].append({
                "key": spec.key,
                "label": spec.label,
                "category": spec.category,
                "tier": tier,
                "rank": team_rank["rank"],
                "league_size": len(measurements),
                "kind": spec.kind,
                "value": team_rank["value"],
                "context": context,
                "shared_rank": team_rank["shared_rank"],
                "comparison_value": comparison["value"] if comparison else None,
                "comparison_rank": comparison["rank"] if comparison else None,
                "comparison_shared_rank": comparison["shared_rank"] if comparison else False,
            })
    for flags in by_team.values():
        flags.sort(key=lambda flag: (flag["tier"] != "top3", flag["rank"], flag["key"]))
    return meta
