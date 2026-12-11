"""Reconstructed DEL penalty and scoring source checks for league team facts."""
import json

import duckdb
import pytest

from delstats.team_fact_sources import (
    enrich_team_fact_rows,
    reconstruct_special_team_situations,
)


def penalty(team, start, end, duration=120):
    return {
        "team_id": team,
        "game_time_s": start,
        "penalty_duration_s": duration,
        "raw_json": json.dumps({
            "data": {"time": {
                "from": {"scoreboardTime": start},
                "to": {"scoreboardTime": end},
            }},
        }),
    }


@pytest.mark.parametrize(
    ("penalties", "home_pp", "away_pp"),
    [
        ([penalty(1, 100, 220)], 0, 1),
        ([penalty(1, 100, 220), penalty(2, 100, 220)], 0, 0),
        ([penalty(1, 100, 220), penalty(1, 120, 240)], 0, 2),
        ([penalty(1, 100, 340, 240)], 0, 2),
        ([penalty(1, 100, 150)], 0, 1),  # PP goal ended the minor early.
        ([penalty(1, 100, 400, 300)], 0, 1),
        ([penalty(1, 100, 700, 600)], 0, 0),  # misconduct only
        ([penalty(1, 100, 220), penalty(2, 320, 440)], 1, 1),
    ],
)
def test_powerplay_situations_respect_actual_penalty_intervals(penalties, home_pp, away_pp):
    result = reconstruct_special_team_situations(1, 2, penalties)
    assert result[1]["pp_situations"] == home_pp
    assert result[2]["pp_situations"] == away_pp
    assert result[1]["pk_situations"] == away_pp
    assert result[2]["pk_situations"] == home_pp


def test_source_enrichment_calculates_slot_sog_penalties_and_top_six_scoring():
    con = duckdb.connect(":memory:")
    try:
        con.execute("""
            CREATE TABLE player_game_stats (
                team_id INT, player_id INT, position VARCHAR, goals INT, points INT
            );
            CREATE TABLE shots (
                match_id INT, shot_id INT, team_id INT,
                shot_zone VARCHAR, result VARCHAR
            );
            CREATE TABLE shot_context (
                match_id INT, shot_id INT, manpower VARCHAR
            );
            CREATE TABLE team_game_stats (
                match_id INT, team_id INT, opponent_team_id INT
            );
            CREATE TABLE events (
                match_id INT, team_id INT, game_time_s INT,
                penalty_duration_s INT, raw_json VARCHAR,
                event_type VARCHAR, sequence INT
            );
            CREATE TABLE matches (
                match_id INT, home_team_id INT, away_team_id INT
            );
        """)
        for idx, points in enumerate((10, 9, 8, 7, 6, 5, 4, 3), start=1):
            con.execute(
                "INSERT INTO player_game_stats VALUES (1, ?, ?, 1, ?)",
                [idx, "DE" if idx > 6 else "FO", points],
            )
        for shot_id, team_id, zone, result, manpower in (
            (1, 1, "SLOT", "goal", "5v5"),
            (2, 1, "SLOT", "on_goal", "5v5"),
            (3, 1, "OUTSIDE", "missed", "5v5"),
            (4, 2, "SLOT", "goal", "5v5"),
            (5, 2, "OUTSIDE", "on_goal", "5v5"),
        ):
            con.execute("INSERT INTO shots VALUES (42, ?, ?, ?, ?)", [shot_id, team_id, zone, result])
            con.execute("INSERT INTO shot_context VALUES (42, ?, ?)", [shot_id, manpower])
        con.execute("INSERT INTO matches VALUES (42, 1, 2)")
        con.execute("INSERT INTO team_game_stats VALUES (42, 1, 2), (42, 2, 1)")
        for idx, (tid, start, end) in enumerate(((1, 100, 220), (2, 300, 420)), start=1):
            raw = penalty(tid, start, end)
            con.execute(
                "INSERT INTO events VALUES (42, ?, ?, 120, ?, 'penalty', ?)",
                [tid, start, raw["raw_json"], idx],
            )
        rows = enrich_team_fact_rows(con, [
            {"team_id": 1, "games_played": 1, "goals_for": 2, "goals_against": 1,
             "shots_on_goal_for": 2, "shots_on_goal_against": 2,
             "pp_goals_for": 1, "pp_goals_against": 0},
            {"team_id": 2, "games_played": 1, "goals_for": 1, "goals_against": 2,
             "shots_on_goal_for": 2, "shots_on_goal_against": 2,
             "pp_goals_for": 0, "pp_goals_against": 1},
        ])
        by_team = {row["team_id"]: row for row in rows}
        home = by_team[1]
        assert home["primary_points"] == 45
        assert home["secondary_points"] == 7
        assert home["defense_points"] == 7
        assert home["forward_points"] == 45
        assert home["secondary_points_share"] == pytest.approx(7 / 52 * 100)
        assert home["slot_sog_for"] == 2
        assert home["slot_sog_against"] == 1
        assert home["slot_sog_5v5_for"] == 2
        assert home["two_min_penalties"] == 1
        assert home["pp_situations"] == 1
        assert home["pk_situations"] == 1
        assert home["pp_pct_reconstructed"] is None  # minimum 10 chances
        # PDO must use shot-feed goals (1), NOT 2 official events including
        # e.g. a shootout winner.
        assert home["pdo_all"] == pytest.approx(100.0)
    finally:
        con.close()
