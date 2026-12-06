"""Políčko "Datum odečtu": jen u odečtu zapisovaného zpětně (např. z fotky)."""

from __future__ import annotations

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VhsBenesovConfigEntry
from .entity import MeterEntity, add_meter_entities
from .submeters import Meter, SubmeterManager

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VhsBenesovConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    add_meter_entities(entry, async_add_entities, lambda *args: [ReadingDate(*args)])


class ReadingDate(MeterEntity, DateEntity):
    """Rozepsané datum příštího odečtu; prázdné znamená dnes. Po zápisu se vymaže."""

    _attr_icon = "mdi:calendar-edit-outline"

    def __init__(
        self, manager: SubmeterManager, entry_id: str, meter: Meter, device_info: DeviceInfo
    ) -> None:
        super().__init__(manager, entry_id, meter, device_info, "reading_date")
        self._attr_translation_key = "main_reading_date" if self._is_main else "reading_date"

    @property
    def native_value(self) -> date | None:
        return self._manager.pending(self._key).day

    async def async_set_value(self, value: date) -> None:
        self._manager.set_pending(self._key, day=value)
