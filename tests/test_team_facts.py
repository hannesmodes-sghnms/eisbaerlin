"""Tests for league-relative preview facts (not just individual team stats)."""

from delstats.team_facts import TEAM_FACT_SPECS, build_league_team_facts


def _season_rows(goals_for=None, goals_against=None, games=None):
    goals_for = goals_for or [80, 70, 60, 50, 40, 30, 20, 10]
    goals_against = goals_against or [10, 20, 30, 40, 50, 60, 70, 80]
    games = games or [20] * len(goals_for)
    return [
        {
            "team_id": team_id,
            "games_played": games[team_id - 1],
            "goals_for": gf,
            "goals_against": ga,
            "pp_goals_for": 0,  # Equal zeros must never create a "Top 3".
        }
        for team_id, (gf, ga) in enumerate(zip(goals_for, goals_against), start=1)
    ]


def _flag(flags, metric):
    return next((flag for flag in flags if flag["key"] == metric), None)


def test_league_flags_include_top_and_bottom_three_on_normalized_stats():
    result = build_league_team_facts(_season_rows())

    assert result["league_size"] == 8
    assert result["min_games"] == 14
    assert result["metrics_analyzed"] == len(TEAM_FACT_SPECS)

    first = result["by_team"][1]
    last = result["by_team"][8]

    assert _flag(first, "goals_for_per_game")["tier"] == "top3"
    assert _flag(first, "goals_for_per_game")["rank"] == 1
    assert _flag(first, "goals_against_per_game")["tier"] == "top3"
    assert _flag(first, "goal_diff_per_game")["tier"] == "top3"

    assert _flag(last, "goals_for_per_game")["tier"] == "bottom3"
    assert _flag(last, "goals_for_per_game")["rank"] == 8
    assert _flag(last, "goals_against_per_game")["tier"] == "bottom3"
    assert _flag(last, "goal_diff_per_game")["tier"] == "bottom3"
    assert _flag(first, "pp_goals_for_per_game") is None


def test_ties_on_third_place_are_shared_and_not_arbitrarily_broken():
    rows = _season_rows(goals_for=[90, 80, 70, 70, 60, 50, 40, 30])
    result = build_league_team_facts(rows)
    third = _flag(result["by_team"][3], "goals_for_per_game")
    fourth = _flag(result["by_team"][4], "goals_for_per_game")

    assert third["tier"] == fourth["tier"] == "top3"
    assert third["rank"] == fourth["rank"] == 3
    assert third["shared_rank"] is fourth["shared_rank"] is True


def test_games_played_cutoff_prevents_undersampled_team_flags():
    rows = _season_rows(games=[20, 20, 20, 20, 20, 20, 20, 2])
    result = build_league_team_facts(rows)

    assert result["league_size"] == 7
    assert result["min_games"] == 14
    assert 8 not in result["by_team"]
    assert _flag(result["by_team"][1], "goals_for_per_game") is not None


def test_rate_ranking_uses_unrounded_values_not_raw_totals():
    rows = _season_rows(
        goals_for=[80, 71, 61, 51, 41, 31, 21, 10],
        games=[20, 17, 20, 20, 20, 20, 20, 20],
    )
    result = build_league_team_facts(rows)
    # 71 goals in 17 games is a better attack rate than 80 in 20 games.
    assert _flag(result["by_team"][2], "goals_for_per_game")["rank"] == 1
    assert _flag(result["by_team"][1], "goals_for_per_game")["rank"] == 2


def test_missing_values_are_not_zero_and_small_leagues_do_not_get_extremes():
    rows = _season_rows()
    rows[0]["goals_for"] = None
    result = build_league_team_facts(rows)

    assert _flag(result["by_team"][1], "goals_for_per_game") is None
    assert _flag(result["by_team"][1], "goals_against_per_game") is not None
    assert build_league_team_facts(_season_rows()[:6])["by_team"][1] == []


def test_percentages_and_per_game_rates_do_not_mix_units():
    rows = _season_rows()
    for i, row in enumerate(rows):
        row["corsi_5v5_pct"] = 57.0 - i
        row["time_leading_s"] = 24000 - i * 1200
    result = build_league_team_facts(rows)

    pct = _flag(result["by_team"][1], "corsi_5v5_pct")
    leading = _flag(result["by_team"][1], "time_leading_per_game_s")
    assert pct["kind"] == "percent"
    assert pct["value"] == 57.0
    assert leading["kind"] == "time"
    assert leading["value"] == 1200
