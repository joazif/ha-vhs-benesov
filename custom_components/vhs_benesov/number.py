"""Políčko "Nový odečet" u každého vodoměru (hlavního i podružných).

Do políčka se napíše stav z číselníku v litrech, nebo v m³ jako na číselníku (nastavení
Jednotka odečtů), u zpětného odečtu i "Datum" a "Čas odečtu",
a tlačítko "Zapsat odečet" ho uloží. Uložený stav ukazuje senzor "Stav vodoměru".

Akce ``vhs_benesov.record_reading`` (API, automatizace) míří na tohle políčko a zapisuje
odečet rovnou, bez tlačítka.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import VhsBenesovConfigEntry
from .const import CONF_READING_UNITS, DEFAULT_READING_UNITS, DOMAIN
from .entity import MeterEntity, add_meter_entities
from .submeters import Meter, SubmeterManager

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VhsBenesovConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    in_m3 = entry.options.get(CONF_READING_UNITS, DEFAULT_READING_UNITS) == "m3"
    add_meter_entities(
        entry, async_add_entities, lambda *args: [NewReadingNumber(*args, in_m3=in_m3)]
    )


def _local(time: Any) -> Any:
    if time is None or time.tzinfo:
        return time
    return time.replace(tzinfo=dt_util.get_default_time_zone())


class NewReadingNumber(MeterEntity, NumberEntity):
    """Rozepsaný stav pro příští odečet (l nebo m³); po zápisu tlačítkem je zase prázdné."""

    _attr_device_class = NumberDeviceClass.WATER
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = 99_999_999_999
    _attr_native_step = 1
    _attr_icon = "mdi:counter"

    def __init__(
        self, manager: SubmeterManager, entry_id: str, meter: Meter, device_info: DeviceInfo,
        *, in_m3: bool = False,
    ) -> None:
        super().__init__(manager, entry_id, meter, device_info, "new_reading")
        self._attr_translation_key = "main_new_reading" if self._is_main else "new_reading"
        # Litry na jednotku políčka; rozepsaný odečet se drží v litrech.
        self._scale = 1000 if in_m3 else 1
        if in_m3:
            self._attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
            self._attr_native_max_value = 99_999_999.999
            self._attr_native_step = 0.001

    @property
    def native_value(self) -> float | None:
        value = self._manager.pending_value(self._key)
        return None if value is None else round(value / self._scale, 4)

    async def async_set_native_value(self, value: float) -> None:
        # Ručičky ukazují nejvýš desetiny litru.
        self._manager.set_pending(self._key, value_l=round(value * self._scale, 1))

    async def async_record_reading(self, value: float, time: Any = None) -> None:
        """Akce record_reading: odečet v litrech s volitelným časem, zapíše se hned."""
        await self._manager.async_record(self._key, value / 1000, _local(time), source="api")

    async def async_delete_reading(self, time: Any = None) -> None:
        """Akce delete_reading: smazat odečet z daného času, bez času poslední."""
        if not await self._manager.async_delete(self._key, _local(time)):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="reading_not_found"
            )
