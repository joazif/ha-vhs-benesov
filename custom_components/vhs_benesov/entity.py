"""Společný základ entit."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import BASE
from .const import DOMAIN, MAIN_METER
from .coordinator import VhsBenesovCoordinator

if TYPE_CHECKING:
    from .submeters import Meter, SubmeterManager


def main_device_info(coordinator: VhsBenesovCoordinator, entry_id: str) -> DeviceInfo:
    """Zařízení hlavního vodoměru (jedno přihlášení k portálu)."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry_id)},
        name=coordinator.data.meter_id or "Vodoměr",
        manufacturer="Vodohospodářská společnost Benešov",
        model="Dálkový odečet vodoměru",
        serial_number=coordinator.data.meter_id,
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=BASE,
    )


def submeter_device_info(entry_id: str, meter: Meter, main_device_id: str) -> DeviceInfo:
    """Zařízení podružného vodoměru, zařazené pod hlavní vodoměr (podle jeho ID v registru)."""
    key, name, serial = meter.key, meter.name, meter.serial
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry_id}_{key}")},
        name=name,
        # Sériové číslo i v modelu: seznam zařízení ukazuje jen model, ne sériové číslo.
        model=f"Podružný vodoměr · S/N {serial}" if serial else "Podružný vodoměr",
        serial_number=serial,
        via_device_id=main_device_id,
    )


def add_meter_entities(
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    factory: Callable[[SubmeterManager, str, Meter, DeviceInfo], list[Entity]],
) -> None:
    """Entity odečtů pro hlavní vodoměr i každý podružný (ten patří ke své podúrovni)."""
    coordinator: VhsBenesovCoordinator = entry.runtime_data
    manager = coordinator.submeters
    for key, meter in manager.meters.items():
        if key == MAIN_METER:
            device = main_device_info(coordinator, entry.entry_id)
            async_add_entities(factory(manager, entry.entry_id, meter, device))
        else:
            device = submeter_device_info(entry.entry_id, meter, manager.main_device_id)
            async_add_entities(
                factory(manager, entry.entry_id, meter, device), config_subentry_id=key
            )


class MeterEntity(Entity):
    """Entita jednoho vodoměru v bilanci; obnoví se po každé změně odečtů."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, manager: SubmeterManager, entry_id: str, meter: Meter, device_info: DeviceInfo,
        suffix: str,
    ) -> None:
        self._manager = manager
        self._key = meter.key
        self._is_main = meter.key == MAIN_METER
        self._attr_device_info = device_info
        self._attr_unique_id = f"{entry_id}_{meter.key}_{suffix}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.async_add_listener(self.async_write_ha_state))


class VhsBenesovEntity(CoordinatorEntity[VhsBenesovCoordinator]):
    """Entita navázaná na jedno přihlášení (jeden vodoměr)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: VhsBenesovCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_device_info = main_device_info(coordinator, entry_id)
