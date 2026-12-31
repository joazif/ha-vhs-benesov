"""Senzory vodoměru."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.recorder import DOMAIN as RECORDER_DOMAIN
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import VhsBenesovConfigEntry
from .api import (
    DAY_PART_HOURS,
    MeterData,
    complete_days,
    format_period,
    latest_complete_day,
    year_over_year,
)
from .const import (
    CONF_BILLING_START,
    CONF_COMPARE_MONTHS,
    CONF_PRICE,
    CONF_READING_UNITS,
    CONF_UNITS,
    DEFAULT_COMPARE_MONTHS,
    DEFAULT_READING_UNITS,
    DEFAULT_UNITS,
    MAIN_METER,
    SOURCE_ENTITY,
    SOURCE_PORTAL,
)
from .coordinator import CHECK_INTERVAL, VhsBenesovCoordinator
from .balance import Balance, Period, Reading
from .billing import Usage
from .entity import (
    MeterEntity,
    VhsBenesovEntity,
    add_meter_entities,
    main_device_info,
    submeter_device_info,
)
from .submeters import Meter, SubmeterManager, is_reset, readings_signature

PARALLEL_UPDATES = 0


def _today() -> date:
    return dt_util.now().date()


def _last_complete_day_l(data: MeterData) -> float | None:
    """Spotřeba posledního dne, který portál zná celý (všechny čtyři kroky)."""
    found = latest_complete_day(data.curve_liters)
    return found[1] if found else None


def _last_complete_day_date(data: MeterData) -> date | None:
    """Den, ke kterému patří spotřeba za poslední úplný den a části dne."""
    found = latest_complete_day(data.curve_liters)
    return found[0] if found else None


def _year_over_year(data: MeterData, months: int) -> dict | None:
    return year_over_year(data.monthly_m3, data.index_day, months)


def _volume_text(m3: float, units: str) -> str:
    """Rozdíl objemu se znaménkem: "+19 535 l", "−4 210 l" (litry) nebo "+19,5 m³"."""
    sign = "+" if m3 > 0 else "−" if m3 < 0 else ""
    if units == "m3":
        number = f"{abs(m3):.1f}".replace(".", ",")
        return f"{sign}{number} m³"
    litres = f"{round(abs(m3) * 1000):,}".replace(",", " ")
    return f"{sign}{litres} l"


def _summary_text(result: dict, units: str) -> str:
    """Věta se znaménkem: "o 42 % víc (+19 535 l)", "o 12 % méně (−4 210 l)"."""
    percent = round(result["change_percent"])
    diff = result["now_m3"] - result["then_m3"]
    if percent == 0:
        return f"stejně jako loni ({_volume_text(diff, units)})"
    word = "víc" if percent > 0 else "méně"
    return f"o {abs(percent)} % {word} ({_volume_text(diff, units)})"


def _compare_summary(data: MeterData, months: int, units: str) -> str | None:
    """Srovnání s loňskem jednou větou (celé měsíce)."""
    result = _year_over_year(data, months)
    return _summary_text(result, units) if result else None


def _months_text(months: int, language: str) -> str:
    """Počet měsíců se správným tvarem slova: "1 měsíc", "3 měsíce", "6 měsíců" (anglicky "months").

    Zástupný text musí být v překladech všech jazyků stejný, tvar slova se proto vybírá tady
    podle jazyka Home Assistantu (v tom se názvy entit překládají).
    """
    if not language.lower().startswith("cs"):
        return f"{months} month" if months == 1 else f"{months} months"
    if months == 1:
        return "1 měsíc"
    if 2 <= months <= 4:
        return f"{months} měsíce"
    return f"{months} měsíců"


def _day_span(first: date, last: date) -> str:
    """"1.–27. 10." (jeden den "1. 10.")."""
    if first == last:
        return f"{first.day}. {first.month}."
    return f"{first.day}.–{last.day}. {last.month}."


def _this_week_m3(data: MeterData) -> float | None:
    """Spotřeba od pondělí do dneška v m³ (z denních hodnot v litrech)."""
    today = _today()
    monday = today - timedelta(days=today.weekday())
    days = [d.value for d in data.daily_liters if monday <= d.day <= today]
    if days:
        return round(sum(days) / 1000, 3)
    # Portál nový den zveřejní se zpožděním (v pondělí ráno ještě chybí). Týden právě začal,
    # takže nula, ale jen když portál jinak data má.
    return 0.0 if data.daily_liters else None


def _this_month_m3(data: MeterData) -> float | None:
    first = _today().replace(day=1)
    for item in data.monthly_m3:
        if item.day == first:
            return item.value
    # Portál přidá nový měsíc do přehledu až po prvním dopočtu (první den měsíce chybí).
    # Měsíc právě začal, takže nula je pravda, ale jen když přehled jinak platí.
    if any(item.day < first for item in data.monthly_m3):
        return 0.0
    return None


def _last_reading(data: MeterData) -> datetime | None:
    # Portál udává čas v místním čase bez zóny.
    if data.last_reading is None:
        return None
    return data.last_reading.replace(tzinfo=dt_util.get_default_time_zone())


@dataclass(frozen=True, kw_only=True)
class VhsSensorDescription(SensorEntityDescription):
    """Popis senzoru s funkcí, která z dat vytáhne hodnotu."""

    value_fn: Callable[..., Any]
    # Senzory srovnání s loňskem berou navíc počet měsíců z nastavení.
    uses_compare_months: bool = False
    # Text s objemem bere i jednotku z nastavení (litry nebo m³).
    uses_units: bool = False


SENSORS: tuple[VhsSensorDescription, ...] = (
    VhsSensorDescription(
        key="meter_index",
        translation_key="meter_index",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        # Bez state_class: HA by si jinak vedl vlastní statistiku ze změn stavu, a ta je kvůli
        # zpoždění portálu o hodiny až půl dne posunutá. Správnou vede statistika spotřeby
        # (importer.py), kterou si uživatel vybírá v grafech a Energy dashboardu.
        suggested_display_precision=3,
        value_fn=lambda d: d.index_m3,
    ),
    VhsSensorDescription(
        key="last_complete_day",
        translation_key="last_complete_day",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=0,
        value_fn=_last_complete_day_l,
    ),
    VhsSensorDescription(
        key="last_complete_day_date",
        translation_key="last_complete_day_date",
        device_class=SensorDeviceClass.DATE,
        icon="mdi:calendar-check",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_last_complete_day_date,
    ),
    VhsSensorDescription(
        key="compare_summary",
        translation_key="compare_summary",
        icon="mdi:compare-horizontal",
        value_fn=_compare_summary,
        uses_compare_months=True,
        uses_units=True,
    ),
    VhsSensorDescription(
        key="consumption_week",
        translation_key="consumption_week",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=_this_week_m3,
    ),
    VhsSensorDescription(
        key="consumption_month",
        translation_key="consumption_month",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=_this_month_m3,
    ),
    VhsSensorDescription(
        key="last_reading",
        translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_last_reading,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VhsBenesovConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(VhsSensor(coordinator, entry.entry_id, d) for d in SENSORS),
            MonthComparisonSensor(coordinator, entry.entry_id),
            LastUpdateSensor(coordinator, entry.entry_id),
            HistoryStatusSensor(coordinator, entry.entry_id),
            *(DayPartSensor(coordinator, entry.entry_id, hour) for hour in DAY_PART_HOURS),
        ]
    )
    # Stav a čas posledního odečtu u každého vodoměru.
    in_reading_m3 = entry.options.get(CONF_READING_UNITS, DEFAULT_READING_UNITS) == "m3"
    add_meter_entities(
        entry,
        async_add_entities,
        lambda *args: [
            MeterReadingSensor(*args, in_m3=in_reading_m3),
            LastReadingTimeSensor(*args),
        ],
    )
    # Fakturační období: spotřeba u každého vodoměru od začátku období (když je nastavené).
    billing = bool(entry.options.get(CONF_BILLING_START))
    price = entry.options.get(CONF_PRICE)
    units_m3 = str(entry.options.get(CONF_UNITS, DEFAULT_UNITS)).lower() == "m3"
    if billing:
        add_meter_entities(
            entry,
            async_add_entities,
            lambda *args: [BillingUsageSensor(*args, price=price, in_m3=units_m3)],
        )
    # Ztráta u každého vodoměru, pod kterým jsou podružné vodoměry.
    manager = coordinator.submeters
    _remove_unused_leaf_sensors(hass, entry.entry_id, manager)
    in_m3 = entry.options.get(CONF_READING_UNITS, DEFAULT_READING_UNITS) == "m3"
    for parent in manager.groups:
        if parent == MAIN_METER:
            device = main_device_info(coordinator, entry.entry_id)
        else:
            device = submeter_device_info(
                entry.entry_id, manager.meters[parent], manager.main_device_id
            )
        entities = [
            LossSensor(manager, entry.entry_id, parent, device),
            RoundReadingSensor(manager, entry.entry_id, parent, device, in_m3=in_m3),
        ]
        if billing:
            entities.append(
                BillingLossSensor(manager, entry.entry_id, parent, device, price=price)
            )
        if parent in manager.leaves:
            # Proti koncovým vodoměrům (hlavní proti součtu bytů), bez společných mezi nimi.
            entities.append(LossSensor(manager, entry.entry_id, parent, device, leaves=True))
            if billing:
                entities.append(
                    BillingLossSensor(
                        manager, entry.entry_id, parent, device, price=price, leaves=True
                    )
                )
        if parent == MAIN_METER:
            async_add_entities(entities)
        else:
            async_add_entities(entities, config_subentry_id=parent)


def _remove_unused_leaf_sensors(hass: HomeAssistant, entry_id: str, manager: SubmeterManager) -> None:
    """Smazat ztráty proti koncovým vodoměrům, kde už mezi vodoměrem a byty nic není.

    Po změně zapojení (odebraný společný vodoměr) by jinak zůstaly jako nedostupné.
    """
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry_id):
        unique = item.unique_id
        for suffix in ("_billing_loss_leaves", "_loss_leaves"):
            if unique.startswith(f"{entry_id}_") and unique.endswith(suffix):
                parent = unique[len(entry_id) + 1:-len(suffix)]
                if parent not in manager.leaves:
                    registry.async_remove(item.entity_id)
                break


class VhsSensor(VhsBenesovEntity, SensorEntity):
    """Jeden údaj z portálu."""

    entity_description: VhsSensorDescription

    def __init__(
        self,
        coordinator: VhsBenesovCoordinator,
        entry_id: str,
        description: VhsSensorDescription,
    ) -> None:
        super().__init__(coordinator, entry_id)
        self.entity_description = description
        self._attr_unique_id = f"{entry_id}_{description.key}"
        if description.key == "compare_summary":
            # Počet měsíců z nastavení do názvu: "Proti loňsku – 3 měsíce". Po změně nastavení
            # se integrace načte znovu, takže název drží krok.
            self._attr_translation_placeholders = {
                "months": _months_text(self._compare_months, coordinator.hass.config.language)
            }

    @property
    def _compare_months(self) -> int:
        options = self.coordinator.config_entry.options
        return int(options.get(CONF_COMPARE_MONTHS, DEFAULT_COMPARE_MONTHS))

    @property
    def _units(self) -> str:
        options = self.coordinator.config_entry.options
        return str(options.get(CONF_UNITS, DEFAULT_UNITS)).lower()

    @property
    def native_value(self) -> Any:
        if self.entity_description.uses_units:
            return self.entity_description.value_fn(
                self.coordinator.data, self._compare_months, self._units
            )
        if self.entity_description.uses_compare_months:
            return self.entity_description.value_fn(self.coordinator.data, self._compare_months)
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self.coordinator.data
        key = self.entity_description.key
        if key == "meter_index":
            at = data.last_reading
            return {
                "stav_k_datu": data.index_day.isoformat() if data.index_day else None,
                "stav_k_casu": at.isoformat() if at else None,
                # Čitelně pro dashboard: „6. 12. 4:42“ (čas odečtu, jak ho ukazuje portál).
                "cas_stavu": f"{at.day}. {at.month}. {at.hour}:{at:%M}" if at else None,
            }
        if key == "last_reading":
            importer = self.coordinator.history
            seen = importer.reading_seen_at if importer else None
            if seen is None or data.last_reading is None:
                return None
            reading = _last_reading(data)
            return {
                "zverejneno": dt_util.as_local(seen).isoformat(),
                "zpozdeni_hodin": round((seen - reading).total_seconds() / 3600, 1),
            }
        if key == "last_complete_day":
            found = latest_complete_day(data.curve_liters)
            return {"den": found[0].isoformat()} if found else None
        if key == "compare_summary":
            result = _year_over_year(data, self._compare_months)
            if not result:
                return None
            return {
                "obdobi": format_period(result),
                "spotreba_m3": round(result["now_m3"], 3),
                "loni_m3": round(result["then_m3"], 3),
                "zmena_procent": round(result["change_percent"], 1),
                "zmena_litry": round((result["now_m3"] - result["then_m3"]) * 1000),
            }
        return None


class MonthComparisonSensor(VhsBenesovEntity, SensorEntity):
    """Tento měsíc do posledního úplného dne proti týmž dnům loni, jednou větou.

    Na rozdíl od srovnání celých měsíců se mění každý den. Počítá se ze statistiky spotřeby.
    """

    _attr_translation_key = "month_vs_last_year"
    _attr_icon = "mdi:calendar-month"

    def __init__(self, coordinator: VhsBenesovCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_month_vs_last_year"

    def _result(self) -> dict[str, Any] | None:
        importer = self.coordinator.history
        return importer.month_comparison if importer else None

    @property
    def native_value(self) -> str | None:
        result = self._result()
        if result is None:
            return None
        units = str(self.coordinator.config_entry.options.get(CONF_UNITS, DEFAULT_UNITS)).lower()
        return _summary_text(result, units)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        result = self._result()
        if result is None:
            return None
        return {
            # "1.–27. 10. 25 vs 1.–27. 10. 26" (loni proti letošku, jako u srovnání měsíců).
            "obdobi": (
                f"{_day_span(result['then_from'], result['then_to'])} {result['then_from'].year % 100:02d}"
                f" vs {_day_span(result['now_from'], result['now_to'])} {result['now_from'].year % 100:02d}"
            ),
            "spotreba_m3": round(result["now_m3"], 3),
            "loni_m3": round(result["then_m3"], 3),
            "zmena_procent": round(result["change_percent"], 1),
        }


class LastUpdateSensor(VhsBenesovEntity, SensorEntity):
    """Kdy naposledy vyšlo stažení dat z portálu."""

    _attr_translation_key = "last_update"
    _attr_icon = "mdi:cloud-check-variant"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: VhsBenesovCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_last_update"

    @property
    def available(self) -> bool:
        """Zůstat dostupný i když poslední pokus selhal - právě pak je vidět."""
        return True

    @property
    def native_value(self) -> str | None:
        """Čas posledního úspěšného kontaktu s portálem: 20.09.2026 23:18.

        Naschvál jako text - časové razítko by Home Assistant vypsal půlkou
        slovy a půlkou číslicemi ("20. září 2026 v 23:18").
        """
        last = self.coordinator.last_success
        return last.strftime("%d.%m.%Y %H:%M") if last else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Strojový čas, jestli poslední pokus prošel a kdy se naposled stáhla celá data."""
        last = self.coordinator.last_success
        full = self.coordinator.last_full
        return {
            "cas": last.isoformat() if last else None,
            "posledni_pokus_uspesny": self.coordinator.last_update_success,
            "posledni_stazeni_dat": full.strftime("%d.%m.%Y %H:%M") if full else None,
            "interval_kontroly_hodin": round(CHECK_INTERVAL.total_seconds() / 3600),
        }


