"""Fakturační období: výpočty bez Home Assistantu."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from custom_components.vhs_benesov.balance import Balance, Period, Reading, Value
from custom_components.vhs_benesov.billing import (
    Usage,
    add_months,
    fill_group,
    fill_missing,
    loss_from_usage,
    loss_since,
    period_bounds,
    usage_from_state,
    usage_since,
    whole_cubic_metres,
)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _at(hours: float) -> datetime:
    return T0 + timedelta(hours=hours)


def test_add_months_keeps_the_day_or_the_end_of_a_short_month():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)
    assert add_months(date(2026, 3, 15), -6) == date(2025, 9, 15)


def test_period_follows_from_the_invoice_date_in_both_directions():
    start = date(2025, 6, 15)
    assert period_bounds(start, 12, date(2026, 12, 6)) == (date(2026, 6, 15), date(2027, 6, 15))
    assert period_bounds(start, 6, date(2026, 12, 6)) == (date(2026, 6, 15), date(2026, 12, 15))
    assert period_bounds(start, 3, date(2026, 6, 15)) == (date(2026, 6, 15), date(2026, 9, 15))
    assert period_bounds(start, 3, date(2026, 6, 14)) == (date(2026, 3, 15), date(2026, 6, 15))
    # Datum z faktury v budoucnu: období, které tehdy končí.
    assert period_bounds(start, 12, date(2025, 1, 1)) == (date(2024, 6, 15), date(2025, 6, 15))
    # 31. den v kratších měsících.
    assert period_bounds(date(2026, 1, 31), 1, date(2026, 3, 1)) == (date(2026, 2, 28), date(2026, 3, 31))


def test_usage_interpolates_the_state_at_the_period_start():
    readings = [Reading(_at(-24), 10.0), Reading(_at(24), 10.4), Reading(_at(72), 11.0)]
    usage = usage_since(readings, T0)
    assert usage.used == pytest.approx(0.8)              # 11,0 − 10,2
    assert usage.since == T0 and usage.exact_start
    assert usage.until == _at(72)


def test_usage_without_an_earlier_reading_counts_from_the_first_one_in_the_period():
    usage = usage_since([Reading(_at(10), 5.0), Reading(_at(100), 5.5)], T0)
    assert usage.used == pytest.approx(0.5)
    assert usage.since == _at(10) and not usage.exact_start
    assert usage_since([Reading(_at(-10), 5.0)], T0) is None


def test_usage_survives_a_meter_replacement_and_a_small_misread():
    readings = [
        Reading(_at(0), 100.0), Reading(_at(10), 101.0), Reading(_at(11), 0.2),
        Reading(_at(20), 0.5), Reading(_at(30), 0.49), Reading(_at(40), 0.8),
    ]
    # 1,0 do výměny, 0,2 na novém, +0,3, malý pokles, +0,31.
    assert usage_since(readings, T0).used == pytest.approx(1.0 + 0.2 + 0.3 + 0.31)


def test_projection_needs_three_days_of_data():
    usage = usage_since([Reading(_at(0), 1.0), Reading(_at(48), 1.2)], T0)
    assert usage.projection(_at(480)) is None
    usage = usage_since([Reading(_at(0), 1.0), Reading(_at(96), 1.4)], T0)
    assert usage.projection(_at(960)) == pytest.approx(4.0)


def _period(start: float, end: float, parent: float, children: float) -> Period:
    return Period(_at(start), _at(end), Value.exact(parent), children,
                  Value.exact(parent - children))


def test_loss_counts_the_part_of_a_period_after_the_start():
    result = Balance([
        _period(-100, -50, 1.0, 0.9),          # celé před začátkem
        _period(-24, 72, 0.96, 0.72),          # přes začátek: 3/4 po něm
        _period(72, 100, 0.5, 0.45),
    ])
    loss = loss_since(result, T0)
    assert loss.loss.est == pytest.approx(0.24 * 0.75 + 0.05)
    assert loss.parent.est == pytest.approx(0.72 + 0.5)
    assert loss.children == pytest.approx(0.54 + 0.45)
    assert loss.start == T0
    assert loss_since(Balance([_period(-100, -50, 1.0, 0.9)]), T0) is None
    assert loss_since(None, T0) is None


def test_money_text_has_spaces_between_thousands():
    from custom_components.vhs_benesov.sensor import _money_text

    assert _money_text(10921) == "10\u00a0921\u00a0Kč"
    assert _money_text(-5) == "−5\u00a0Kč"


def test_replaced_meter_gets_the_start_of_the_period_from_the_shared_meter():
    # Společný a byt A od začátku; byt B má odečty až z nového vodoměru (od hodiny 60).
    shared = [Reading(_at(-60), 27.0), Reading(_at(60), 29.0), Reading(_at(120), 31.0)]
    flat_a = [Reading(_at(-60), 12.0), Reading(_at(60), 12.8), Reading(_at(120), 13.5)]
    flat_b = [Reading(_at(60), 0.05), Reading(_at(120), 1.35)]
    usage = fill_missing(flat_b, shared, [flat_a], T0)
    # Na začátku společný 28,0 a byt A 12,4; do výměny společný +1,0, byt A +0,4.
    assert usage.filled == pytest.approx(0.6)
    assert usage.used == pytest.approx(0.6 + 1.30)
    assert usage.since == T0 and not usage.exact_start
    # Součet bytů sedí se společným za celé období (31,0 − 28,0).
    assert usage_since(flat_a, T0).used + usage.used == pytest.approx(3.0)


def test_meter_swap_inside_the_period_is_filled_too():
    shared = [Reading(_at(-60), 27.0), Reading(_at(60), 29.0), Reading(_at(120), 31.0)]
    flat_a = [Reading(_at(-60), 12.0), Reading(_at(60), 12.8), Reading(_at(120), 13.5)]
    flat_b = [Reading(_at(-60), 80.0), Reading(_at(60), 0.05), Reading(_at(120), 1.35)]
    usage = fill_missing(flat_b, shared, [flat_a], T0)
    assert usage.filled == pytest.approx(0.6)


def test_nothing_to_fill_when_the_meter_is_known_from_the_start():
    shared = [Reading(_at(-24), 27.0), Reading(_at(60), 29.0)]
    flat = [Reading(_at(-24), 12.0), Reading(_at(60), 12.8)]
    assert fill_missing(flat, shared, [], T0) is None


def test_loss_is_parent_minus_children_when_all_are_known_from_the_start():
    t0 = datetime(2026, 3, 1, tzinfo=timezone.utc)
    t1 = t0 + timedelta(days=10)
    fallback = Period(t0, t1, Value(4.9, 4.95, 5.0), 4.8, Value(0.1, 0.15, 0.2))
    main = Usage(5.0, t0, t1, True)
    # Stav nadřazeného v posledním kole je odhad z portálu (1000,00 až 1000,10).
    end = Value(1000.0, 1000.05, 1000.1)
    loss = loss_from_usage(
        main, [Usage(3.0, t0, t1, True), Usage(1.8, t0, t1, True)], fallback, end
    )
    assert loss.loss.est == pytest.approx(0.2)
    assert loss.loss.low == pytest.approx(0.15)
    assert loss.loss.high == pytest.approx(0.25)
    assert loss.parent_end is end
    assert loss.children == pytest.approx(4.8)
    # Dopočtený podružný se počítá taky, bez začátku období zůstává součet mezi koly.
    filled = Usage(2.5, t0, t1, False, 1.0)
    assert loss_from_usage(main, [Usage(2.0, t0, t1, True), filled], None).loss.est == pytest.approx(0.5)
    late = Usage(0.8, t0 + timedelta(days=3), t1, False)
    assert loss_from_usage(main, [Usage(2.0, t0, t1, True), late], fallback) is fallback


def test_main_meter_counts_from_the_whole_cubic_metre_like_the_invoice():
    t0 = datetime(2026, 3, 1, tzinfo=timezone.utc)
    t1 = t0 + timedelta(days=10)
    usage = Usage(5.0, t0, t1, True, state=1234.6)      # na začátku 1229,6
    billed = whole_cubic_metres(usage)
    assert billed.used == pytest.approx(5.6)
    assert billed.before == pytest.approx(0.6)
    # Odhad: voda před začátkem jednou, zbytek podle tempa.
    assert billed.projection(t0 + timedelta(days=20)) == pytest.approx(0.6 + 2 * 5.0)
    # Bez známého stavu na začátku období se nic nepřidá.
    late = Usage(5.0, t0, t1, False, state=1234.5)
    assert whole_cubic_metres(late) is late


def test_usage_from_a_known_start_state_counts_the_readings_after_it():
    # Stav na začátku z portálu (1000,2), dál ruční odečty; starší odečet se nepočítá.
    readings = [Reading(_at(-5), 999.0), Reading(_at(10), 1000.5), Reading(_at(30), 1001.0)]
    usage = usage_from_state(readings, 1000.2, _at(0), True)
    assert usage.used == pytest.approx(0.8)
    assert usage.until == _at(30)
    assert usage.state == 1001.0
    assert usage.exact_start is True
    assert usage_from_state(readings[:1], 1000.2, _at(0), True) is None


def test_nothing_used_before_the_first_reading_still_counts_as_filled():
    # Nový vodoměr osazený na začátku období: dopočtená část je 0 l, ale je dopočtená.
    # Společný do výměny ukázal méně než byt A (nepřesnost): dopočet vyjde přesně 0.
    shared = [Reading(_at(-60), 27.0), Reading(_at(60), 27.1), Reading(_at(120), 27.8)]
    flat_a = [Reading(_at(-60), 12.0), Reading(_at(60), 12.2), Reading(_at(120), 12.5)]
    flat_b = [Reading(_at(60), 0.0), Reading(_at(120), 0.3)]
    usage = fill_missing(flat_b, shared, [flat_a], T0)
    assert usage.filled == 0.0
    parent = usage_since(shared, T0)
    # Ztráta se spočítá ze spotřeb, ne náhradní součet mezi koly (tady None).
    assert loss_from_usage(parent, [usage_since(flat_a, T0), usage], None) is not None


def test_two_flats_without_a_start_are_filled_together_from_their_shared_meter():
    shared = [Reading(_at(-60), 18.0), Reading(_at(60), 18.4), Reading(_at(120), 18.6)]
    flat_a = [Reading(_at(60), 1.15), Reading(_at(120), 1.25)]
    flat_b = [Reading(_at(60), 2.30), Reading(_at(120), 2.40)]
    group = fill_group([flat_a, flat_b], shared, T0)
    # Společný od začátku (18,2) do prvního odečtu bytů +0,2, dál byty +0,1 a +0,1.
    assert group.filled == pytest.approx(0.2)
    assert group.used == pytest.approx(0.4)
    assert group.since == T0 and not group.exact_start


def test_flats_read_a_few_minutes_after_their_shared_meter_are_filled_too():
    # V jednom kole: společný v 12:24, byty v 12:26; pozdější odečet společného není.
    shared = [Reading(_at(-60), 18.0), Reading(_at(60), 18.4)]
    flat_a = [Reading(_at(60 + 2 / 60), 1.15)]
    flat_b = [Reading(_at(60 + 2 / 60), 2.30)]
    group = fill_group([flat_a, flat_b], shared, T0)
    assert group is not None and group.filled == pytest.approx(0.2)
    shared_b = [Reading(_at(-60), 27.0), Reading(_at(60), 27.4)]
    flat = [Reading(_at(-60), 12.0), Reading(_at(60), 12.2)]
    new = [Reading(_at(60 + 2 / 60), 0.0)]
    assert fill_missing(new, shared_b, [flat], T0).filled == pytest.approx(0.1)


def test_falling_shared_meter_is_not_used_to_fill_a_group():
    # Překlep: společný mezi začátkem a prvním odečtem bytů klesl (pod hranicí výměny).
    shared = [Reading(_at(-60), 18.0), Reading(_at(60), 17.9), Reading(_at(120), 18.1)]
    flat_a = [Reading(_at(60), 1.15), Reading(_at(120), 1.25)]
    flat_b = [Reading(_at(60), 2.30), Reading(_at(120), 2.40)]
    assert fill_group([flat_a, flat_b], shared, T0) is None
