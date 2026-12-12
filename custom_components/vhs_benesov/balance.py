"""Bilance vodoměrů: kolik vody naměřil nadřazený vodoměr a kolik z ní podružné (čistá logika).

Odečty všech vodoměrů se seskupí do *kol*: odečty, mezi kterými neuplyne víc než
``ROUND_GAP``, patří k jednomu obejití vodoměrů. Mezi dvěma koly, ve kterých má hodnotu
nadřazený vodoměr i všechny jeho podružné, se spočítá ztráta::

    ztráta = přírůstek nadřazeného − součet přírůstků podružných

Kladná ztráta znamená, že podružné vodoměry naměřily méně (únik, podměřování, společné
odběry). Hlavní vodoměr z portálu nemá přesnou hodnotu v čase kola, jen šestihodinové
úseky; jeho hodnota je proto rozsah (``Value.low`` až ``Value.high``) a ztráta také.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

# Odečty dál od sebe než tohle patří do různých kol.
ROUND_GAP = timedelta(hours=1)


@dataclass(slots=True, frozen=True)
class Reading:
    """Jeden odečet: čas (s časovou zónou), stav v m³ a odkud přišel.

    ``added`` je čas převzetí u stavu z portálu (tlačítko Nahrát data z portálu).
    """

    at: datetime
    value: float
    source: str = "manual"
    added: datetime | None = None


@dataclass(slots=True, frozen=True)
class Value:
    """Stav vodoměru v kole; u přesného odečtu jsou všechny tři hodnoty stejné."""

    low: float
    est: float
    high: float

    @classmethod
    def exact(cls, value: float) -> Value:
        return cls(value, value, value)

    @property
    def is_exact(self) -> bool:
        return self.low == self.high


@dataclass(slots=True)
class Round:
    """Jedno kolo odečtů: čas (prostřední odečet) a poslední odečet každého vodoměru v něm."""

    start: datetime
    end: datetime
    readings: dict[str, Reading] = field(default_factory=dict)

    @property
    def at(self) -> datetime:
        times = sorted(r.at for r in self.readings.values())
        return times[len(times) // 2]


def group_rounds(readings: Mapping[str, Sequence[Reading]]) -> list[Round]:
    """Seskupit odečty všech vodoměrů do kol podle času."""
    flat = sorted(
        ((reading, meter) for meter, items in readings.items() for reading in items),
        key=lambda pair: pair[0].at,
    )
    rounds: list[Round] = []
    for reading, meter in flat:
        if not rounds or reading.at - rounds[-1].end > ROUND_GAP:
            rounds.append(Round(reading.at, reading.at))
        current = rounds[-1]
        current.end = reading.at
        # Dva odečty téhož vodoměru v jednom kole: platí pozdější.
        current.readings[meter] = reading
    return rounds


@dataclass(slots=True, frozen=True)
class Period:
    """Ztráta mezi dvěma koly."""

    start: datetime
    end: datetime
    parent: Value          # přírůstek nadřazeného vodoměru (m³)
    children: float        # součet přírůstků podružných (m³)
    loss: Value            # ztráta (m³), kladná = podružné naměřily méně
    parent_end: Value | None = None   # stav nadřazeného na konci období (m³)

    @property
    def percent(self) -> float | None:
        if self.parent.est <= 0:
            return None
        return self.loss.est / self.parent.est * 100


@dataclass(slots=True)
class Balance:
    """Výsledek pro jeden nadřazený vodoměr a jeho podružné."""

    periods: list[Period]
    # Novější kolo má odečty podružných, ale hodnota nadřazeného ještě chybí (portál je pozadu).
    waiting_for_parent: bool = False
    # Období přeskočená kvůli poklesu stavu (výměna nebo vynulování vodoměru).
    skipped_resets: int = 0
    # Poslední kolo, ve kterém mají hodnotu všichni ve skupině: (kolo, stav nadřazeného).
    last_complete: tuple[Round, Value] | None = None

    @property
    def last(self) -> Period | None:
        return self.periods[-1] if self.periods else None

    def total(self) -> Period | None:
        """Součet všech období (od prvního do posledního úplného kola)."""
        if not self.periods:
            return None
        parent = Value(
            sum(p.parent.low for p in self.periods),
            sum(p.parent.est for p in self.periods),
            sum(p.parent.high for p in self.periods),
        )
        children = sum(p.children for p in self.periods)
        return Period(
            self.periods[0].start,
            self.periods[-1].end,
            parent,
            children,
            Value(parent.low - children, parent.est - children, parent.high - children),
            self.periods[-1].parent_end,
        )


def balance(
    rounds: Sequence[Round],
    parent: str,
    children: Sequence[str],
    parent_values: Mapping[int, Value | None] | None = None,
) -> Balance:
    """Ztráty mezi po sobě jdoucími koly, ve kterých mají hodnotu všechny vodoměry skupiny.

    ``parent_values`` doplňuje hodnotu nadřazeného vodoměru podle pořadí kola (hlavní vodoměr
    z portálu); ``None`` znamená, že ji portál ještě nezná. Odečet nadřazeného v kole má
    přednost (je přesný).
    """
    complete: list[tuple[Round, Value, dict[str, float]]] = []
    waiting = False
    for index, current in enumerate(rounds):
        kids = {c: current.readings[c].value for c in children if c in current.readings}
        if len(kids) != len(children):
            continue
        value: Value | None = None
        if parent in current.readings:
            value = Value.exact(current.readings[parent].value)
        elif parent_values is not None and index in parent_values:
            value = parent_values[index]
            if value is None:
                waiting = True
                continue
        if value is None:
            continue
        waiting = False
        complete.append((current, value, kids))

    periods: list[Period] = []
    resets = 0
    for (r1, p1, k1), (r2, p2, k2) in zip(complete, complete[1:]):
        deltas = [k2[c] - k1[c] for c in children]
        parent_delta = Value(p2.low - p1.high, p2.est - p1.est, p2.high - p1.low)
        if min(deltas) < 0 or parent_delta.high < 0:
            resets += 1          # stav klesl: výměna vodoměru, období nejde porovnat
            continue
        used = sum(deltas)
        periods.append(
            Period(
                r1.at,
                r2.at,
                parent_delta,
                used,
                Value(parent_delta.low - used, parent_delta.est - used, parent_delta.high - used),
                p2,
            )
        )
    last_complete = (complete[-1][0], complete[-1][1]) if complete else None
    return Balance(periods, waiting, resets, last_complete)


def interpolate(at: datetime, low_at: datetime, low: float, high_at: datetime, high: float) -> Value:
    """Hodnota mezi dvěma známými stavy: odhad lineárně, rozsah od dolního po horní stav."""
    span = (high_at - low_at).total_seconds()
    share = 0.0 if span <= 0 else (at - low_at).total_seconds() / span
    share = min(1.0, max(0.0, share))
    return Value(low, low + (high - low) * share, high)