class HistoryStatusSensor(VhsBenesovEntity, SensorEntity):
    """Stav importu historie: co se právě děje a jak je to daleko.

    Stav je čitelný text (například "stahuje se z portálu (38/53 měsíců)"),
    aby bylo průběh vidět přímo na stránce zařízení.
    """

    _attr_translation_key = "history_status"
    _attr_icon = "mdi:history"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: VhsBenesovCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_history_status"

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str:
        importer = self.coordinator.history
        return importer.status.state if importer else "nespuštěno"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        importer = self.coordinator.history
        if importer is None:
            return {}
        status = importer.status
        attrs: dict[str, Any] = {}
        if status.total:
            attrs["postup"] = f"{status.done}/{status.total}"
            attrs["postup_procent"] = status.percent
        attrs["statistika"] = importer.statistic_id
        if status.finished:
            attrs["dokonceno"] = status.finished
        if status.written_to:
            attrs["zapsano_do"] = status.written_to
        if status.first:
            attrs["od"] = status.first
            attrs["do"] = status.last
            attrs["zaznamu"] = status.rows
        if status.detail:
            attrs["poznamka"] = status.detail
        return attrs


# Kolik posledních úplných dnů se bere do průměru, minima a maxima.
CONTEXT_DAYS = 30


class DayPartSensor(VhsBenesovEntity, SensorEntity):
    """Spotřeba v jedné části dne (šestihodinový krok) za poslední úplný den.

    Hodnota je vždy za den, ke kterému portál zná všechny čtyři kroky,
    protože dnešek je většinu dne neúplný. Atribut ``prumer_l`` je průměr téže
    části dne z posledních dnů, aby šlo posoudit, jestli je číslo obvyklé.
    """

    _attr_device_class = SensorDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_suggested_display_precision = 0
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, coordinator: VhsBenesovCoordinator, entry_id: str, hour: int
    ) -> None:
        super().__init__(coordinator, entry_id)
        self._hour = hour
        self._attr_unique_id = f"{entry_id}_day_part_{hour:02d}"
        self._attr_translation_key = f"day_part_{hour:02d}"
        self._attr_icon = {
            0: "mdi:weather-night", 6: "mdi:weather-sunset-up",
            12: "mdi:weather-sunny", 18: "mdi:weather-sunset-down",
        }[hour]

    def _days(self) -> dict:
        return complete_days(self.coordinator.data.curve_liters)

    @property
    def native_value(self) -> float | None:
        days = self._days()
        if not days:
            return None
        return days[max(days)][self._hour]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        days = self._days()
        if not days:
            return None
        recent = sorted(days)[-CONTEXT_DAYS:]
        values = [days[d][self._hour] for d in recent]
        latest = recent[-1]
        total = sum(days[latest].values())
        return {
            "den": latest.isoformat(),
            "podil_dne_procent": round(days[latest][self._hour] / total * 100) if total else None,
            "prumer_l": round(sum(values) / len(values)),
            "dnu_v_prumeru": len(values),
        }


