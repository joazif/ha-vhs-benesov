"""Tlačítko pro ruční aktualizaci dat."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VhsBenesovConfigEntry
from .coordinator import VhsBenesovCoordinator
from .entity import MeterEntity, VhsBenesovEntity, add_meter_entities
from .submeters import Meter, SubmeterManager

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VhsBenesovConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Tlačítka aktualizace a zápisu odečtu u každého vodoměru."""
    async_add_entities(
        [
            RefreshButton(entry.runtime_data, entry.entry_id),
            RefreshHistoryButton(entry.runtime_data, entry.entry_id),
        ]
    )
    add_meter_entities(entry, async_add_entities, lambda *args: [CommitReadingButton(*args)])


class RefreshButton(VhsBenesovEntity, ButtonEntity):
    """Stáhne data hned, bez čekání na další kontrolu."""

    _attr_translation_key = "refresh"
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: VhsBenesovCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_refresh"

    async def async_press(self) -> None:
        """Stáhnout data znovu a přepočítat ztráty (i když portál nic nového nemá)."""
        await self.coordinator.async_refresh_full()
        await self.coordinator.submeters.async_recompute()


class RefreshHistoryButton(VhsBenesovEntity, ButtonEntity):
    """Znovu stáhne historii z portálu a zapíše ji do statistik.

    Bezpečné opakovat: hodnoty jsou vždy stejné a živá data se nepřepisují.
    """

    _attr_translation_key = "refresh_history"
    _attr_icon = "mdi:history"

    def __init__(self, coordinator: VhsBenesovCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_refresh_history"

    async def async_press(self) -> None:
        """Spustit import na pozadí; tlačítko nečeká na dokončení."""
        importer = self.coordinator.history
        if importer is None or importer.running:
            return
        self.coordinator.config_entry.async_create_background_task(
            self.hass, importer.async_import(), "vhs_benesov_history_manual"
        )


class CommitReadingButton(MeterEntity, ButtonEntity):
    """Zapíše rozepsaný odečet (políčka "Nový odečet" a "Čas odečtu") a políčka vyprázdní."""

    _attr_icon = "mdi:content-save-check-outline"

    def __init__(
        self, manager: SubmeterManager, entry_id: str, meter: Meter, device_info: DeviceInfo
    ) -> None:
        super().__init__(manager, entry_id, meter, device_info, "commit_reading")
        self._attr_translation_key = "main_commit_reading" if self._is_main else "commit_reading"

    async def async_press(self) -> None:
        await self._manager.async_commit(self._key)
