"""Score weights and the visit gap, read from the environment (v0.6)."""

from __future__ import annotations

import pytest

from app.scoring.rules import Weights
from app.settings import ConfigError, Settings, weight_env

SECRET = "test-secret-0123456789abcdef"


def settings(**env: str) -> Settings:
    return Settings.from_env({"SNARE_SECRET": SECRET, **env})


def test_defaults_are_the_plans_weights_and_a_30_minute_gap():
    s = settings()
    assert s.score_weights == Weights()
    assert s.visit_gap_minutes == 30


def test_env_names_follow_the_rule_names():
    assert [weight_env(n) for n in Weights.names()] == [
        "SNARE_SCORE_DECOY", "SNARE_SCORE_LOGIN_ATTEMPT", "SNARE_SCORE_ROBOTS_DISALLOW",
        "SNARE_SCORE_CANARY_REFLECTED", "SNARE_SCORE_HONEYTOKEN_USED", "SNARE_SCORE_COVERAGE",
        "SNARE_SCORE_TARPIT_DEPTH", "SNARE_SCORE_TARPIT_TIME", "SNARE_SCORE_PACE"]


@pytest.mark.parametrize("rule", Weights.names())
def test_each_weight_can_be_overridden_alone(rule):
    s = settings(**{weight_env(rule): "7"})
    assert getattr(s.score_weights, rule) == 7
    others = {n: getattr(s.score_weights, n) for n in Weights.names() if n != rule}
    assert others == {n: getattr(Weights(), n) for n in Weights.names() if n != rule}


@pytest.mark.parametrize("value,expected", [("0", 0), ("100", 100)])
def test_weight_range_edges_are_accepted(value, expected):
    assert settings(SNARE_SCORE_PACE=value).score_weights.pace == expected


@pytest.mark.parametrize("value", ["-1", "101", "1000"])
def test_out_of_range_weight_refuses_to_start(value):
    with pytest.raises(ConfigError, match="SNARE_SCORE_HONEYTOKEN_USED must be between 0 and 100"):
        settings(SNARE_SCORE_HONEYTOKEN_USED=value)


@pytest.mark.parametrize("value", ["", "ten", "1.5", "10x"])
def test_non_numeric_weight_refuses_to_start(value):
    with pytest.raises(ConfigError, match="SNARE_SCORE_DECOY must be a whole number"):
        settings(SNARE_SCORE_DECOY=value)


def test_weights_passed_directly_are_checked_too():
    with pytest.raises(ConfigError, match="SNARE_SCORE_COVERAGE"):
        Settings(secret=SECRET, score_weights=Weights(coverage=200))


def test_unknown_score_variables_are_ignored():
    # Only the 9 known rules are read; a typo doesn't invent a rule.
    assert settings(SNARE_SCORE_TYPO="50").score_weights == Weights()


@pytest.mark.parametrize("value,expected", [("1", 1), ("45", 45), ("1440", 1440)])
def test_visit_gap_is_read(value, expected):
    assert settings(SNARE_VISIT_GAP_MINUTES=value).visit_gap_minutes == expected


@pytest.mark.parametrize("value", ["0", "1441", "-5"])
def test_out_of_range_visit_gap_refuses_to_start(value):
    with pytest.raises(ConfigError, match="SNARE_VISIT_GAP_MINUTES must be between 1 and 1440"):
        settings(SNARE_VISIT_GAP_MINUTES=value)


def test_repr_shows_weights_and_gap_but_not_the_secret():
    text = repr(settings(SNARE_SCORE_PACE="3"))
    assert "pace=3" in text and "visit_gap_minutes=30" in text
    assert SECRET not in text