# Kolik posledních období se ukazuje v atributu ``obdobi``.
LOSS_HISTORY = 10


def _litres(m3: float) -> int:
    return round(m3 * 1000)


def _period_attrs(period: Period) -> dict[str, Any]:
    percent = period.percent
    attrs: dict[str, Any] = {
        "od": dt_util.as_local(period.start).isoformat(timespec="minutes"),
        "do": dt_util.as_local(period.end).isoformat(timespec="minutes"),
        "ztrata_l": _litres(period.loss.est),
        "procent": round(percent, 1) if percent is not None else None,
        # Pro dashboard česky: „3,0 %“.
        "procent_text": f"{percent:.1f} %".replace(".", ",") if percent is not None else "",
    }
    if not period.loss.is_exact:
        attrs["rozsah_l"] = [_litres(period.loss.low), _litres(period.loss.high)]
    return attrs


def _when(at: datetime) -> str:
    """Čitelný čas pro dashboard: „9. 12. 11:43“."""
    local = dt_util.as_local(at)
    return f"{local.day}. {local.month}. {local:%H:%M}"


def _comparison_attrs(manager: SubmeterManager, period: Period) -> dict[str, Any]:
    """K jakému času se nadřazený a podružné porovnávají a jestli je nadřazený odhad z portálu."""
    attrs: dict[str, Any] = {
        "cas_porovnani": _when(period.end),
        "hlavni_l": _litres(period.parent.est),
        "podruzne_l": _litres(period.children),
    }
    end = period.parent_end
    attrs["interpolovano"] = end is not None and not end.is_exact
    points = manager.portal_points.get(period.end) if attrs["interpolovano"] else None
    if points is not None:
        first_at, first, second_at, second = points
        attrs["interpolovano_z"] = [
            {"cas": _when(first_at), "stav_l": _litres(first)},
            {"cas": _when(second_at), "stav_l": _litres(second)},
        ]
    return attrs


