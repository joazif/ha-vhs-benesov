"""Políčko "Čas odečtu": jen u odečtu zapisovaného zpětně (např. z fotky)."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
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
    add_meter_entities(entry, async_add_entities, lambda *args: [ReadingClock(*args)])


class ReadingClock(MeterEntity, TimeEntity):
    """Rozepsaný čas příštího odečtu; bez data platí dnes, prázdný znamená teď.

    Po zápisu tlačítkem se vymaže. Rozepsaný odečet platí 15 minut, aby nezůstal viset
    pro odečet zadaný o den později.
    """

    _attr_icon = "mdi:clock-edit-outline"

    def __init__(
        self, manager: SubmeterManager, entry_id: str, meter: Meter, device_info: DeviceInfo
    ) -> None:
        super().__init__(manager, entry_id, meter, device_info, "reading_clock")
        self._attr_translation_key = "main_reading_time" if self._is_main else "reading_time"

    @property
    def native_value(self) -> time | None:
        return self._manager.pending(self._key).clock

    async def async_set_value(self, value: time) -> None:
        self._manager.set_pending(self._key, clock=value)
