"""Bilance vodoměrů: kola odečtů a ztráty (čistá logika)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.vhs_benesov.balance import (
    Reading,
    Value,
    balance,
    group_rounds,
    interpolate,
)

T0 = datetime(2026, 11, 29, 11, 24, tzinfo=UTC)


def _r(minutes: float, value: float, days: int = 0) -> Reading:
    return Reading(T0 + timedelta(days=days, minutes=minutes), value)


def test_readings_within_an_hour_form_one_round_and_later_ones_a_new_round():
    rounds = group_rounds(
        {
            "spol_a": [_r(0, 43.611), _r(0, 45.205, days=3)],
            "byt2": [_r(1, 88.995), _r(2, 0.745, days=3)],
            "byt1": [_r(1, 20.098), _r(3, 20.816, days=3)],
        }
    )
    assert len(rounds) == 2
    assert set(rounds[0].readings) == {"spol_a", "byt2", "byt1"}
    assert rounds[0].at == T0 + timedelta(minutes=1)       # prostřední odečet


def test_later_reading_of_the_same_meter_in_a_round_wins():
    rounds = group_rounds({"spol_a": [_r(0, 29.0), _r(20, 29.6)]})
    assert len(rounds) == 1
    assert rounds[0].readings["spol_a"].value == 29.6


def test_branch_loss_is_parent_increase_minus_children():
    # Příklad: společný +1 115 l, Byt 1 +437 l, Byt 2 +688 l.
    rounds = group_rounds(
        {
            "spol_a": [_r(0, 44.090), _r(0, 45.205, days=2)],
            "byt1": [_r(1, 20.379), _r(1, 20.816, days=2)],
            "byt2": [_r(2, 0.057), _r(2, 0.745, days=2)],
        }
    )
    result = balance(rounds, "spol_a", ["byt1", "byt2"])
    last = result.last
    assert last is not None
    assert last.parent.est == pytest.approx(1.115)
    assert last.children == pytest.approx(1.125)
    assert last.loss.est == pytest.approx(-0.010)          # o 10 l víc v bytech: sedí
    assert last.loss.is_exact
    assert last.percent == pytest.approx(-0.897, abs=0.01)


def test_round_without_all_children_is_skipped():
    rounds = group_rounds(
        {
            "spol_b": [_r(0, 18.0), _r(0, 18.5, days=1), _r(0, 19.0, days=2)],
            "byt3": [_r(1, 2115.0), _r(1, 2115.5, days=2)],      # v prostředním kole chybí
            "byt4": [_r(2, 4472.0), _r(2, 4472.2, days=1), _r(2, 4472.4, days=2)],
        }
    )
    result = balance(rounds, "spol_b", ["byt3", "byt4"])
    assert len(result.periods) == 1
    assert result.last.loss.est == pytest.approx(1.0 - 0.5 - 0.4)


def test_meter_replacement_skips_the_period_instead_of_a_huge_loss():
    rounds = group_rounds(
        {
            "spol_a": [_r(0, 29.6), _r(0, 30.0, days=1), _r(0, 30.4, days=2)],
            "byt2": [_r(1, 88.9), _r(1, 0.05, days=1), _r(1, 0.25, days=2)],   # výměna
            "byt1": [_r(2, 13.0), _r(2, 13.2, days=1), _r(2, 13.4, days=2)],
        }
    )
    result = balance(rounds, "spol_a", ["byt2", "byt1"])
    assert result.skipped_resets == 1
    assert len(result.periods) == 1
    assert result.last.loss.est == pytest.approx(0.0)


def test_parent_value_from_portal_gives_a_range_and_waits_when_unknown():
    rounds = group_rounds(
        {
            "spol_a": [_r(0, 43.611), _r(0, 45.205, days=3), _r(0, 46.0, days=4)],
            "spol_b": [_r(0, 23.790), _r(0, 24.719, days=3), _r(0, 25.1, days=4)],
        }
    )
    portal = {
        0: Value.exact(951.209),
        1: Value(953.627, 953.73, 953.754),
        2: None,                                   # portál ještě nezveřejnil
    }
    result = balance(rounds, "main", ["spol_a", "spol_b"], portal)
    assert result.waiting_for_parent is True
    assert len(result.periods) == 1
    last = result.last
    used = (45.205 - 43.611) + (24.719 - 23.790)
    assert last.children == pytest.approx(used)
    assert last.loss.low == pytest.approx(953.627 - 951.209 - used)
    assert last.loss.high == pytest.approx(953.754 - 951.209 - used)
    assert not last.loss.is_exact


def test_parent_reading_in_the_round_wins_over_portal():
    rounds = group_rounds(
        {"main": [_r(0, 951.209), _r(0, 953.7, days=3)], "spol_a": [_r(1, 29.6), _r(1, 31.2, days=3)]}
    )
    result = balance(rounds, "main", ["spol_a"], {0: None, 1: None})
    assert result.waiting_for_parent is False
    assert result.last.loss.is_exact
    assert result.last.loss.est == pytest.approx((953.7 - 951.209) - (31.2 - 29.6))


def test_total_sums_all_periods():
    rounds = group_rounds(
        {
            "p": [_r(0, 10.0), _r(0, 11.0, days=1), _r(0, 13.0, days=2)],
            "c": [_r(1, 5.0), _r(1, 5.9, days=1), _r(1, 7.7, days=2)],
        }
    )
    result = balance(rounds, "p", ["c"])
    total = result.total()
    assert total.parent.est == pytest.approx(3.0)
    assert total.loss.est == pytest.approx(0.3)
    assert total.percent == pytest.approx(10.0)


def test_interpolate_is_linear_within_bounds():
    start = T0
    value = interpolate(start + timedelta(hours=4), start, 953.627, start + timedelta(hours=6), 953.754)
    assert value.low == 953.627 and value.high == 953.754
    assert value.est == pytest.approx(953.627 + 0.127 * 4 / 6)


def test_last_round_where_the_whole_group_has_a_value_is_kept_even_without_a_period():
    rounds = group_rounds(
        {
            "spol_a": [_r(0, 43.611), _r(0, 45.205, days=3)],
            "byt1": [_r(1, 20.098)],                 # v druhém kole chybí
        }
    )
    result = balance(rounds, "spol_a", ["byt1"])
    assert result.periods == []
    common, value = result.last_complete
    assert common.at == T0 + timedelta(minutes=1)
    assert value == Value.exact(43.611)