class LossSensor(SensorEntity):
    """Kolik vody naměřil vodoměr navíc proti součtu svých podružných (poslední období).

    Kladná hodnota znamená, že podružné vodoměry naměřily méně (únik, podměřování, odběr
    bez vodoměru). U hlavního vodoměru z portálu je hodnota odhad uprostřed rozsahu
    ``rozsah_l`` (portál zná spotřebu jen po šesti hodinách).
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "loss"
    _attr_icon = "mdi:water-alert"
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, manager: SubmeterManager, entry_id: str, parent: str, device_info: DeviceInfo,
        *, leaves: bool = False,
    ) -> None:
        self._manager = manager
        self._parent = parent
        # leaves: proti koncovým vodoměrům (hlavní proti součtu bytů), jinak proti přímým podružným.
        self._leaves = leaves
        suffix = "loss_leaves" if leaves else "loss"
        self._attr_unique_id = f"{entry_id}_{parent}_{suffix}"
        self._attr_translation_key = suffix
        self._attr_device_info = device_info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.async_add_listener(self.async_write_ha_state))

    def _result(self) -> Balance | None:
        source = self._manager.leaf_balances if self._leaves else self._manager.balances
        return source.get(self._parent)

    @property
    def native_value(self) -> int | None:
        result = self._result()
        last = result.last if result else None
        return _litres(last.loss.est) if last else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        result = self._result()
        group = self._manager.leaves if self._leaves else self._manager.groups
        children = group.get(self._parent, [])
        attrs: dict[str, Any] = {
            "podruzne": [self._manager.meters[c].name for c in children],
        }
        if result is None:
            return attrs
        attrs["ceka_na_portal"] = result.waiting_for_parent
        if result.skipped_resets:
            attrs["preskoceno_vymena"] = result.skipped_resets
        last = result.last
        if last is None:
            return attrs
        attrs.update(_period_attrs(last))
        # Záporná ztráta = podružné naměřily víc; kladně pro popisek "nadměrek +6 L".
        if attrs["ztrata_l"] < 0:
            attrs["nadmerek_l"] = -attrs["ztrata_l"]
        attrs["nadrazeny_l"] = _litres(last.parent.est)
        # Stav nadřazeného v čase posledního kola (u hlavního z portálu odhad v rozsahu),
        # aby šel na nákresu ukázat vedle odečtů podružných ze stejné chvíle.
        end = dt_util.as_local(last.end)
        attrs["cas_odectu"] = f"{end.day}. {end.month}. {end:%H:%M}"
        if last.parent_end is not None:
            attrs["nadrazeny_stav_l"] = _litres(last.parent_end.est)
            if not last.parent_end.is_exact:
                attrs["nadrazeny_stav_rozsah_l"] = [
                    _litres(last.parent_end.low), _litres(last.parent_end.high)
                ]
        attrs.update(_comparison_attrs(self._manager, last))
        total = result.total()
        if total is not None and len(result.periods) > 1:
            percent = total.percent
            attrs["celkem_od"] = dt_util.as_local(total.start).isoformat(timespec="minutes")
            attrs["celkem_l"] = _litres(total.loss.est)
            attrs["celkem_procent"] = round(percent, 1) if percent is not None else None
        attrs["obdobi"] = [_period_attrs(p) for p in result.periods[-LOSS_HISTORY:]]
        return attrs


def reading_statistics(readings: Sequence[Reading], until: datetime) -> list[StatisticData]:
    """Hodinové řádky statistiky stavu (l) podle času odečtů, do hodiny před ``until``.

    Stav v hodině je poslední odečet do jejího konce, ``sum`` je spotřeba od prvního odečtu.
    Velký pokles stavu (výměna vodoměru) se bere jako nový začátek, jako u total_increasing;
    malý pokles (nepřesný odečet) spotřebu nemění.
    """
    if not readings:
        return []
    hour = readings[0].at.replace(minute=0, second=0, microsecond=0)
    end = until.replace(minute=0, second=0, microsecond=0)
    rows: list[StatisticData] = []
    index, state, total = 0, None, 0.0
    while hour < end:
        hour_end = hour + timedelta(hours=1)
        while index < len(readings) and readings[index].at < hour_end:
            value = readings[index].value * 1000
            if state is not None:
                if value >= state:
                    total += value - state
                elif is_reset(state, value):
                    total += value
            state = value
            index += 1
        rows.append(StatisticData(start=hour, state=round(state, 3), sum=round(total, 3)))
        hour = hour_end
    return rows


def _suggest_reading_unit(entity: SensorEntity, in_m3: bool) -> None:
    """Doporučená jednotka a přesnost podle nastavení Jednotka odečtů (pro nové entity)."""
    if in_m3:
        entity._attr_suggested_unit_of_measurement = UnitOfVolume.CUBIC_METERS
        entity._attr_suggested_display_precision = 3


class RoundReadingSensor(SensorEntity):
    """Stav nadřazeného vodoměru v čase posledního kola odečtů (l).

    U hlavního vodoměru z portálu je to odhad (rozsah v atributu ``rozsah_l``), aby šel
    na nákresu ukázat vedle odečtů podružných ze stejné chvíle.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "round_reading"
    _attr_icon = "mdi:counter"
    _attr_device_class = SensorDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_suggested_display_precision = 0

    def __init__(
        self, manager: SubmeterManager, entry_id: str, parent: str, device_info: DeviceInfo,
        *, in_m3: bool = False,
    ) -> None:
        self._manager = manager
        self._parent = parent
        self._attr_unique_id = f"{entry_id}_{parent}_round_reading"
        self._attr_device_info = device_info
        _suggest_reading_unit(self, in_m3)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.async_add_listener(self.async_write_ha_state))

    def _last(self) -> Period | None:
        result = self._manager.balances.get(self._parent)
        return result.last if result else None

    @property
    def native_value(self) -> int | None:
        last = self._last()
        if last is None or last.parent_end is None:
            return None
        return _litres(last.parent_end.est)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        last = self._last()
        if last is None or last.parent_end is None:
            return None
        end = dt_util.as_local(last.end)
        attrs: dict[str, Any] = {"cas_odectu": f"{end.day}. {end.month}. {end:%H:%M}"}
        if not last.parent_end.is_exact:
            attrs["rozsah_l"] = [_litres(last.parent_end.low), _litres(last.parent_end.high)]
        return attrs


