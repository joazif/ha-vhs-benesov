"""Podružné vodoměry: odečty (ručně, přes API, z jiné entity) a bilance proti nadřazeným.

Odečty se ukládají do ``.storage/vhs_benesov.readings.<entry_id>``. Hlavní vodoměr se pro
bilanci bere z portálu (statistika spotřeby po šesti hodinách, viz ``history.py``), nebo jen
z ručních odečtů; ruční odečet hlavního vodoměru v kole má přednost i při zdroji portál.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder import history as recorder_history
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfVolume
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import VolumeConverter

from .balance import (
    Balance,
    Period,
    Reading,
    Round,
    Value,
    balance,
    group_rounds,
    interpolate,
)
from .billing import (
    Usage,
    fill_missing,
    loss_from_usage,
    loss_since,
    period_bounds,
    to_datetime,
    usage_since,
    whole_cubic_metres,
)
from .const import (
    CONF_BILLING_MONTHS,
    CONF_BILLING_START,
    CONF_INITIAL_READING,
    CONF_MAIN_SOURCE,
    CONF_OFFSET_L,
    CONF_PARENT,
    CONF_SERIAL,
    CONF_SOURCE,
    CONF_SOURCE_ENTITY,
    DEFAULT_BILLING_MONTHS,
    DEFAULT_MAIN_SOURCE,
    DOMAIN,
    MAIN_METER,
    MAIN_SOURCE_PORTAL,
    MAX_READING_JUMP_M3,
    SOURCE_ENTITY,
    SOURCE_MANUAL,
    SUBENTRY_SUBMETER,
)

if TYPE_CHECKING:
    from .coordinator import VhsBenesovCoordinator

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
# Nový odečet téhož vodoměru blíž než tohle k dřívějšímu ho nahradí (oprava překlepu).
REPLACE_WITHIN = timedelta(minutes=30)
# Odečet zadaný s časem blíž k "teď" než tohle bere hodnotu entity ze stavu, ne z historie.
NOW_TOLERANCE = timedelta(minutes=2)
# Jak dlouho platí rozepsaný odečet (Nový odečet, Datum a Čas odečtu) bez zápisu.
PENDING_VALID = timedelta(minutes=15)
# Pro kolik posledních kol se dohledává hodnota hlavního vodoměru z portálu.
PORTAL_ROUNDS = 40
# Hranice šestihodinových úseků portálu (místní čas).
BUCKET_HOURS = 6
# Pokles stavu pod tento podíl předchozího odečtu je výměna nebo vynulování vodoměru;
# menší pokles je nepřesný odečet (stejně to bere Home Assistant u total_increasing).
RESET_RATIO = 0.9


def is_reset(earlier: float, later: float) -> bool:
    """Klesl stav tolik, že jde o výměnu vodoměru (ne o nepřesný odečet)?"""
    return later < RESET_RATIO * earlier


def readings_signature(readings: Any) -> str:
    """Otisk odečtů vodoměru (čas a stav), podle něj se pozná, jestli je statistika aktuální."""
    text = ";".join(f"{r.at.timestamp():.0f}:{r.value!r}" for r in readings)
    return hashlib.sha1(text.encode()).hexdigest()


@dataclass(slots=True, frozen=True)
class Meter:
    """Vodoměr v bilanci: hlavní (VHS) nebo podružný z podúrovně nastavení."""

    key: str
    name: str
    parent: str | None
    source: str = SOURCE_MANUAL
    source_entity: str | None = None
    offset_l: float = 0.0
    serial: str | None = None


@dataclass(slots=True, frozen=True)
class PendingReading:
    """Rozepsaný odečet z aplikace: stav v litrech, datum, čas a kdy se naposled měnil."""

    value_l: float | None = None
    day: date | None = None
    clock: time | None = None
    touched: datetime | None = None


def meters_of(entry: ConfigEntry) -> dict[str, Meter]:
    """Všechny vodoměry; nadřazený, který už neexistuje, se nahradí hlavním."""
    meters = {MAIN_METER: Meter(MAIN_METER, entry.title, None)}
    subs = {
        sid: sub for sid, sub in entry.subentries.items() if sub.subentry_type == SUBENTRY_SUBMETER
    }
    for sid, sub in subs.items():
        parent = sub.data.get(CONF_PARENT) or MAIN_METER
        if parent != MAIN_METER and (parent not in subs or parent == sid):
            parent = MAIN_METER
        meters[sid] = Meter(
            sid,
            sub.title,
            parent,
            sub.data.get(CONF_SOURCE, SOURCE_MANUAL),
            sub.data.get(CONF_SOURCE_ENTITY) or None,
            float(sub.data.get(CONF_OFFSET_L) or 0.0),
            sub.data.get(CONF_SERIAL) or None,
        )
    return meters


def groups_of(meters: dict[str, Meter]) -> dict[str, list[str]]:
    """Nadřazený vodoměr -> jeho přímí podružní (jen ti, kdo nějaké mají)."""
    groups: dict[str, list[str]] = {}
    for meter in meters.values():
        if meter.parent is not None:
            groups.setdefault(meter.parent, []).append(meter.key)
    return groups


def _to_m3(state: State | None, offset_l: float) -> float | None:
    """Stav entity v m³ (podle její jednotky; bez jednotky se bere jako m³) plus posun."""
    if state is None:
        return None
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit in VolumeConverter.VALID_UNITS and unit != UnitOfVolume.CUBIC_METERS:
        value = VolumeConverter.convert(value, unit, UnitOfVolume.CUBIC_METERS)
    elif unit is not None and unit != UnitOfVolume.CUBIC_METERS:
        return None                      # jednotka, kterou nejde převést na objem
    return value + offset_l / 1000


class SubmeterManager:
    """Odečty všech vodoměrů a jejich bilance."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, coordinator: VhsBenesovCoordinator
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._store: Store[dict[str, Any]] = Store(
            hass, STORE_VERSION, f"{DOMAIN}.readings.{entry.entry_id}"
        )
        self.meters = meters_of(entry)
        self.groups = groups_of(self.meters)
        self.readings: dict[str, list[Reading]] = {}
        self.balances: dict[str, Balance] = {}
        # Fakturační období (začátek, konec v místním čase), spotřeba a ztráty od jeho začátku.
        self.billing_period: tuple[datetime, datetime] | None = None
        self.billing_usage: dict[str, Usage] = {}
        self.billing_loss: dict[str, Period] = {}
        self._listeners: list[Callable[[], None]] = []
        self._lock = asyncio.Lock()
        # Přepočty jeden po druhém: jinak by starší, déle běžící přepočet přepsal novější.
        self._recompute_lock = asyncio.Lock()
        # Otisk odečtů, ze kterých je zapsaná dlouhodobá statistika každého vodoměru.
        self.statistics_signatures: dict[str, str] = {}
        # Rozepsané odečty z aplikace (políčka u vodoměru), zapíše je tlačítko.
        self._pending: dict[str, PendingReading] = {}
        self._initial_applied: set[str] = set()
        self._pending_expiry: dict[str, Callable[[], None]] = {}
        # ID hlavního zařízení v registru (nastaví se při startu integrace).
        self.main_device_id: str | None = None

    # ------------------------------------------------------------------ úložiště

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        readings: dict[str, list[Reading]] = {}
        for key, items in (stored.get("readings") or {}).items():
            if key not in self.meters:
                continue                 # odečty smazaného podružného vodoměru
            readings[key] = sorted(
                (
                    Reading(dt_util.utc_from_timestamp(item["t"]), float(item["v"]), item.get("s", SOURCE_MANUAL))
                    for item in items
                ),
                key=lambda r: r.at,
            )
        self.readings = readings
        # První odečet zadaný při přidání vodoměru: zapíše se jednou (pamatuje si to úložiště).
        applied = set(stored.get("initial_applied") or [])
        added = False
        for key, sub in self._entry.subentries.items():
            initial = sub.data.get(CONF_INITIAL_READING)
            if key in applied or key not in self.meters or not initial:
                continue
            at = dt_util.parse_datetime(str(initial.get("time")))
            if at is not None and initial.get("value_l") is not None:
                self._insert(
                    key,
                    Reading(dt_util.as_utc(at), float(initial["value_l"]) / 1000, SOURCE_MANUAL),
                )
                added = True
            applied.add(key)
        self._initial_applied = applied
        self.statistics_signatures = {
            key: sig
            for key, sig in (stored.get("statistics") or {}).items()
            if key in self.meters
        }
        if added:
            await self._async_save()

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "readings": {
                key: [{"t": r.at.timestamp(), "v": r.value, "s": r.source} for r in items]
                for key, items in self.readings.items()
            },
            "initial_applied": sorted(self._initial_applied & set(self.meters)),
            "statistics": {
                key: sig for key, sig in self.statistics_signatures.items() if key in self.meters
            },
        }

    async def _async_save(self) -> None:
        await self._store.async_save(self._data_to_save())

    @callback
    def mark_statistics(self, key: str, signature: str) -> None:
        """Statistika vodoměru je zapsaná z odečtů s tímto otiskem."""
        self.statistics_signatures[key] = signature
        self._entry.async_create_background_task(
            self._hass, self._async_save(), f"{DOMAIN}_readings_save"
        )

    # ------------------------------------------------------------------ posluchači

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    # ------------------------------------------------------------------ odečty

    def _pending_get(self, key: str) -> PendingReading | None:
        pending = self._pending.get(key)
        if pending is not None and dt_util.utcnow() - pending.touched > PENDING_VALID:
            del self._pending[key]
            return None
        return pending

    def pending(self, key: str) -> PendingReading:
        """Rozepsaný odečet (políčka u vodoměru); prázdný, když nic nevyplněno nebo vypršel."""
        return self._pending_get(key) or PendingReading()

    def pending_value(self, key: str) -> float | None:
        return self.pending(key).value_l

    @callback
    def set_pending(self, key: str, **changes: Any) -> None:
        """Změnit políčko rozepsaného odečtu (value_l, day, clock); None ho vyprázdní."""
        if (value := changes.get("value_l")) is not None and value < 0:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="negative_reading"
            )
        if (day := changes.get("day")) is not None and day > dt_util.now().date():
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="reading_in_future"
            )
        pending = replace(self.pending(key), **changes, touched=dt_util.utcnow())
        if (cancel := self._pending_expiry.pop(key, None)) is not None:
            cancel()
        if pending.value_l is None and pending.day is None and pending.clock is None:
            self._pending.pop(key, None)
        else:
            self._pending[key] = pending

            @callback
            def _expire(_now: datetime) -> None:
                self._pending_expiry.pop(key, None)
                self._pending.pop(key, None)
                self._notify()

            self._pending_expiry[key] = async_call_later(self._hass, PENDING_VALID, _expire)
        self._notify()

    def _pending_at(self, pending: PendingReading) -> datetime | None:
        """Čas rozepsaného odečtu: bez data dnes, bez obojího teď; datum bez času nejde."""
        if pending.clock is None:
            if pending.day is not None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="time_required"
                )
            return None
        day = pending.day or dt_util.now().date()
        return datetime.combine(day, pending.clock, dt_util.get_default_time_zone())

    @callback
    def async_shutdown(self) -> None:
        for cancel in self._pending_expiry.values():
            cancel()
        self._pending_expiry.clear()

    async def async_commit(self, key: str) -> None:
        """Tlačítko "Zapsat odečet": rozepsaný stav s rozepsaným datem a časem (bez nich teď)."""
        pending = self.pending(key)
        if pending.value_l is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="no_pending_value"
            )
        await self.async_record(key, pending.value_l / 1000, self._pending_at(pending))
        self.set_pending(key, value_l=None, day=None, clock=None)

    def last_reading(self, key: str) -> Reading | None:
        items = self.readings.get(key)
        return items[-1] if items else None

    def _insert(self, key: str, reading: Reading) -> None:
        """Přidat odečet; blízký odečet téhož vodoměru nahradí (oprava překlepu).

        Výjimkou je výměna vodoměru: konečný stav starého a první stav nového bývají od sebe
        jen pár minut, ale nahrazovat se nesmí. Pozná se podle poklesu stavu.
        """

        def keep(r: Reading) -> bool:
            if abs(r.at - reading.at) >= REPLACE_WITHIN:
                return True
            earlier, later = (r, reading) if r.at <= reading.at else (reading, r)
            return is_reset(earlier.value, later.value)

        items = [r for r in self.readings.get(key, []) if keep(r)]
        items.append(reading)
        items.sort(key=lambda r: r.at)
        self.readings[key] = items

    async def async_record(
        self, key: str, value: float, at: datetime | None = None, source: str = SOURCE_MANUAL
    ) -> None:
        """Zapsat odečet a k jeho času doplnit vodoměry, které berou stav z jiné entity."""
        now = dt_util.utcnow()
        at = dt_util.as_utc(at) if at is not None else now
        if at > now + NOW_TOLERANCE:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="reading_in_future"
            )
        if value < 0:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="negative_reading"
            )
        async with self._lock:
            self._check_jump(key, at, float(value))
            self._insert(key, Reading(at, float(value), source))
            await self._async_snapshot_entities(at, skip=key)
            await self._async_save()
        await self.async_recompute()

    def _check_jump(self, key: str, at: datetime, value: float) -> None:
        """Odmítnout odečet o víc než MAX_READING_JUMP_M3 vyšší než předchozí odečet.

        Chybějící desetinná čárka (m³) nebo nula navíc (l) dá tisícinásobek či desetinásobek.
        Pokles se nekontroluje (výměna vodoměru), ani proti pozdějším odečtům: zpětně
        doplněný stav starého vodoměru bývá vyšší než stav nového. Odečty do REPLACE_WITHIN
        se nepočítají, ty nový odečet nahradí.
        """
        before = [
            r for r in self.readings.get(key, [])
            if r.at < at and abs(r.at - at) >= REPLACE_WITHIN
        ]
        jump = value - before[-1].value if before else 0.0
        if jump > MAX_READING_JUMP_M3:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="reading_jump",
                translation_placeholders={"jump": f"{jump:,.0f}".replace(",", " ")},
            )

    async def async_delete(self, key: str, at: datetime | None = None) -> bool:
        """Smazat odečet nejblíž zadanému času (do minuty), bez času poslední."""
        async with self._lock:
            items = self.readings.get(key, [])
            if not items:
                return False
            if at is None:
                victim = items[-1]
            else:
                at = dt_util.as_utc(at)
                victim = min(items, key=lambda r: abs(r.at - at))
                if abs(victim.at - at) > timedelta(minutes=1):
                    return False
            items.remove(victim)
            self._prune_snapshots(victim.at)
            await self._async_save()
        await self.async_recompute()
        return True

    def _prune_snapshots(self, at: datetime) -> None:
        """Smazat odečty z entit doplněné k času ``at``, když u nich už není žádný jiný odečet.

        Odečet z entity se doplňuje k odečtu jiného vodoměru; po jeho smazání by zůstal viset
        jako samostatné kolo (např. odečet zapsaný se špatným časem a pak opravený).
        """
        near = [
            r for items in self.readings.values() for r in items
            if abs(r.at - at) < REPLACE_WITHIN and r.source != SOURCE_ENTITY
        ]
        if near:
            return
        for meter in self.meters.values():
            if meter.source != SOURCE_ENTITY or meter.key not in self.readings:
                continue
            self.readings[meter.key] = [
                r for r in self.readings[meter.key]
                if not (r.source == SOURCE_ENTITY and abs(r.at - at) < REPLACE_WITHIN)
            ]

    async def _async_snapshot_entities(self, at: datetime, skip: str) -> None:
        for meter in self.meters.values():
            if meter.key == skip or meter.source != SOURCE_ENTITY or not meter.source_entity:
                continue
            if any(abs(r.at - at) < REPLACE_WITHIN for r in self.readings.get(meter.key, [])):
                continue                 # v tomhle kole už odečet má
            value = await self._async_entity_value(meter, at)
            if value is not None:
                self._insert(meter.key, Reading(at, value, SOURCE_ENTITY))

    async def _async_entity_value(self, meter: Meter, at: datetime) -> float | None:
        if dt_util.utcnow() - at < NOW_TOLERANCE:
            return _to_m3(self._hass.states.get(meter.source_entity), meter.offset_l)

        def lookup() -> State | None:
            states = recorder_history.get_significant_states(
                self._hass,
                at,
                at + timedelta(seconds=1),
                [meter.source_entity],
                include_start_time_state=True,
                significant_changes_only=False,
            ).get(meter.source_entity, [])
            before = [s for s in states if isinstance(s, State) and s.last_updated <= at + timedelta(seconds=1)]
            return before[-1] if before else None

        try:
            state = await get_instance(self._hass).async_add_executor_job(lookup)
        except Exception:  # noqa: BLE001 - chybějící historie nesmí zastavit zápis odečtu
            _LOGGER.exception("Stav %s v %s se nepodařilo dohledat", meter.source_entity, at)
            return None
        return _to_m3(state, meter.offset_l)

    # ------------------------------------------------------------------ bilance

    @property
    def main_from_portal(self) -> bool:
        return self._entry.options.get(CONF_MAIN_SOURCE, DEFAULT_MAIN_SOURCE) == MAIN_SOURCE_PORTAL

    async def async_recompute(self) -> None:
        """Přepočítat ztráty všech skupin (po odečtu a po nových datech z portálu)."""
        async with self._recompute_lock:
            try:
                rounds = group_rounds(self.readings)
                results: dict[str, Balance] = {}
                for parent, children in self.groups.items():
                    portal: dict[int, Value | None] | None = None
                    if parent == MAIN_METER and self.main_from_portal:
                        portal = await self._async_portal_values(rounds)
                    results[parent] = balance(rounds, parent, children, portal)
                period = self.current_billing_period()
                usage: dict[str, Usage] = {}
                losses: dict[str, Period] = {}
                if period is not None:
                    start = period[0]
                    for key in self.meters:
                        if key == MAIN_METER and self.main_from_portal:
                            found = await self._async_portal_usage(start)
                        else:
                            found = usage_since(self.readings.get(key, []), start)
                        if found is not None:
                            usage[key] = found
                    self._fill_billing_gaps(usage, start)
                    if MAIN_METER in usage:   # fakturuje se v celých m³, ztráta pak sedí s fakturou
                        usage[MAIN_METER] = whole_cubic_metres(usage[MAIN_METER])
                    for parent, result in results.items():
                        loss = loss_from_usage(
                            usage.get(parent),
                            [usage.get(c) for c in self.groups.get(parent, [])],
                            loss_since(result, start),
                        )
                        if loss is not None:
                            losses[parent] = loss
            except Exception:  # noqa: BLE001 - přepočet na pozadí nesmí skončit potichu
                _LOGGER.exception("Výpočet bilance vodoměrů selhal")
                return
            self.balances = results
            self.billing_period = period
            self.billing_usage = usage
            self.billing_loss = losses
        self._notify()

    def _fill_billing_gaps(self, usage: dict[str, Usage], start: datetime) -> None:
        """Podružnému bez začátku období dopočítat chybějící kus ze společného vodoměru.

        Jen když chybí jedinému ve skupině (jinak nejde poznat, komu voda patří)
        a nadřazený má odečty (hlavní z portálu se takhle nedopočítává).
        """
        for parent, children in self.groups.items():
            if parent == MAIN_METER and self.main_from_portal:
                continue
            missing = [c for c in children if c not in usage or not usage[c].exact_start]
            if len(missing) != 1:
                continue
            child = missing[0]
            found = fill_missing(
                self.readings.get(child, []),
                self.readings.get(parent, []),
                [self.readings.get(c, []) for c in children if c != child],
                start,
            )
            if found is not None:
                usage[child] = found

    def current_billing_period(self) -> tuple[datetime, datetime] | None:
        """Probíhající fakturační období (místní půlnoci), nebo None, když není nastavené."""
        raw = self._entry.options.get(CONF_BILLING_START)
        start = dt_util.parse_date(str(raw)) if raw else None
        if start is None:
            return None
        months = int(self._entry.options.get(CONF_BILLING_MONTHS, DEFAULT_BILLING_MONTHS))
        tz = dt_util.get_default_time_zone()
        begin, end = period_bounds(start, months, dt_util.now().date())
        return to_datetime(begin, tz), to_datetime(end, tz)

    async def _async_portal_usage(self, start: datetime) -> Usage | None:
        """Spotřeba hlavního vodoměru z portálu (statistika stavu) od začátku období."""
        history = self._coordinator.history
        if history is None:
            return None
        instance = get_instance(self._hass)
        sid = history.statistic_id
        start_utc = dt_util.as_utc(start)
        now = dt_util.utcnow()
        own = self.readings.get(MAIN_METER, [])
        manual = own[-1] if own and own[-1].at > start_utc else None

        def rows(begin: datetime, end: datetime) -> list[dict[str, Any]]:
            return statistics_during_period(
                self._hass, begin, end, {sid}, "hour",
                {"volume": UnitOfVolume.CUBIC_METERS}, {"state"},
            ).get(sid, [])

        def usage() -> Usage | None:
            # Stav na začátku období je stav na konci hodiny, která v něm končí; když
            # tehdy statistika ještě nebyla, počítá se od první hodnoty v období.
            first = [
                r for r in rows(start_utc - timedelta(hours=1), start_utc + timedelta(days=7))
                if r.get("state") is not None
            ]
            last = [
                r for r in rows(now - timedelta(days=3), now) if r.get("state") is not None
            ]
            if not first or not last:
                return None
            begin, end = first[0], last[-1]
            since = dt_util.utc_from_timestamp(_seconds(begin["start"]) + 3600)
            until = dt_util.utc_from_timestamp(_seconds(end["start"]) + 3600)
            if until <= since:
                return None
            state = float(end["state"])
            # Ruční odečet hlavního je novější než data z portálu (ta chodí s denním
            # zpožděním): počítat do něj, ať hlavní končí ve stejném čase jako podružné.
            if manual is not None and manual.at > until:
                state, until = manual.value, manual.at
            used = max(0.0, state - float(begin["state"]))
            return Usage(used, max(since, start_utc), until, since == start_utc, state=state)

        return await instance.async_add_executor_job(usage)

    async def _async_portal_values(self, rounds: list[Round]) -> dict[int, Value | None]:
        history = self._coordinator.history
        if history is None or not rounds:
            return {}
        instance = get_instance(self._hass)
        wait = getattr(instance, "async_block_till_done", None)
        if wait is not None:
            await wait()
        sid = history.statistic_id
        tz = dt_util.get_default_time_zone()
        wanted = [
            (index, current.at)
            for index, current in enumerate(rounds)
            if index >= len(rounds) - PORTAL_ROUNDS and MAIN_METER not in current.readings
        ]

        def values() -> dict[int, Value | None]:
            out: dict[int, Value | None] = {}
            for index, at in wanted:
                local = at.astimezone(tz)
                start = datetime(
                    local.year, local.month, local.day,
                    local.hour // BUCKET_HOURS * BUCKET_HOURS, tzinfo=tz,
                )
                end = start + timedelta(hours=BUCKET_HOURS)          # místní čas (změna času)
                start_utc, end_utc = dt_util.as_utc(start), dt_util.as_utc(end)
                rows = statistics_during_period(
                    self._hass, start_utc - timedelta(hours=1), end_utc, {sid}, "hour",
                    {"volume": UnitOfVolume.CUBIC_METERS}, {"state"},
                ).get(sid, [])
                # Stav na hranici úseku je stav na konci hodiny, která v ní končí.
                by_end = {
                    _seconds(row["start"]) + 3600: row.get("state") for row in rows
                }
                low = by_end.get(start_utc.timestamp())
                high = by_end.get(end_utc.timestamp())
                if low is None or high is None:
                    out[index] = None    # portál úsek ještě nezveřejnil
                    continue
                out[index] = interpolate(at, start_utc, low, end_utc, high)
            return out

        return await instance.async_add_executor_job(values)


def _seconds(value: Any) -> float:
    return value.timestamp() if isinstance(value, datetime) else float(value)
