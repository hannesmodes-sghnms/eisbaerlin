"""Regression tests for the hard-vs-soft dataset quality gate."""
from pathlib import Path
import runpy


evaluate_report = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts" / "validate_season.py")
)["evaluate_report"]


def _report_with_integrity(*, warnings=None, hard_failures=None):
    return {
        "pipeline": {
            "completed_matches": 1,
            "failed_downloads": 0,
            "import_errors": [],
        },
        "totals": {"matches": 1, "team_game_stats": 2},
        "on_ice_quality": {"low_confidence": 0},
        "integrity": {
            "warnings": warnings or [],
            "hard_failures": hard_failures or [],
        },
    }


def test_goals_5v5_vs_official_eq_is_non_blocking_warning():
    report = _report_with_integrity(
        warnings=[{
            "code": "five_on_five_vs_eq",
            "message": "shift-derived 5v5 goals exceed official event-feed EQ goals",
            "match_id": 4535,
            "team_id": 13,
            "details": {"goals5": 3, "eq": 2},
        }]
    )
    warnings, failures = evaluate_report(report, allow_incomplete=True)

    assert failures == []
    assert any("five_on_five_vs_eq" in warning and "4535" in warning for warning in warnings)
    assert any("goals5=3" in warning and "eq=2" in warning for warning in warnings)


def test_internal_analytics_formula_errors_still_block_dataset():
    report = _report_with_integrity(
        hard_failures=[{
            "code": "pdo_formula",
            "message": "PDO does not equal SH% + SV%",
            "match_id": 4535,
            "team_id": 13,
        }]
    )
    _, failures = evaluate_report(report, allow_incomplete=True)

    assert any("pdo_formula" in failure for failure in failures)


def test_goal_feed_count_disagreement_is_nonblocking():
    report = _report_with_integrity(warnings=[{
        "code": "goal_feed_count_mismatch",
        "message": "official goal events (4) != goal shots (5) for team",
        "match_id": 4576,
        "team_id": 3,
    }])
    warnings, failures = evaluate_report(report, allow_incomplete=True)
    assert not failures
    assert any("goal_feed_count_mismatch" in warning for warning in warnings)