def _first_change(
    old: Sequence[Reading] | None, new: Sequence[Reading]
) -> datetime | None:
    """Čas nejstaršího přidaného, smazaného nebo změněného odečtu; None = vše znovu."""
    if old is None:
        return None
    for before, after in zip(old, new):
        if before != after:
            return min(before.at, after.at)
    if len(old) == len(new):
        return None
    return (old if len(old) > len(new) else new)[min(len(old), len(new))].at


class MeterReadingSensor(MeterEntity, SensorEntity):
    """Stav vodoměru z posledního odečtu (l).

    Graf historie v HA ukazuje stav podle času zápisu, odečty se ale zapisují i zpětně.
    Senzor proto po každé změně odečtů přepíše svou dlouhodobou statistiku podle času
    odečtů (po hodinách); nové hodiny pak doplňuje rekordér jako u každého senzoru.
    """

    _attr_device_class = SensorDeviceClass.WATER
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:counter"

    def __init__(
        self, manager: SubmeterManager, entry_id: str, meter: Meter, device_info: DeviceInfo,
        *, in_m3: bool = False,
    ) -> None:
        super().__init__(manager, entry_id, meter, device_info, "reading")
        self._attr_translation_key = "main_reading" if self._is_main else "reading"
        _suggest_reading_unit(self, in_m3)
        self._imported: tuple[Reading, ...] | None = None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.async_add_listener(self._async_changed))
        self._async_changed()

    @callback
    def _async_changed(self) -> None:
        self.async_write_ha_state()
        readings = tuple(self._manager.readings.get(self._key, ()))
        if readings == self._imported or not readings:
            return
        signature = readings_signature(readings)
        if (
            self._imported is None
            and self._manager.statistics_signatures.get(self._key) == signature
        ):
            self._imported = readings        # po startu: statistika už odpovídá odečtům
            return
        rows = reading_statistics(readings, dt_util.utcnow())
        since = _first_change(self._imported, readings)
        if since is not None:
            # Hodiny před první změnou se nemění, stačí přepsat zbytek.
            hour = since.replace(minute=0, second=0, microsecond=0)
            rows = [row for row in rows if row["start"] >= hour]
        self._imported = readings
        self._manager.mark_statistics(self._key, signature)
        if not rows:
            return
        async_import_statistics(
            self.hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=None,
                source=RECORDER_DOMAIN,
                statistic_id=self.entity_id,
                unit_class="volume",
                unit_of_measurement=UnitOfVolume.LITERS,
            ),
            rows,
        )

    @property
    def native_value(self) -> float | None:
        reading = self._manager.calculation_reading(self._key)
        return round(reading.value * 1000, 3) if reading else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        reading = self._manager.calculation_reading(self._key)
        meter = self._manager.meters[self._key]
        attrs: dict[str, Any] = {"pocet_odectu": len(self._manager.readings.get(self._key, []))}
        if reading is not None:
            attrs["cas_odectu"] = dt_util.as_local(reading.at).isoformat(timespec="minutes")
            attrs["cas_stavu"] = _when(reading.at)
            attrs["zdroj"] = reading.source
            if reading.source == SOURCE_PORTAL:
                added = f", nahráno {_when(reading.added)}" if reading.added else ""
                attrs["zdroj_text"] = f"z portálu{added}"
                # Pro dashboard jedním řádkem: odkud stav je a k jakému času.
                attrs["popis"] = f"z portálu {_when(reading.at)}"
            else:
                attrs["zdroj_text"] = "ruční odečet"
                attrs["popis"] = f"ruční odečet {_when(reading.at)}"
        if self._is_main:
            attrs["nova_data_z_portalu"] = self._manager.portal_is_newer
        if meter.source == SOURCE_ENTITY and meter.source_entity:
            attrs["entita"] = meter.source_entity
        return attrs


