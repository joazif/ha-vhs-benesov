"""Fakturační období: spotřeba a ztráty od začátku období (čistá logika).

Období začíná datem posledního fakturovaného odečtu z faktury a opakuje se po zvoleném
počtu měsíců. Stav vodoměru na začátku období se dopočítá lineárně mezi odečty kolem
začátku; když před začátkem odečet není, počítá se od prvního odečtu v období.
"""

from __future__ import annotations

import calendar
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from .balance import ROUND_GAP, Balance, Period, Reading, Value


def add_months(day: date, months: int) -> date:
    """Posunout datum o měsíce; 31. 1. + 1 měsíc = 28./29. 2."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def period_bounds(start: date, months: int, today: date) -> tuple[date, date]:
    """Fakturační období, do kterého patří ``today``: (první den, první den dalšího)."""
    months = max(1, months)
    begin = start
    # Hrubý skok podle rozdílu měsíců, pak doladit (krátké měsíce, začátek v budoucnu).
    step = ((today.year - start.year) * 12 + today.month - start.month) // months
    begin = add_months(start, step * months)
    while begin > today:
        step -= 1
        begin = add_months(start, step * months)
    while add_months(start, (step + 1) * months) <= today:
        step += 1
        begin = add_months(start, step * months)
    return begin, add_months(start, (step + 1) * months)


@dataclass(slots=True, frozen=True)
class Usage:
    """Spotřeba od začátku období (m³)."""

    used: float
    since: datetime          # od kdy se počítá (začátek období, nebo první odečet v něm)
    until: datetime          # čas poslední hodnoty
    exact_start: bool        # stav na začátku období je dopočtený z odečtů kolem něj
    filled: float | None = None  # část dopočtená ze společného vodoměru (m³), viz fill_missing
    state: float | None = None   # stav vodoměru v čase ``until`` (m³)
    before: float = 0.0      # část před začátkem období podle stavu na faktuře (m³), viz whole_cubic_metres

    def projection(self, end: datetime) -> float | None:
        """Odhad za celé období podle dosavadního tempa (od 3 dnů dat)."""
        elapsed = (self.until - self.since).total_seconds()
        if elapsed < 3 * 86400:
            return None
        return self.before + (self.used - self.before) * (end - self.since).total_seconds() / elapsed


def whole_cubic_metres(usage: Usage) -> Usage:
    """Spotřeba jako na faktuře VHS: od stavu na začátku období zaokrouhleného dolů na m³.

    VHS fakturuje rozdíl celých m³ a nevyfakturovaný zlomek přechází do dalšího období,
    takže do období patří i voda od celého m³ do začátku období (``before``).
    """
    if usage.state is None or not usage.exact_start:
        return usage
    start = usage.state - usage.used
    before = start - math.floor(start)
    return replace(usage, used=usage.used + before, before=before)


def usage_since(readings: Sequence[Reading], at: datetime) -> Usage | None:
    """Spotřeba z odečtů od času ``at`` do posledního odečtu.

    Výměna vodoměru (velký pokles stavu) se počítá jako nový začátek, malý pokles
    (nepřesný odečet) spotřebu nemění.
    """
    from .submeters import is_reset   # bez cyklického importu na úrovni modulu

    after = [r for r in readings if r.at >= at]
    if not after:
        return None
    before = [r for r in readings if r.at < at]
    first = after[0]
    if before and not is_reset(before[-1].value, first.value) and before[-1].value <= first.value:
        prev = before[-1]
        share = (at - prev.at).total_seconds() / (first.at - prev.at).total_seconds()
        state, since, exact = prev.value + (first.value - prev.value) * share, at, True
    else:
        state, since, exact = first.value, first.at, first.at == at
    return Usage(_accumulate(state, after), since, after[-1].at, exact, state=after[-1].value)


def usage_from_state(
    readings: Sequence[Reading], state: float, since: datetime, exact: bool
) -> Usage | None:
    """Spotřeba od známého stavu ``state`` v čase ``since`` do posledního odečtu po něm.

    Pro hlavní vodoměr, kterému chybí odečet před začátkem období: stav na začátku se
    vezme odjinud (z portálu), dál se počítá z odečtů.
    """
    after = [r for r in readings if r.at >= since]
    if not after:
        return None
    return Usage(_accumulate(state, after), since, after[-1].at, exact, state=after[-1].value)


def _accumulate(state: float, readings: Sequence[Reading]) -> float:
    """Součet přírůstků od stavu ``state`` přes odečty (výměna vodoměru = nový začátek)."""
    from .submeters import is_reset

    used = 0.0
    for reading in readings:
        if reading.value >= state:
            used += reading.value - state
        elif is_reset(state, reading.value):
            used += reading.value
        state = reading.value
    return used


def usage_between(readings: Sequence[Reading], start: datetime, end: datetime) -> float | None:
    """Spotřeba mezi dvěma časy, jen když jsou oba stavy známé z odečtů kolem nich."""
    first, second = usage_since(readings, start), usage_since(readings, end)
    if first is None or second is None or not first.exact_start or not second.exact_start:
        return None
    return first.used - second.used


def _usage_near(readings: Sequence[Reading], at: datetime) -> Usage | None:
    """Jako usage_since, jen čas ``at`` z jiného vodoměru téhož kola smí být o pár minut vedle.

    V jednom kole odečtů se vodoměry nečtou ve stejnou minutu: když stav v čase ``at``
    dopočítat nejde, vezme se odečet tohoto vodoměru do ROUND_GAP od ``at``.
    """
    found = usage_since(readings, at)
    if found is not None and found.exact_start:
        return found
    near = [r for r in readings if abs(r.at - at) <= ROUND_GAP]
    if not near:
        return None
    closest = min(near, key=lambda r: abs(r.at - at))
    return usage_since(readings, closest.at)


def _between_near(readings: Sequence[Reading], start: datetime, end: datetime) -> float | None:
    """Spotřeba od začátku období do kola v čase ``end`` (odečet téhož kola, viz _usage_near)."""
    first, second = usage_since(readings, start), _usage_near(readings, end)
    if first is None or second is None or not first.exact_start or not second.exact_start:
        return None
    return first.used - second.used


def _continuous_from(readings: Sequence[Reading], start: datetime) -> Reading | None:
    """První odečet, od kterého je spotřeba vodoměru souvislá až do konce.

    Je to první odečet po poslední výměně vodoměru v období, nebo první odečet v období,
    když před začátkem žádný není. None, když je spotřeba známá od začátku období.
    """
    from .submeters import is_reset

    after = [r for r in readings if r.at >= start]
    if not after:
        return None
    before = [r for r in readings if r.at < start]
    found = None if before and not is_reset(before[-1].value, after[0].value) else after[0]
    for prev, reading in zip(after, after[1:]):
        if is_reset(prev.value, reading.value):
            found = reading
    if found is not None and found.at == start:
        return None
    return found


def fill_missing(
    child: Sequence[Reading],
    parent: Sequence[Reading],
    siblings: Sequence[Sequence[Reading]],
    start: datetime,
) -> Usage | None:
    """Spotřeba podružného vodoměru, kterému chybí začátek období, dopočtená ze společného.

    Úsek od začátku období do odečtu, od kterého je jeho spotřeba známá (výměna vodoměru,
    první odečet), je přírůstek nadřazeného minus přírůstky ostatních podružných. Do
    dopočtené části tak spadne i ztráta skupiny za ten úsek. None, když dopočítat nejde.
    """
    anchor = _continuous_from(child, start)
    if anchor is None:
        return None
    known = usage_since(child, anchor.at)
    parent_part = _between_near(parent, start, anchor.at)
    parts = [_between_near(r, start, anchor.at) for r in siblings]
    if known is None or parent_part is None or any(p is None for p in parts):
        return None
    filled = max(0.0, parent_part - sum(p for p in parts if p is not None))
    return Usage(filled + known.used, start, known.until, False, filled)


def fill_group(
    children: Sequence[Sequence[Reading]],
    parent: Sequence[Reading],
    start: datetime,
) -> Usage | None:
    """Společná spotřeba skupiny podružných, kterým chybí začátek období, dopočtená ze společného.

    Když chybí začátek více vodoměrům ve skupině, nejde poznat, komu voda v tom úseku
    patří - jejich součet ale známý je: od začátku období do odečtu, od kterého mají
    spotřebu známou všichni, je to přírůstek společného vodoměru, dál součet jejich
    odečtů. Pro porovnání hlavního se součtem bytů. None, když dopočítat nejde.
    """
    anchors = [_continuous_from(r, start) for r in children]
    if all(a is None for a in anchors):
        return None
    t0 = max(a.at for a in anchors if a is not None)
    parent_part = _between_near(parent, start, t0)
    parts = [_usage_near(r, t0) for r in children]
    if parent_part is None or parent_part < 0 or any(p is None or not p.exact_start for p in parts):
        return None
    known = sum(p.used for p in parts if p is not None)
    until = max(p.until for p in parts if p is not None)
    return Usage(parent_part + known, start, until, False, parent_part)


def loss_since(result: Balance | None, at: datetime) -> Period | None:
    """Součet ztrát od času ``at``; období přes začátek se započítá poměrnou částí."""
    if result is None:
        return None
    parts: list[Period] = []
    for period in result.periods:
        if period.end <= at:
            continue
        if period.start >= at:
            parts.append(period)
            continue
        share = (period.end - at).total_seconds() / (period.end - period.start).total_seconds()

        def part(v: Value) -> Value:
            return Value(v.low * share, v.est * share, v.high * share)

        parts.append(
            Period(at, period.end, part(period.parent), period.children * share,
                   part(period.loss), period.parent_end)
        )
    if not parts:
        return None
    return Balance(parts).total()


def loss_from_usage(
    parent: Usage | None,
    children: Sequence[Usage | None],
    fallback: Period | None,
    parent_end: Value | None = None,
) -> Period | None:
    """Ztráta za období jako spotřeba nadřazeného minus spotřeby podružných.

    Všechny spotřeby musí končit ve stejném čase (v posledním společném kole odečtů) a být
    známé od začátku období (přesně nebo dopočtené); pak ztráta s nimi sedí na litr. Jinak
    zůstává ``fallback`` (součet ztrát mezi koly). Nejistotu stavu nadřazeného v tom kole
    (rozpětí z portálu) dává ``parent_end``.
    """
    if parent is None or not parent.exact_start or not children:
        return fallback
    if any(c is None or not (c.exact_start or c.filled is not None) for c in children):
        return fallback
    used = sum(c.used for c in children if c is not None)
    below = above = 0.0
    if parent_end is not None:
        below, above = parent_end.est - parent_end.low, parent_end.high - parent_end.est
    est = parent.used
    value = Value(est - below, est, est + above)
    end = max([parent.until, *(c.until for c in children if c is not None)])
    return Period(
        parent.since, end, value, used,
        Value(value.low - used, value.est - used, value.high - used),
        parent_end,
    )


def to_datetime(day: date, tz) -> datetime:
    """Půlnoc daného dne v místním čase."""
    return datetime(day.year, day.month, day.day, tzinfo=tz)


ONE_DAY = timedelta(days=1)
