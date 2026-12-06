"""Integrace VHS Benešov (dálkové odečty vodoměru) pro Home Assistant."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.number import DOMAIN as NUMBER_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import service
from homeassistant.helpers.typing import ConfigType

from .api import MeterData, VhsBenesovClient
from .const import (
    CONF_READING_UNITS,
    CONF_UNITS,
    DATA_READING_UNITS_APPLIED,
    DATA_UNITS_APPLIED,
    DEFAULT_READING_UNITS,
    DEFAULT_UNITS,
    DOMAIN,
)
from .coordinator import VhsBenesovCoordinator
from .importer import HistoryImporter
from .submeters import SubmeterManager, meters_of

# Zařízení vznikne se senzory; políčka odečtů (number) se na něj jen připojí.
PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.SENSOR, Platform.NUMBER, Platform.DATE, Platform.TIME]

type VhsBenesovConfigEntry = ConfigEntry[VhsBenesovCoordinator]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Čas odečtu bez časové zóny se bere jako místní čas Home Assistantu.
ATTR_VALUE = "value"
ATTR_TIME = "time"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Akce pro zápis odečtů (API, automatizace, skripty)."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "record_reading",
        entity_domain=NUMBER_DOMAIN,
        schema={
            vol.Required(ATTR_VALUE): vol.All(vol.Coerce(float), vol.Range(min=0)),
            vol.Optional(ATTR_TIME): cv.datetime,
        },
        func="async_record_reading",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "delete_reading",
        entity_domain=NUMBER_DOMAIN,
        schema={vol.Optional(ATTR_TIME): cv.datetime},
        func="async_delete_reading",
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: VhsBenesovConfigEntry) -> bool:
    """Nastavit integraci z config entry."""
    client = VhsBenesovClient(entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
    coordinator = VhsBenesovCoordinator(hass, entry, client)

    try:
        # ConfigEntryAuthFailed / ConfigEntryNotReady si HA zpracuje samo.
        await coordinator.async_config_entry_first_refresh()
    except BaseException:
        await client.async_close()
        raise

    entry.runtime_data = coordinator
    try:
        _migrate_unique_id(hass, entry, coordinator.data.meter_id)
        _remove_retired_entities(hass, entry)
        coordinator.history = HistoryImporter(hass, entry.entry_id, coordinator)
        await coordinator.history.async_restore()
        coordinator.submeters = SubmeterManager(hass, entry, coordinator)
        # Hlavní zařízení dřív než entity: podružné vodoměry se pod něj řadí podle jeho ID.
        coordinator.submeters.main_device_id = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)}
        ).id
        await coordinator.submeters.async_load()
        entry.async_on_unload(coordinator.submeters.async_shutdown)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await client.async_close()
        raise
    _apply_units(hass, entry)
    _apply_reading_units(hass, entry)
    # Listener až po úpravách identifikátoru a jednotek, ať nevyvolají znovunačtení.
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    # Statistiku spotřeby (celá historie a doplňování o nové dny) obsluhuje importér na pozadí,
    # ať nezdržuje start integrace ani aktualizaci dat. Po startu a po každé další
    # aktualizaci zjistí, jestli je co zapsat.
    importer = coordinator.history
    submeters = coordinator.submeters

    async def _update_series(data: MeterData, startup: bool) -> None:
        await importer.async_on_update(data, startup=startup)
        # Nové hodiny ve statistice můžou doplnit hodnotu hlavního vodoměru do bilance.
        await submeters.async_recompute()

    def _schedule_series_update(data: MeterData, *, startup: bool = False) -> None:
        entry.async_create_background_task(
            hass, _update_series(data, startup), f"{DOMAIN}_series"
        )

    # Háček, ne posluchač koordinátoru: posluchače se volají i při změně stavu importu.
    coordinator.on_new_data = _schedule_series_update
    entry.async_on_unload(lambda: setattr(coordinator, "on_new_data", None))
    _schedule_series_update(coordinator.data, startup=True)
    return True


# Senzory s objemem vody, kterým se hromadně nastavuje jednotka zobrazení.
VOLUME_SENSOR_KEYS = (
    "meter_index",
    "last_complete_day",
    "consumption_week",
    "consumption_month",
    "day_part_00",
    "day_part_06",
    "day_part_12",
    "day_part_18",
)
UNIT_OF_CHOICE = {"l": UnitOfVolume.LITERS, "m3": UnitOfVolume.CUBIC_METERS}
# Počet desetinných míst podle zvolené jednotky. Bez toho by po převodu na litry zůstaly tři
# desetinná místa z m³ ("912 027,000 l"). V m³ mají všechny tři místa.
DISPLAY_PRECISION = {
    "l": {key: 0 for key in VOLUME_SENSOR_KEYS},
    "m3": {key: 3 for key in VOLUME_SENSOR_KEYS},
}
# Zvýšit, když se změní, co integrace entitám nastavuje (jednotka, přesnost); u už
# nastavených instalací se pak nastavení jednou obnoví.
UNITS_SETTINGS_VERSION = 2


def _units_marker(wanted: str) -> str:
    return f"{wanted}:{UNITS_SETTINGS_VERSION}"


def _apply_units(hass: HomeAssistant, entry: VhsBenesovConfigEntry) -> None:
    """Nastavit zvolenou jednotku a přesnost senzorům s objemem, ale jen při změně volby.

    Při každém spuštění by se přepsaly ruční změny jednotky u jednotlivých entit,
    proto si integrace pamatuje, co už nastavila. Převod hodnot i statistik
    provede Home Assistant (stejná třída jednotek, tedy bez skoku a bez chyb).
    """
    # Velikost písmen se nerozlišuje, ať fungují i hodnoty uložené dřív ("L").
    wanted = str(entry.options.get(CONF_UNITS, DEFAULT_UNITS)).lower()
    applied = str(entry.data.get(DATA_UNITS_APPLIED, "")).lower()
    if wanted not in UNIT_OF_CHOICE or applied == _units_marker(wanted):
        return
    registry = er.async_get(hass)
    for key in VOLUME_SENSOR_KEYS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        if entity_id is None:
            continue
        record = registry.async_get(entity_id)
        # Ostatní volby entity zůstanou zachované.
        options = dict(record.options.get("sensor", {})) if record else {}
        options["unit_of_measurement"] = UNIT_OF_CHOICE[wanted]
        options["display_precision"] = DISPLAY_PRECISION[wanted][key]
        registry.async_update_entity_options(entity_id, "sensor", options)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, DATA_UNITS_APPLIED: _units_marker(wanted)}
    )


# Senzory stavu vodoměrů v jednotce odečtů (u každého vodoměru, resp. nadřazeného).
READING_SENSOR_SUFFIXES = ("reading", "round_reading")


def _apply_reading_units(hass: HomeAssistant, entry: VhsBenesovConfigEntry) -> None:
    """Jednotka odečtů (l / m³) senzorům stavu vodoměrů, jen při změně volby.

    Senzory mají nativně litry (i statistika); m³ je jen zobrazení, převod udělá Home
    Assistant. Nově přidané vodoměry dostanou jednotku přes doporučenou jednotku senzoru.
    """
    wanted = str(entry.options.get(CONF_READING_UNITS, DEFAULT_READING_UNITS)).lower()
    if wanted not in UNIT_OF_CHOICE or entry.data.get(DATA_READING_UNITS_APPLIED) == wanted:
        return
    registry = er.async_get(hass)
    for key in meters_of(entry):
        for suffix in READING_SENSOR_SUFFIXES:
            entity_id = registry.async_get_entity_id(
                "sensor", DOMAIN, f"{entry.entry_id}_{key}_{suffix}"
            )
            if entity_id is None:
                continue
            record = registry.async_get(entity_id)
            options = dict(record.options.get("sensor", {})) if record else {}
            options["unit_of_measurement"] = UNIT_OF_CHOICE[wanted]
            options["display_precision"] = 3 if wanted == "m3" else 0
            registry.async_update_entity_options(entity_id, "sensor", options)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, DATA_READING_UNITS_APPLIED: wanted}
    )


# Senzory, které už integrace nemá. "Dnes" bylo většinu dne prázdné a "včera" ukazovalo
# neúplný den, obojí nahradila "Spotřeba poslední úplný den". "Data za den" ukazovalo totéž
# co "Den spotřeby" (dřív "Poslední úplný den"). Tři senzory "Změna oproti loňsku …" opakovaly
# po částech senzor "Proti loňsku", jejich hodnoty jsou teď v jeho atributech.
RETIRED_SENSORS = (
    "consumption_today",
    "consumption_yesterday",
    "parts_day_date",
    "change_vs_last_year",
    "change_vs_last_year_m3",
    "compare_period",
)


def _remove_retired_entities(hass: HomeAssistant, entry: VhsBenesovConfigEntry) -> None:
    """Smazat z registru entity vyřazených senzorů, ať nezůstanou jako nedostupné."""
    registry = er.async_get(hass)
    for key in RETIRED_SENSORS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        if entity_id:
            registry.async_remove(entity_id)


def _migrate_unique_id(
    hass: HomeAssistant, entry: VhsBenesovConfigEntry, meter_id: str | None
) -> None:
    """Starší instalace mají identifikátor podle loginu; převést na číslo měřidla.

    Když už jiná služba stejné měřidlo má (dva loginy na jedno měřidlo),
    nechá se stávající hodnota - dva záznamy se stejným identifikátorem
    Home Assistant nepřipouští.
    """
    if not meter_id or entry.unique_id == meter_id:
        return
    if any(
        other.unique_id == meter_id and other.entry_id != entry.entry_id
        for other in hass.config_entries.async_entries(DOMAIN)
    ):
        return
    hass.config_entries.async_update_entry(entry, unique_id=meter_id)


# Volby, které už integrace nemá; při migraci se z uloženého nastavení odstraní.
RETIRED_OPTIONS = ("scan_interval_hours",)


async def async_migrate_entry(hass: HomeAssistant, entry: VhsBenesovConfigEntry) -> bool:
    """Jednorázové úpravy uloženého nastavení starších instalací.

    1.1 -> 1.2: interval stahování se už nevolí (kontroluje se každou hodinu), jeho uložená
    hodnota se smaže.
    """
    if entry.version == 1 and entry.minor_version < 2:
        options = {k: v for k, v in entry.options.items() if k not in RETIRED_OPTIONS}
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VhsBenesovConfigEntry) -> bool:
    """Odpojit integraci."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.client.async_close()
    return unloaded


async def _async_reload_entry(hass: HomeAssistant, entry: VhsBenesovConfigEntry) -> None:
    """Po změně nastavení načíst znovu."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: VhsBenesovConfigEntry) -> None:
    """Při smazání integrace uklidit uložený stav importu historie."""
    from homeassistant.helpers.storage import Store

    from .importer import STORE_VERSION
    from .submeters import STORE_VERSION as READINGS_VERSION

    await Store(hass, STORE_VERSION, f"{DOMAIN}.history.{entry.entry_id}").async_remove()
    await Store(hass, READINGS_VERSION, f"{DOMAIN}.readings.{entry.entry_id}").async_remove()
