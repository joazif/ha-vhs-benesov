"""Tlačítko pro ruční aktualizaci dat."""

from __future__ import annotations

from typing import Any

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
            AdoptPortalButton(entry.runtime_data, entry.entry_id),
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


class AdoptPortalButton(VhsBenesovEntity, ButtonEntity):
    """Převezme poslední stav z portálu jako stav hlavního vodoměru pro výpočty.

    Při zdroji „Ručně a tlačítkem“ se data z portálu do spotřeby za období a Kč dostanou
    jen takhle. Ruční odečet má přednost (novější ruční odečet převzetí odmítne).
    """

    _attr_translation_key = "adopt_portal"

    def __init__(self, coordinator: VhsBenesovCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id)
        self._attr_unique_id = f"{entry_id}_adopt_portal"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Po převzetí nebo ručním odečtu se mění, jestli je co nahrát.
        self.async_on_remove(
            self.coordinator.submeters.async_add_listener(self.async_write_ha_state)
        )

    @property
    def icon(self) -> str:
        """Plná ikona, když má portál novější stav, než je stav pro výpočty."""
        if self.coordinator.submeters.portal_is_newer:
            return "mdi:download-circle"
        return "mdi:check-circle-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        newer = self.coordinator.submeters.portal_is_newer
        # Text pro dashboard: prázdný, když není co nahrát.
        return {"nova_data": newer, "popis": "nová data k nahrání" if newer else ""}

    async def async_press(self) -> None:
        await self.coordinator.submeters.async_adopt_portal()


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
