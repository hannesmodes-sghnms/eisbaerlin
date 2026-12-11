"""Source aggregation for extended team facts (one pass per dashboard build).

All figures come from the already imported season DuckDB. Special-teams
opportunities are reconstructed from the DEL event-feed penalty start/end
timestamps; they are not claimed to be league-official PP/PK denominators.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Any


def _rows(con: Any, query: str) -> list[dict[str, Any]]:
    cursor = con.execute(query)
    names = [col[0] for col in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


@dataclass(frozen=True)
class PenaltySpan:
    team_id: int
    start: int
    end: int


def _penalty_spans(rows: list[dict[str, Any]]) -> list[PenaltySpan]:
    spans: list[PenaltySpan] = []
    for row in rows:
        try:
            team_id = int(row["team_id"])
            duration = int(row["penalty_duration_s"] or 0)
            start = int(row["game_time_s"])
        except (KeyError, TypeError, ValueError):
            continue
        # Ten-minute misconducts (600s) and game misconducts (1200s) do not
        # create a manpower advantage by themselves.
        if duration not in (120, 240, 300):
            continue
        raw = row.get("raw_json") or {}
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                raw = {}
        data = (raw.get("data") or {}) if isinstance(raw, dict) else {}
        time_info = data.get("time") or {}
        start = int(((time_info.get("from") or {}).get("scoreboardTime")) or start)
        reported_end = (time_info.get("to") or {}).get("scoreboardTime")
        end = int(reported_end) if reported_end is not None else start + duration
        if end <= start:
            continue
        if duration == 240:
            # Double-minor: two consecutive 2-minute units and, consequently,
            # potentially two PP situations. A shortened feed end is honored.
            midpoint = min(start + 120, end)
            spans.append(PenaltySpan(team_id, start, midpoint))
            if midpoint < end:
                spans.append(PenaltySpan(team_id, midpoint, end))
        else:
            spans.append(PenaltySpan(team_id, start, end))
    return spans


def reconstruct_special_team_situations(
    home_team_id: int,
    away_team_id: int,
    penalties: list[dict[str, Any]],
) -> dict[int, dict[str, int]]:
    """Count distinct non-coincidental advantage situations.

    Both simultaneously penalized teams cancel out; 5-on-3 and double-minor
    segments can create more than one situation. PP goals are reflected in the
    DEL feed's actual penalty end timestamp. The definition is deliberately
    named *reconstructed* and may differ from the official game sheet.
    """
    team_ids = (int(home_team_id), int(away_team_id))
    result = {tid: {"pp_situations": 0, "pk_situations": 0} for tid in team_ids}
    spans = [span for span in _penalty_spans(penalties) if span.team_id in team_ids]
    times = sorted({t for span in spans for t in (span.start, span.end)})
    previous_advantage: int | None = None

    for idx, now in enumerate(times[:-1]):
        if times[idx + 1] <= now:
            continue
        active = {tid: 0 for tid in team_ids}
        for span in spans:
            if span.start <= now < span.end:
                active[span.team_id] += 1
        home, away = team_ids
        if active[home] == active[away]:
            previous_advantage = None
            continue
        advantage = home if active[home] < active[away] else away
        short = away if advantage == home else home
        newly_short = sum(span.team_id == short and span.start == now for span in spans)
        newly_adv = sum(span.team_id == advantage and span.start == now for span in spans)

        if advantage != previous_advantage:
            # Entering an advantage, including a new one after a 4v4 interval.
            opportunities = max(1, active[short] - active[advantage])
        else:
            # A second minor while already at 5v4 creates another PP chance.
            # A replacement minor exactly when the first ends also counts.
            opportunities = max(0, newly_short - newly_adv)
        result[advantage]["pp_situations"] += opportunities
        result[short]["pk_situations"] += opportunities
        previous_advantage = advantage

    return result


def enrich_team_fact_rows(con: Any, season_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Append derived season metrics without mutating the DuckDB schema."""
    rows = [dict(row) for row in season_rows]
    if not rows:
        return rows
    by_team = {int(row["team_id"]): row for row in rows}

    # Team scoring: official DEL roster position, *not* on-ice flexible role.
    scorer_rows = _rows(
        con,
        """SELECT team_id, player_id, any_value(position) AS position,
                  sum(goals) AS goals, sum(points) AS points
           FROM player_game_stats
           WHERE player_id IS NOT NULL
           GROUP BY team_id, player_id""",
    )
    players: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for player in scorer_rows:
        players[int(player["team_id"])].append(player)

    # Count on-target SLOT shots separately from all slot *attempts*.
    slot_rows = _rows(
        con,
        """SELECT s.match_id, s.team_id,
                  count(*) FILTER (WHERE s.shot_zone='SLOT'
                    AND s.result IN ('on_goal', 'goal')) AS slot_sog,
                  count(*) FILTER (WHERE s.shot_zone='SLOT'
                    AND s.result IN ('on_goal', 'goal')
                    AND c.manpower='5v5') AS slot_sog_5v5,
                  count(*) FILTER (WHERE s.result='goal') AS goals_from_shots,
                  count(*) FILTER (WHERE s.result IN ('on_goal', 'goal')) AS sog_from_shots
           FROM shots s
           LEFT JOIN shot_context c USING (match_id, shot_id)
           GROUP BY s.match_id, s.team_id""",
    )
    slot_match_team = {
        (int(row["match_id"]), int(row["team_id"])): row for row in slot_rows
    }
    for match in _rows(con, "SELECT match_id, team_id, opponent_team_id FROM team_game_stats"):
        team_id = int(match["team_id"])
        row = by_team.get(team_id)
        if row is None:
            continue
        match_id = int(match["match_id"])
        opp_id = int(match["opponent_team_id"])
        own = slot_match_team.get((match_id, team_id)) or {}
        opp = slot_match_team.get((match_id, opp_id)) or {}
        for dest, source in (
            ("slot_sog_for", own.get("slot_sog")),
            ("slot_sog_against", opp.get("slot_sog")),
            ("slot_sog_5v5_for", own.get("slot_sog_5v5")),
            ("slot_sog_5v5_against", opp.get("slot_sog_5v5")),
            ("goals_from_shots_for", own.get("goals_from_shots")),
            ("goals_from_shots_against", opp.get("goals_from_shots")),
            ("sog_from_shots_for", own.get("sog_from_shots")),
            ("sog_from_shots_against", opp.get("sog_from_shots")),
        ):
            row[dest] = int(row.get(dest) or 0) + int(source or 0)

    penalties_by_match: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for penalty in _rows(
        con,
        """SELECT match_id, team_id, game_time_s, penalty_duration_s, raw_json
           FROM events WHERE event_type='penalty' AND team_id IS NOT NULL
           ORDER BY match_id, game_time_s, sequence""",
    ):
        match_id = int(penalty["match_id"])
        penalties_by_match[match_id].append(penalty)
        team_row = by_team.get(int(penalty["team_id"]))
        if team_row is None:
            continue
        duration = int(penalty.get("penalty_duration_s") or 0)
        if duration in (120, 240):
            team_row["two_min_penalties"] = int(team_row.get("two_min_penalties") or 0) + duration // 120

    for game in _rows(con, "SELECT match_id, home_team_id, away_team_id FROM matches"):
        match_id = int(game["match_id"])
        if not (int(game["home_team_id"]) in by_team and int(game["away_team_id"]) in by_team):
            continue
        situations = reconstruct_special_team_situations(
            int(game["home_team_id"]),
            int(game["away_team_id"]),
            penalties_by_match.get(match_id, []),
        )
        for team_id, item in situations.items():
            team_row = by_team[team_id]
            for key, amount in item.items():
                team_row[key] = int(team_row.get(key) or 0) + amount

    for team_id, row in by_team.items():
        team_players = sorted(
            players.get(team_id, []),
            key=lambda p: (-int(p.get("points") or 0), -int(p.get("goals") or 0), int(p["player_id"])),
        )
        primary = team_players[:6]
        secondary = team_players[6:]
        primary_points = sum(int(p.get("points") or 0) for p in primary)
        secondary_points = sum(int(p.get("points") or 0) for p in secondary)
        all_points = primary_points + secondary_points

        def total(role: str, field: str) -> int:
            return sum(
                int(p.get(field) or 0) for p in team_players
                if str(p.get("position") or "").upper() == role
            )

        row.update({
            "primary_points": primary_points,
            "secondary_points": secondary_points,
            "secondary_points_share": secondary_points * 100.0 / all_points if all_points else None,
            "forward_goals": total("FO", "goals"),
            "defense_goals": total("DE", "goals"),
            "forward_points": total("FO", "points"),
            "defense_points": total("DE", "points"),
            "defense_points_share": (
                total("DE", "points") * 100.0
                / (total("DE", "points") + total("FO", "points"))
                if total("DE", "points") + total("FO", "points") else None
            ),
        })
        gp = int(row.get("games_played") or 0)
        pp_chances = int(row.get("pp_situations") or 0)
        pk_chances = int(row.get("pk_situations") or 0)
        pp_goals = int(row.get("pp_goals_for") or 0)
        pp_against = int(row.get("pp_goals_against") or 0)
        # A few DEL goal/penalty feeds may contradict each other. Do not rank
        # percentages if the reconstructed denominator cannot explain goals.
        row["pp_pct_reconstructed"] = (
            pp_goals * 100.0 / pp_chances
            if pp_chances >= 10 and pp_goals <= pp_chances else None
        )
        row["pk_pct_reconstructed"] = (
            (1 - pp_against / pk_chances) * 100.0
            if pk_chances >= 10 and pp_against <= pk_chances else None
        )
        # Use the same shot feed for shooting and save percentages. Official
        # event goals can include shootout winners, which should not enter PDO.
        sog_for = int(row.get("sog_from_shots_for") or 0)
        sog_against = int(row.get("sog_from_shots_against") or 0)
        gf = int(row.get("goals_from_shots_for") or 0)
        ga = int(row.get("goals_from_shots_against") or 0)
        row["pdo_all"] = (
            gf * 100.0 / sog_for + (1 - ga / sog_against) * 100.0
            if sog_for > 0 and sog_against > 0 and gf <= sog_for and ga <= sog_against
            else None
        )
    return rows