class LastReadingTimeSensor(MeterEntity, SensorEntity):
    """Kdy byl vodoměr naposledy odečten (čas odečtu, ne čas zápisu)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"

    def __init__(
        self, manager: SubmeterManager, entry_id: str, meter: Meter, device_info: DeviceInfo
    ) -> None:
        super().__init__(manager, entry_id, meter, device_info, "last_reading_time")
        self._attr_translation_key = (
            "main_last_reading_time" if self._is_main else "last_reading_time"
        )

    @property
    def native_value(self) -> datetime | None:
        reading = self._manager.calculation_reading(self._key)
        return reading.at if reading else None


def _day_text(at: datetime) -> str:
    local = dt_util.as_local(at)
    return f"{local.day}. {local.month}. {local.year}"


def _money(m3: float, price: float | None) -> int | None:
    return None if price is None else round(m3 * price)


def _money_text(kc: int) -> str:
    """Částka s mezerou mezi tisíci, jak se v Česku píše: "1 250 Kč"."""
    return f"{kc:,}".replace(",", "\u00a0").replace("-", "−") + "\u00a0Kč"


def _period_info(manager: SubmeterManager) -> dict[str, Any]:
    """Začátek a konec fakturačního období (konec = poslední den období)."""
    if manager.billing_period is None:
        return {}
    start, end = manager.billing_period
    return {
        "obdobi_od": _day_text(start),
        "obdobi_do": _day_text(end - timedelta(days=1)),
    }


class BillingUsageSensor(MeterEntity, SensorEntity):
    """Spotřeba vodoměru od začátku fakturačního období (l).

    Hlavní vodoměr bere stav z portálu (při zdroji Portál), podružné z odečtů. Stav na
    začátku období se dopočítá z odečtů kolem něj; atribut ``od`` říká, odkdy se opravdu
    počítá (bez odečtu před začátkem od prvního odečtu v období).
    """

    _attr_device_class = SensorDeviceClass.WATER
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:receipt-text-outline"
    _attr_translation_key = "billing_usage"

    def __init__(
        self, manager: SubmeterManager, entry_id: str, meter: Meter, device_info: DeviceInfo,
        *, price: float | None = None, in_m3: bool = False,
    ) -> None:
        super().__init__(manager, entry_id, meter, device_info, "billing_usage")
        self._price = price
        if in_m3:
            self._attr_suggested_unit_of_measurement = UnitOfVolume.CUBIC_METERS
            self._attr_suggested_display_precision = 3

    def _unallocated(self, usage: Usage, total_kc: int) -> dict[str, Any]:
        """Kolik z hlavního zatím nikdo nemá: hlavní minus součet koncových vodoměrů (bytů).

        Ceny bytů se sečtou zaokrouhlené, jak je ukazují jejich senzory. Patří sem voda
        po posledním odečtu bytů, úsek bytů bez odečtu na začátku období, který nejde
        rozdělit, dorovnání na celé m³ a ztráty. Prázdné, když některý byt spotřebu nemá.
        """
        manager = self._manager
        ends = manager.leaves.get(MAIN_METER) or manager.groups.get(MAIN_METER, [])
        found = [manager.billing_usage.get(key) for key in ends]
        if not ends or any(u is None for u in found):
            return {}
        litres = usage.used - sum(u.used for u in found if u is not None)
        kc = total_kc - sum(_money(u.used, self._price) or 0 for u in found if u is not None)
        return {
            "nerozuctovano_l": _litres(litres),
            "nerozuctovano_kc": kc,
            "nerozuctovano": _money_text(kc),
        }

    @property
    def last_reset(self) -> datetime | None:
        period = self._manager.billing_period
        return period[0] if period else None

    @property
    def native_value(self) -> int | None:
        usage = self._manager.billing_usage.get(self._key)
        return _litres(usage.used) if usage else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        attrs = _period_info(self._manager)
        usage = self._manager.billing_usage.get(self._key)
        if usage is None or not attrs:
            return attrs or None
        attrs["od"] = dt_util.as_local(usage.since).isoformat(timespec="minutes")
        attrs["do"] = dt_util.as_local(usage.until).isoformat(timespec="minutes")
        attrs["presny_zacatek"] = usage.exact_start
        if usage.filled is not None:
            # Začátek období dopočtený ze společného vodoměru (výměna, chybějící odečet).
            attrs["dopocteno_l"] = _litres(usage.filled)
        if usage.before:
            # Voda od celého m³ do začátku období; VHS fakturuje celé m³, fakturuje ji teď.
            attrs["pred_zacatkem_l"] = _litres(usage.before)
        if self._price is not None:
            attrs["cena_kc"] = _money(usage.used, self._price)
            attrs["cena"] = _money_text(attrs["cena_kc"])
            if self._key == MAIN_METER:
                attrs.update(self._unallocated(usage, attrs["cena_kc"]))
        projection = usage.projection(self._manager.billing_period[1])
        if projection is not None:
            attrs["odhad_l"] = _litres(projection)
            if self._price is not None:
                attrs["odhad_kc"] = _money(projection, self._price)
                attrs["odhad_cena"] = _money_text(attrs["odhad_kc"])
        return attrs


class BillingLossSensor(SensorEntity):
    """Ztráta pod vodoměrem od začátku fakturačního období (l).

    Součet ztrát mezi koly odečtů; období přes začátek fakturace se započítá poměrnou částí.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "billing_loss"
    _attr_icon = "mdi:water-alert-outline"
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS

    def __init__(
        self, manager: SubmeterManager, entry_id: str, parent: str, device_info: DeviceInfo,
        *, price: float | None = None, leaves: bool = False,
    ) -> None:
        self._manager = manager
        self._parent = parent
        self._price = price
        self._leaves = leaves
        suffix = "billing_loss_leaves" if leaves else "billing_loss"
        self._attr_unique_id = f"{entry_id}_{parent}_{suffix}"
        self._attr_translation_key = suffix
        self._attr_device_info = device_info

    def _loss(self) -> Period | None:
        source = self._manager.leaf_billing_loss if self._leaves else self._manager.billing_loss
        return source.get(self._parent)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.async_add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> int | None:
        loss = self._loss()
        return _litres(loss.loss.est) if loss else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        attrs = _period_info(self._manager)
        loss = self._loss()
        if loss is None or not attrs:
            return attrs or None
        attrs.update(_period_attrs(loss))
        if attrs["ztrata_l"] < 0:
            attrs["nadmerek_l"] = -attrs["ztrata_l"]
        attrs["nadrazeny_l"] = _litres(loss.parent.est)
        attrs.update(_comparison_attrs(self._manager, loss))
        start = dt_util.as_local(loss.start)
        # Odkdy se opravdu porovnává, jen když to není začátek období (bez odečtů všech
        # na začátku období se porovnává až od prvního kola); jinak prázdné pro dashboard.
        later = self._manager.billing_period is not None and loss.start > self._manager.billing_period[0]
        attrs["od_text"] = f"od {start.day}. {start.month}." if later else ""
        group = self._manager.leaves if self._leaves else self._manager.groups
        attrs["podruzne"] = [self._manager.meters[c].name for c in group.get(self._parent, [])]
        usage = self._manager.billing_usage.get(self._parent)
        if usage is not None and usage.before:
            # Jen pro informaci: faktura počítá hlavní od celého m³, tahle voda ale proběhla
            # před začátkem období, takže do ztráty nepatří.
            attrs["posunuty_zacatek_l"] = _litres(usage.before)
        if self._price is not None:
            attrs["cena_kc"] = _money(loss.loss.est, self._price)
            attrs["cena"] = _money_text(attrs["cena_kc"])
        return attrs
