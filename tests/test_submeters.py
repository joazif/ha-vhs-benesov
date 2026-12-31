"""Podružné vodoměry: zadávání odečtů (ručně, akcí, z entity) a senzory ztráty."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import storage
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.vhs_benesov import api
from custom_components.vhs_benesov.const import (
    CONF_MAIN_SOURCE,
    CONF_OFFSET_L,
    CONF_PARENT,
    CONF_SOURCE,
    CONF_SOURCE_ENTITY,
    CONF_UNITS,
    DOMAIN,
    MAIN_METER,
    SUBENTRY_SUBMETER,
)

CLIENT = "custom_components.vhs_benesov.api.VhsBenesovClient"
STAT_ID = "vhs_benesov:12345_xx_0000001_consumption"


@pytest.fixture(autouse=True)
async def _enable(recorder_mock, enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def _portal():
    """Portál bez sítě po celý test (i při znovunačtení po změně podružných vodoměrů)."""
    always_new = api.ReadingProbe(datetime(1999, 1, 1), -1.0)
    with (
        patch(f"{CLIENT}.async_probe", return_value=always_new),
        patch(f"{CLIENT}.async_fetch_all", side_effect=lambda *a, **k: _data()),
    ):
        yield


def _data() -> api.MeterData:
    today = dt_util.now().date()
    return api.MeterData(
        meter_id="12345-XX-0000001",
        last_reading=datetime(2026, 9, 29, 17, 42),
        daily_liters=[api.DayValue(date.fromordinal(today.toordinal() - 1), 875.0)],
        daily_index_m3=[api.DayValue(today, 911.695)],
        monthly_m3=[api.DayValue(today.replace(day=1), 20.278)],
    )


def _sub(sid: str, title: str, parent: str = MAIN_METER, **extra) -> ConfigSubentryData:
    return ConfigSubentryData(
        subentry_id=sid,
        subentry_type=SUBENTRY_SUBMETER,
        title=title,
        unique_id=None,
        data={CONF_PARENT: parent, CONF_SOURCE: "manual", CONF_SOURCE_ENTITY: None,
              CONF_OFFSET_L: 0.0, **extra},
    )


def _entry(subs=(), **options) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, unique_id="0000000000", title="12345-XX-0000001",
        data={CONF_USERNAME: "0000000000", CONF_PASSWORD: "heslo"},
        options={CONF_UNITS: "m3", **options},
        subentries_data=list(subs),
    )


HOUSE = (
    _sub("spol_a", "Společný A"),
    _sub("byt1", "Byt 1", "spol_a"),
    _sub("byt2", "Byt 2", "spol_a"),
    _sub("spol_b", "Společný B"),
    _sub("byt3", "Byt 3", "spol_b"),
    _sub("byt4", "Byt 4", "spol_b"),
)


async def _setup(hass, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


def _entity(hass, entry, domain, key, suffix) -> str:
    unique = f"{entry.entry_id}_{key}_{suffix}"
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, unique)
    assert entity_id, (domain, key, suffix)
    return entity_id


def _number(hass, entry, key) -> str:
    """Políčko "Nový odečet" (cíl akcí record_reading a delete_reading)."""
    return _entity(hass, entry, "number", key, "new_reading")


def _reading(hass, entry, key):
    """Senzor "Stav vodoměru"."""
    return hass.states.get(_entity(hass, entry, "sensor", key, "reading"))


def _reading_time(hass, entry, key):
    """Senzor "Čas posledního odečtu"."""
    return hass.states.get(_entity(hass, entry, "sensor", key, "last_reading_time"))


async def _set_date(hass, entry, key, day):
    await hass.services.async_call(
        "date", "set_value", {"entity_id": _entity(hass, entry, "date", key, "reading_date"), "date": day},
        blocking=True,
    )


async def _set_clock(hass, entry, key, clock):
    await hass.services.async_call(
        "time", "set_value", {"entity_id": _entity(hass, entry, "time", key, "reading_clock"), "time": clock},
        blocking=True,
    )


async def _enter(hass, entry, key, litres, when=None):
    """Jako v aplikaci: Nový odečet, u zpětného odečtu Datum a Čas, a tlačítko Zapsat odečet."""
    await hass.services.async_call(
        "number", "set_value", {"entity_id": _number(hass, entry, key), "value": litres}, blocking=True
    )
    if when is not None:
        await _set_date(hass, entry, key, when.date())
        await _set_clock(hass, entry, key, when.time())
    await hass.services.async_call(
        "button", "press", {"entity_id": _entity(hass, entry, "button", key, "commit_reading")},
        blocking=True,
    )
    await hass.async_block_till_done()


def _loss(hass, entry, parent):
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{parent}_loss")
    return hass.states.get(entity_id) if entity_id else None


async def _record(hass, entity_id, value, time=None):
    data = {"entity_id": entity_id, "value": value}
    if time is not None:
        data["time"] = time
    await hass.services.async_call(DOMAIN, "record_reading", data, blocking=True)
    await hass.async_block_till_done()


def _local(days_ago: int, hour: int, minute: int = 0) -> datetime:
    day = dt_util.now().date() - timedelta(days=days_ago)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=dt_util.get_default_time_zone())


# ---------------------------------------------------------------------------


async def test_each_meter_gets_a_device_with_an_input_and_parents_a_loss_sensor(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)

    byt2 = registry.async_get(_number(hass, entry, "byt2"))
    assert byt2.config_subentry_id == "byt2"
    device = devices.async_get(byt2.device_id)
    assert device.name == "Byt 2"
    assert hass.states.get(_number(hass, entry, "byt2")).attributes["friendly_name"] == "Byt 2 New reading"
    assert _reading(hass, entry, "byt2").attributes["friendly_name"] == "Byt 2 Meter reading"
    assert _reading(hass, entry, "byt2").attributes["unit_of_measurement"] == "L"
    for domain, suffix in (
        ("sensor", "last_reading_time"), ("date", "reading_date"), ("time", "reading_clock"),
        ("button", "commit_reading"),
    ):
        assert registry.async_get(_entity(hass, entry, domain, "byt2", suffix)).device_id == device.id

    # Ruční odečet hlavního vodoměru je na zařízení hlavního vodoměru (pod něj patří i podružné).
    main_number = registry.async_get(_number(hass, entry, MAIN_METER))
    main_device = devices.async_get(main_number.device_id)
    assert (DOMAIN, entry.entry_id) in main_device.identifiers
    assert device.via_device_id == main_device.id

    # Ztráta jen u vodoměrů, pod kterými něco je.
    assert _loss(hass, entry, MAIN_METER) is not None
    assert _loss(hass, entry, "spol_a") is not None
    assert _loss(hass, entry, "spol_b") is not None
    assert _loss(hass, entry, "byt2") is None
    assert _loss(hass, entry, "spol_a").attributes["podruzne"] == ["Byt 1", "Byt 2"]


async def test_manual_input_and_api_with_time_compute_branch_loss(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    spol_a, byt1, byt2 = (_number(hass, entry, k) for k in ("spol_a", "byt1", "byt2"))

    # První kolo přes API s časem fotky, druhé ručně (teď).
    await _record(hass, spol_a, 44090, _local(2, 15, 40))
    await _record(hass, byt1, 20379, _local(2, 15, 42))
    await _record(hass, byt2, 57, _local(2, 15, 45))
    for key, litres in (("spol_a", 45205), ("byt1", 20816), ("byt2", 745)):
        await _enter(hass, entry, key, litres)

    state = _reading(hass, entry, "spol_a")
    assert float(state.state) == pytest.approx(45205)
    assert state.attributes["pocet_odectu"] == 2
    assert state.attributes["zdroj"] == "manual"
    # Políčka se po zápisu vyprázdní.
    assert hass.states.get(spol_a).state == "unknown"

    loss = _loss(hass, entry, "spol_a")
    assert int(loss.state) == -10                       # 1 115 l proti 1 125 l v bytech
    assert loss.attributes["nadmerek_l"] == 10
    assert loss.attributes["unit_of_measurement"] == "L"
    assert loss.attributes["nadrazeny_l"] == 1115
    assert loss.attributes["podruzne_l"] == 1125
    assert loss.attributes["procent"] == pytest.approx(-0.9)
    assert "rozsah_l" not in loss.attributes               # přesné
    assert len(loss.attributes["obdobi"]) == 1


async def test_correction_within_half_an_hour_replaces_the_reading(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    spol_a = _number(hass, entry, "spol_a")
    await _record(hass, spol_a, 31250, _local(1, 22, 40))
    await _record(hass, spol_a, 45205, _local(1, 22, 50))     # překlep opraven
    state = _reading(hass, entry, "spol_a")
    assert state.attributes["pocet_odectu"] == 1
    assert float(state.state) == pytest.approx(45205)

    await hass.services.async_call(
        DOMAIN, "delete_reading", {"entity_id": spol_a}, blocking=True
    )
    await hass.async_block_till_done()
    assert _reading(hass, entry, "spol_a").state == "unknown"
    assert _reading_time(hass, entry, "spol_a").state == "unknown"


async def test_reading_in_the_future_is_refused(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    with pytest.raises(ServiceValidationError):
        await _record(hass, _number(hass, entry, "spol_a"), 31000, dt_util.now() + timedelta(hours=2))


async def test_readings_survive_a_restart(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    await _record(hass, _number(hass, entry, "byt2"), 745, _local(1, 22, 40))
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    state = _reading(hass, entry, "byt2")
    assert float(state.state) == pytest.approx(745)
    assert state.attributes["zdroj"] == "api"


async def test_entity_source_with_offset_is_read_when_another_meter_is_recorded(hass: HomeAssistant):
    subs = (
        _sub("spol_a", "Společný A"),
        _sub("byt1", "Byt 1", "spol_a", **{CONF_SOURCE: "entity",
                                         CONF_SOURCE_ENTITY: "sensor.esp_voda",
                                         CONF_OFFSET_L: -55}),
        _sub("byt2", "Byt 2", "spol_a"),
    )
    entry = _entry(subs)
    await _setup(hass, entry)
    hass.states.async_set("sensor.esp_voda", "20434", {"unit_of_measurement": "L"})
    await _enter(hass, entry, "spol_a", 44090)
    await _enter(hass, entry, "byt2", 57)

    state = _reading(hass, entry, "byt1")
    assert float(state.state) == pytest.approx(20379)        # 20 434 l − 55 l
    assert state.attributes["zdroj"] == "entity"
    assert state.attributes["entita"] == "sensor.esp_voda"


async def test_removed_subentry_takes_its_entities_and_readings_with_it(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    await _record(hass, _number(hass, entry, "byt4"), 4473454, _local(1, 22, 40))
    assert hass.config_entries.async_remove_subentry(entry, "byt4")
    await hass.async_block_till_done(wait_background_tasks=True)

    registry = er.async_get(hass)
    assert registry.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_byt4_new_reading") is None
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_byt4_reading") is None
    # Skupina B má teď jen Byt 3a.
    assert _loss(hass, entry, "spol_b").attributes["podruzne"] == ["Byt 3"]
    manager = entry.runtime_data.submeters
    assert "byt4" not in manager.readings or not manager.readings["byt4"]


async def test_readings_store_is_removed_with_the_integration(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    await _record(hass, _number(hass, entry, "spol_a"), 31000, _local(1, 22, 40))
    store = storage.Store(hass, 1, f"{DOMAIN}.readings.{entry.entry_id}")
    assert (await store.async_load())["readings"]["spol_a"]
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    fresh = storage.Store(hass, 1, f"{DOMAIN}.readings.{entry.entry_id}")
    assert await fresh.async_load() is None


# ---------------------------------------------------------------------------
# Hlavní vodoměr: portál, nebo ručně
# ---------------------------------------------------------------------------


async def _write_portal(hass, start: datetime, hours: int, first_state: float, per_hour: float):
    """Hodinové řádky statistiky spotřeby (jako je zapisuje import z portálu)."""
    rows = []
    state = first_state
    for i in range(hours):
        state += per_hour
        rows.append({"start": dt_util.as_utc(start + timedelta(hours=i)), "state": state, "sum": state - first_state})
    async_add_external_statistics(
        hass,
        {
            "source": DOMAIN, "statistic_id": STAT_ID, "name": "Spotřeba vody (VHS Benešov)",
            "unit_of_measurement": "m³", "has_sum": True, "mean_type": StatisticMeanType.NONE,
            "unit_class": "volume",
        },
        rows,
    )
    await async_wait_recording_done(hass)


async def test_main_loss_uses_portal_range_and_waits_for_the_portal(hass: HomeAssistant):
    entry = _entry(HOUSE[:1] + HOUSE[3:4])          # jen oba společné pod hlavním
    await _setup(hass, entry)
    spol_a, spol_b = _number(hass, entry, "spol_a"), _number(hass, entry, "spol_b")

    # Portál zná den před třemi dny od půlnoci do 24:00, 10 l za hodinu.
    await _write_portal(hass, _local(3, 0), 24, 950.0, 0.010)

    await _record(hass, spol_a, 29000, _local(3, 9, 0))
    await _record(hass, spol_b, 18000, _local(3, 9, 5))
    await _record(hass, spol_a, 29050, _local(3, 15, 0))
    await _record(hass, spol_b, 18060, _local(3, 15, 5))
    # Třetí kolo dnes: portál ho ještě nezná.
    await _record(hass, spol_a, 29500, _local(0, 0, 10))
    await _record(hass, spol_b, 18300, _local(0, 0, 12))

    loss = _loss(hass, entry, MAIN_METER)
    assert loss.attributes["ceka_na_portal"] is True
    # 9:02 -> 15:02 je v úsecích 6–12 a 12–18: hlavní +0,060 m³ odhadem, rozsah 0 až 0,120.
    assert loss.attributes["nadrazeny_l"] == 60
    assert loss.attributes["podruzne_l"] == 110
    assert int(loss.state) == -50
    assert loss.attributes["rozsah_l"] == [-110, 10]
    # Stav hlavního v čase kola (pro nákres vedle odečtů podružných), z portálu jako rozsah.
    low, high = loss.attributes["nadrazeny_stav_rozsah_l"]
    assert low <= loss.attributes["nadrazeny_stav_l"] <= high


async def test_main_manual_mode_prefers_manual_readings_over_the_portal(hass: HomeAssistant):
    entry = _entry(HOUSE[:1], **{CONF_MAIN_SOURCE: "manual"})
    await _setup(hass, entry)
    await _write_portal(hass, _local(3, 0), 24, 950.0, 0.010)
    main, spol_a = _number(hass, entry, MAIN_METER), _number(hass, entry, "spol_a")
    await _record(hass, spol_a, 29000, _local(3, 9, 0))
    await _record(hass, spol_a, 29050, _local(3, 15, 0))
    # Bez ručních odečtů hlavního se jeho stav v kolech odhadne z portálu (označeně).
    loss = _loss(hass, entry, MAIN_METER)
    assert int(loss.state) == 10                                  # 60 odhadem − 50
    assert loss.attributes["interpolovano"] is True
    assert len(loss.attributes["interpolovano_z"]) == 2

    await _record(hass, main, 951000, _local(3, 9, 1))
    await _record(hass, main, 951070, _local(3, 15, 1))
    loss = _loss(hass, entry, MAIN_METER)
    assert int(loss.state) == 20
    assert loss.attributes["interpolovano"] is False
    assert loss.attributes["hlavni_l"] == 70
    assert loss.attributes["podruzne_l"] == 50
    assert "nadmerek_l" not in loss.attributes          # kladná ztráta
    assert "rozsah_l" not in loss.attributes
    assert loss.attributes["nadrazeny_stav_l"] == 951070
    assert "nadrazeny_stav_rozsah_l" not in loss.attributes
    when = _local(3, 15, 1)
    assert loss.attributes["cas_odectu"] == f"{when.day}. {when.month}. 15:01"
    assert loss.attributes["ceka_na_portal"] is False


# ---------------------------------------------------------------------------
# Nastavení
# ---------------------------------------------------------------------------


async def test_add_submeter_flow_and_reconfigure(hass: HomeAssistant):
    entry = _entry(HOUSE[:1])
    await _setup(hass, entry)

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_SUBMETER), context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    parents = result["data_schema"].schema[CONF_PARENT].config["options"]
    assert [p["value"] for p in parents] == [MAIN_METER, "spol_a"]

    # Ruční zdroj nemá pole pro entitu; zdroj z entity ji chce v dalším kroku.
    assert CONF_SOURCE_ENTITY not in result["data_schema"].schema
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Byt 1", CONF_PARENT: "spol_a", CONF_SOURCE: "entity"},
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "entity"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_SOURCE_ENTITY: "sensor.esp_voda", CONF_OFFSET_L: -55},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    byt1 = next(s for s in entry.subentries.values() if s.title == "Byt 1")
    assert byt1.data[CONF_PARENT] == "spol_a" and byt1.data[CONF_OFFSET_L] == -55
    assert _loss(hass, entry, "spol_a") is not None             # po znovunačtení má A ztrátu

    # Úprava: vodoměr nemůže být pod sebou ani pod svými podružnými.
    result = await entry.start_subentry_reconfigure_flow(hass, "spol_a")
    parents = result["data_schema"].schema[CONF_PARENT].config["options"]
    assert [p["value"] for p in parents] == [MAIN_METER]


async def test_options_offer_main_source(hass: HomeAssistant):
    entry = _entry()
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"compare_months": "3", "units": "m3", CONF_MAIN_SOURCE: "manual"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options[CONF_MAIN_SOURCE] == "manual"


async def test_entity_source_is_looked_up_in_history_for_a_past_reading(hass: HomeAssistant, freezer):
    subs = (
        _sub("spol_a", "Společný A"),
        _sub("byt1", "Byt 1", "spol_a", **{CONF_SOURCE: "entity",
                                         CONF_SOURCE_ENTITY: "sensor.esp_voda",
                                         CONF_OFFSET_L: -55}),
    )
    entry = _entry(subs)
    await _setup(hass, entry)
    start = dt_util.utcnow()
    hass.states.async_set("sensor.esp_voda", "13.152", {"unit_of_measurement": "m³"})
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=20))
    hass.states.async_set("sensor.esp_voda", "13.300", {"unit_of_measurement": "m³"})
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=40))

    # Odečet společného z fotky 10 minut po startu: ESP v tu chvíli 13,152 m³.
    await _record(hass, _number(hass, entry, "spol_a"), 43611, dt_util.as_local(start + timedelta(minutes=10)))
    state = _reading(hass, entry, "byt1")
    assert float(state.state) == pytest.approx(13097)


def _press(hass, entry, key):
    return hass.services.async_call(
        "button", "press", {"entity_id": _entity(hass, entry, "button", key, "commit_reading")},
        blocking=True,
    )


async def test_button_writes_the_entered_value_with_the_entered_date_and_time_and_clears_them(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    when = _local(11, 17, 51)
    number = _number(hass, entry, "spol_a")
    day = _entity(hass, entry, "date", "spol_a", "reading_date")
    clock = _entity(hass, entry, "time", "spol_a", "reading_clock")
    await hass.services.async_call("number", "set_value", {"entity_id": number, "value": 41681}, blocking=True)
    await _set_date(hass, entry, "spol_a", when.date())
    await _set_clock(hass, entry, "spol_a", when.time())
    await hass.async_block_till_done()
    assert float(hass.states.get(number).state) == 41681
    assert hass.states.get(day).state == when.date().isoformat()
    assert hass.states.get(clock).state == "17:51:00"
    assert _reading(hass, entry, "spol_a").state == "unknown"      # zatím nic zapsáno

    await _press(hass, entry, "spol_a")
    await hass.async_block_till_done()
    assert float(_reading(hass, entry, "spol_a").state) == 41681
    assert dt_util.parse_datetime(_reading_time(hass, entry, "spol_a").state) == when
    for entity_id in (number, day, clock):
        assert hass.states.get(entity_id).state == "unknown"      # další odečet je "teď"

    await _enter(hass, entry, "spol_a", 45205)
    assert float(_reading(hass, entry, "spol_a").state) == 45205
    assert dt_util.parse_datetime(_reading_time(hass, entry, "spol_a").state) > dt_util.now() - timedelta(minutes=1)
    assert _reading(hass, entry, "spol_a").attributes["pocet_odectu"] == 2


async def test_time_without_date_means_today(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    earlier = (dt_util.now() - timedelta(hours=1)).replace(second=0, microsecond=0)
    if earlier.date() != dt_util.now().date():
        return                                                  # těsně po půlnoci nejde ověřit
    await hass.services.async_call(
        "number", "set_value", {"entity_id": _number(hass, entry, "spol_a"), "value": 100}, blocking=True
    )
    await _set_clock(hass, entry, "spol_a", earlier.time())
    await _press(hass, entry, "spol_a")
    await hass.async_block_till_done()
    assert dt_util.parse_datetime(_reading_time(hass, entry, "spol_a").state) == earlier


async def test_button_refuses_missing_value_or_date_without_time(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    with pytest.raises(ServiceValidationError):
        await _press(hass, entry, "spol_a")
    await hass.services.async_call(
        "number", "set_value", {"entity_id": _number(hass, entry, "spol_a"), "value": 100}, blocking=True
    )
    await _set_date(hass, entry, "spol_a", _local(3, 0).date())
    with pytest.raises(ServiceValidationError):
        await _press(hass, entry, "spol_a")
    assert _reading(hass, entry, "spol_a").state == "unknown"


async def test_entered_fields_expire_after_a_quarter_hour(hass: HomeAssistant, freezer):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    await _set_clock(hass, entry, "spol_a", _local(0, 0).time())
    await hass.services.async_call(
        "number", "set_value", {"entity_id": _number(hass, entry, "spol_a"), "value": 41681}, blocking=True
    )
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(_entity(hass, entry, "time", "spol_a", "reading_clock")).state == "unknown"
    assert hass.states.get(_number(hass, entry, "spol_a")).state == "unknown"


async def test_reading_date_in_the_future_is_refused(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    with pytest.raises(ServiceValidationError):
        await _set_date(hass, entry, "spol_a", dt_util.now().date() + timedelta(days=1))


async def test_first_reading_with_time_can_be_entered_when_adding_a_meter(hass: HomeAssistant):
    entry = _entry()
    await _setup(hass, entry)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_SUBMETER), context={"source": "user"}
    )
    when = _local(11, 17, 51)
    # Čas bez stavu nejde, čas v budoucnosti také ne.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Společný A", CONF_PARENT: MAIN_METER, CONF_SOURCE: "manual",
         "initial_date": when.date().isoformat(), "initial_time": "17:51:00"},
    )
    assert result["errors"] == {"initial_value": "value_required"}
    # Datum bez času nejde.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Společný A", CONF_PARENT: MAIN_METER, CONF_SOURCE: "manual",
         "initial_value": 41681, "initial_date": when.date().isoformat()},
    )
    assert result["errors"] == {"initial_time": "time_required"}
    tomorrow = (dt_util.now() + timedelta(days=1)).date().isoformat()
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Společný A", CONF_PARENT: MAIN_METER, CONF_SOURCE: "manual",
         "initial_value": 41681, "initial_date": tomorrow, "initial_time": "00:00:00"},
    )
    assert result["errors"] == {"initial_time": "time_in_future"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Společný A", CONF_PARENT: MAIN_METER, CONF_SOURCE: "manual",
         "serial": " 12345678 ",
         "initial_value": 41681, "initial_date": when.date().isoformat(),
         "initial_time": "17:51:00"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)

    sid = next(iter(entry.subentries))
    number = _number(hass, entry, sid)
    state = _reading(hass, entry, sid)
    assert float(state.state) == pytest.approx(41681)
    assert dt_util.parse_datetime(state.attributes["cas_odectu"]) == when
    assert dt_util.parse_datetime(_reading_time(hass, entry, sid).state) == when
    device = dr.async_get(hass).async_get(er.async_get(hass).async_get(number).device_id)
    assert device.serial_number == "12345678"
    assert device.model == "Podružný vodoměr · S/N 12345678"

    # Po smazání odečtu a restartu se první odečet znovu nezapíše.
    await hass.services.async_call(DOMAIN, "delete_reading", {"entity_id": number}, blocking=True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _reading(hass, entry, sid).state == "unknown"


# ---------------------------------------------------------------------------
# Graf: statistika stavu podle času odečtů
# ---------------------------------------------------------------------------


def test_reading_statistics_are_hourly_steps_by_reading_time():
    from custom_components.vhs_benesov.balance import Reading
    from custom_components.vhs_benesov.sensor import reading_statistics

    t0 = datetime(2026, 11, 25, 16, 51, tzinfo=dt_util.UTC)
    readings = [
        Reading(t0, 41.681),
        Reading(t0 + timedelta(hours=2, minutes=30), 41.700),
        Reading(t0 + timedelta(hours=3), 0.010),              # výměna vodoměru
    ]
    rows = reading_statistics(readings, t0 + timedelta(hours=4, minutes=9))
    assert [r["start"].hour for r in rows] == [16, 17, 18, 19, 20]
    assert [r["state"] for r in rows] == [41681, 41681, 41681, 10, 10]
    # V 19:21 +19 l, v 19:51 výměna: nový stav se počítá od nuly.
    assert [r["sum"] for r in rows] == [0, 0, 0, 29, 29]


async def test_backdated_readings_appear_in_long_term_statistics(hass: HomeAssistant):
    from homeassistant.components.recorder.statistics import statistics_during_period

    entry = _entry(HOUSE)
    await _setup(hass, entry)
    number = _number(hass, entry, "byt1")
    await _record(hass, number, 41681, _local(3, 17, 51))
    await _record(hass, number, 43611, _local(1, 12, 25))
    await async_wait_recording_done(hass)

    entity_id = _entity(hass, entry, "sensor", "byt1", "reading")
    stats = await hass.async_add_executor_job(
        statistics_during_period, hass, _local(4, 0), None, {entity_id}, "hour", None, {"state"}
    )
    by_hour = {
        dt_util.as_local(dt_util.utc_from_timestamp(row["start"])): row["state"] for row in stats[entity_id]
    }
    assert by_hour[_local(3, 17)] == 41681
    assert by_hour[_local(1, 11)] == 41681
    assert by_hour[_local(1, 12)] == 43611
    assert _local(3, 16) not in by_hour                 # před prvním odečtem nic


def test_small_drop_is_a_misread_not_a_meter_replacement():
    from custom_components.vhs_benesov.balance import Reading
    from custom_components.vhs_benesov.sensor import reading_statistics

    t0 = datetime(2026, 12, 2, 10, 0, tzinfo=dt_util.UTC)
    readings = [
        Reading(t0, 4473.454),
        Reading(t0 + timedelta(hours=1), 4473.400),           # o 54 l méně: špatně přečteno
        Reading(t0 + timedelta(hours=2), 4473.925),
    ]
    rows = reading_statistics(readings, t0 + timedelta(hours=3))
    assert [r["sum"] for r in rows] == [0, 0, 525]           # žádný skok o 3 miliony litrů


async def test_delete_without_a_reading_at_that_time_reports_it(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    number = _number(hass, entry, "byt4")
    await _record(hass, number, 4473925, _local(1, 16, 58))
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "delete_reading", {"entity_id": number, "time": _local(1, 16, 0)}, blocking=True
        )
    assert _reading(hass, entry, "byt4").attributes["pocet_odectu"] == 1


async def test_meter_replacement_minutes_apart_keeps_both_readings(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    number = _number(hass, entry, "byt2")
    await _record(hass, number, 89100, _local(1, 15, 40))    # starý vodoměr, konečný stav
    await _record(hass, number, 57, _local(1, 15, 45))       # nový vodoměr
    state = _reading(hass, entry, "byt2")
    assert state.attributes["pocet_odectu"] == 2
    assert float(state.state) == pytest.approx(57)


async def test_deleting_a_reading_removes_the_entity_reading_added_with_it(hass: HomeAssistant):
    subs = (
        _sub("spol_a", "Společný A"),
        _sub("byt1", "Byt 1", "spol_a", **{CONF_SOURCE: "entity",
                                         CONF_SOURCE_ENTITY: "sensor.esp_voda",
                                         CONF_OFFSET_L: 0}),
        _sub("byt2", "Byt 2", "spol_a"),
    )
    entry = _entry(subs)
    await _setup(hass, entry)
    hass.states.async_set("sensor.esp_voda", "20434", {"unit_of_measurement": "L"})
    await _enter(hass, entry, "byt2", 745)
    assert _reading(hass, entry, "byt1").attributes["pocet_odectu"] == 1

    await hass.services.async_call(
        DOMAIN, "delete_reading", {"entity_id": _number(hass, entry, "byt2")}, blocking=True
    )
    await hass.async_block_till_done()
    assert _reading(hass, entry, "byt1").state == "unknown"


async def test_statistics_are_not_rewritten_after_a_restart(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    await _record(hass, _number(hass, entry, "byt1"), 41681, _local(3, 17, 51))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await hass.config_entries.async_unload(entry.entry_id)
    with patch("custom_components.vhs_benesov.sensor.async_import_statistics") as imported:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not imported.called
        await _record(hass, _number(hass, entry, "byt1"), 43611, _local(1, 12, 25))
        rows = imported.call_args.args[2]
        # Jen od hodiny nového odečtu, starší hodiny se nemění.
        assert rows[0]["start"] == dt_util.as_utc(_local(1, 12))


# ---------------------------------------------------------------------------
# Odečty v m³ (nastavení Jednotka odečtů) a kontrola chybějící čárky
# ---------------------------------------------------------------------------


async def test_readings_in_cubic_metres_like_the_dial(hass: HomeAssistant):
    entry = _entry(HOUSE, reading_units="m3")
    await _setup(hass, entry)
    number = _number(hass, entry, "byt4")
    assert hass.states.get(number).attributes["unit_of_measurement"] == "m³"
    assert hass.states.get(number).attributes["step"] == 0.001

    await _enter(hass, entry, "byt4", 4473.925)
    state = _reading(hass, entry, "byt4")
    assert state.attributes["unit_of_measurement"] == "m³"     # zobrazení, nativně litry
    assert float(state.state) == pytest.approx(4473.925)
    # Akce record_reading zůstává v litrech.
    await _record(hass, _number(hass, entry, "byt3"), 2116345, _local(1, 16, 58))
    assert float(_reading(hass, entry, "byt3").state) == pytest.approx(2116.345)


async def test_switching_reading_units_converts_existing_sensors(hass: HomeAssistant):
    entry = _entry(HOUSE)
    await _setup(hass, entry)
    await _record(hass, _number(hass, entry, "byt4"), 4473925, _local(1, 16, 58))
    assert _reading(hass, entry, "byt4").attributes["unit_of_measurement"] == "L"

    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"compare_months": "3", "units": "l", CONF_MAIN_SOURCE: "portal", "reading_units": "m3"},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    state = _reading(hass, entry, "byt4")
    assert state.attributes["unit_of_measurement"] == "m³"
    assert float(state.state) == pytest.approx(4473.925)
    assert hass.states.get(_number(hass, entry, "byt4")).attributes["unit_of_measurement"] == "m³"


async def test_missing_decimal_comma_is_refused(hass: HomeAssistant):
    entry = _entry(HOUSE, reading_units="m3")
    await _setup(hass, entry)
    await _enter(hass, entry, "byt4", 4473.454, _local(4, 22, 42))
    with pytest.raises(ServiceValidationError):
        await _enter(hass, entry, "byt4", 4473925)              # čárka zapomenutá
    assert _reading(hass, entry, "byt4").attributes["pocet_odectu"] == 1
    # Výměna vodoměru (velký pokles) projde.
    await _enter(hass, entry, "byt4", 0.057)
    assert _reading(hass, entry, "byt4").attributes["pocet_odectu"] == 2


async def test_parent_reading_in_the_last_round_has_its_own_sensor(hass: HomeAssistant):
    entry = _entry(HOUSE, reading_units="m3")
    await _setup(hass, entry)
    for minutes, values in ((0, (44090, 20379, 57)), (1, (45205, 20816, 745))):
        when = _local(4 - 3 * minutes, 12, 25)
        for key, value in zip(("spol_a", "byt1", "byt2"), values):
            await _record(hass, _number(hass, entry, key), value, when)
    round_reading = hass.states.get(_entity(hass, entry, "sensor", "spol_a", "round_reading"))
    assert round_reading.attributes["unit_of_measurement"] == "m³"
    assert float(round_reading.state) == pytest.approx(45.205)
    assert "rozsah_l" not in round_reading.attributes


# ---------------------------------------------------------------------------
# Fakturační období
# ---------------------------------------------------------------------------


def _billing(hass, entry, key, suffix="billing_usage"):
    return hass.states.get(_entity(hass, entry, "sensor", key, suffix))


async def test_billing_period_usage_loss_and_price(hass: HomeAssistant):
    start = dt_util.now().date() - timedelta(days=4)
    entry = _entry(
        HOUSE[:3], units="l", billing_start=start.isoformat(), billing_months=12, price=100.0,
    )
    await _setup(hass, entry)
    # Portál: od půlnoci před pěti dny do dnešní půlnoci 10 l za hodinu.
    await _write_portal(hass, _local(5, 0), 24 * 5, 950.0, 0.010)
    # Kola dva dny před začátkem období a dva dny po něm (začátek je na 3/8 mezi nimi).
    for days, values in ((6, (30000, 10000, 100)), (2, (30960, 10480, 340))):
        for key, value in zip(("spol_a", "byt1", "byt2"), values):
            await _record(hass, _number(hass, entry, key), value, _local(days, 12))

    spol_a = _billing(hass, entry, "spol_a")
    assert int(spol_a.state) == 600                    # 30 960 − 30 360 na začátku
    assert spol_a.attributes["presny_zacatek"] is True
    assert spol_a.attributes["cena_kc"] == 60
    assert spol_a.attributes["cena"] == "60\u00a0Kč"
    assert spol_a.attributes["obdobi_od"] == f"{start.day}. {start.month}. {start.year}"
    assert spol_a.attributes["state_class"] == "total"
    assert spol_a.attributes["last_reset"].startswith(start.isoformat())
    assert int(_billing(hass, entry, "byt1").state) == 300
    assert int(_billing(hass, entry, "byt2").state) == 150

    loss = _billing(hass, entry, "spol_a", "billing_loss")
    assert int(loss.state) == 150                      # 600 − 300 − 150
    assert loss.attributes["cena_kc"] == 15

    # Hlavní vodoměr z portálu: 4 dny po 240 l a 240 l od celého m³ (950) do začátku
    # období (fakturuje se v celých m³).
    main = _billing(hass, entry, MAIN_METER)
    assert int(main.state) == 1200
    assert main.attributes["pred_zacatkem_l"] == 240
    assert main.attributes["presny_zacatek"] is True
    assert main.attributes["odhad_l"] > 1200
    # Nerozúčtováno: hlavní 120 Kč minus byty (koncové vodoměry) 30 + 15 Kč.
    assert main.attributes["nerozuctovano_l"] == 750
    assert main.attributes["nerozuctovano_kc"] == 75
    assert main.attributes["nerozuctovano"] == "75\u00a0Kč"
    assert "nerozuctovano_kc" not in spol_a.attributes
    # Ztráta se počítá k času posledního kola podružných (před dvěma dny ve 12:00), ne
    # k poslednímu stavu portálu: hlavní 60 h po 10 l = 600 l, podružné 600 l.
    # Voda od celého m³ do začátku období do ztráty nepatří, je jen v atributu.
    main_loss = _billing(hass, entry, MAIN_METER, "billing_loss")
    assert int(main_loss.state) == 0
    assert main_loss.attributes["hlavni_l"] == 600
    assert main_loss.attributes["podruzne_l"] == 600
    assert main_loss.attributes["posunuty_zacatek_l"] == 240
    when = _local(2, 12)
    assert main_loss.attributes["cas_porovnani"] == f"{when.day}. {when.month}. 12:00"
    assert main_loss.attributes["interpolovano"] is True

    # Ruční odečet hlavního novější než portál: počítá se do něj (950,24 na začátku).
    await _record(hass, _number(hass, entry, MAIN_METER), 951500, dt_util.now() - timedelta(minutes=1))
    assert int(_billing(hass, entry, MAIN_METER).state) == 1500
    # Podružné k tomu času odečet nemají: ztráta zůstává k poslednímu společnému kolu.
    assert int(_billing(hass, entry, MAIN_METER, "billing_loss").state) == 0


async def test_main_for_calculations_only_from_manual_readings_and_the_load_button(hass: HomeAssistant):
    start = dt_util.now().date() - timedelta(days=4)
    entry = _entry(
        HOUSE[:3], units="l", main_source="manual",
        billing_start=start.isoformat(), billing_months=12,
    )
    await _setup(hass, entry)
    # Portál: 10 l za hodinu, na začátku období 950,24 m³.
    await _write_portal(hass, _local(5, 0), 24 * 5, 950.0, 0.010)
    for days, values in ((6, (30000, 10000, 100)), (2, (30960, 10480, 340))):
        for key, value in zip(("spol_a", "byt1", "byt2"), values):
            await _record(hass, _number(hass, entry, key), value, _local(days, 12))
    main_number = _number(hass, entry, MAIN_METER)

    # Data z portálu se do spotřeby za období sama nedostanou.
    assert _billing(hass, entry, MAIN_METER).state == "unknown"
    # Ztráta k času kola podružných, hlavní odhadem z portálu: 600 − 600.
    loss = _billing(hass, entry, MAIN_METER, "billing_loss")
    assert int(loss.state) == 0
    assert loss.attributes["interpolovano"] is True

    # Ruční odečet hlavního v tom kole: přesný stav, spotřeba od celého m³ jako na faktuře.
    await _record(hass, main_number, 950900, _local(2, 12, 5))
    assert int(_billing(hass, entry, MAIN_METER).state) == 900          # 950,9 − 950
    loss = _billing(hass, entry, MAIN_METER, "billing_loss")
    assert int(loss.state) == 60                                       # 660 − 600
    assert loss.attributes["interpolovano"] is False
    assert loss.attributes["procent"] == pytest.approx(9.1)
    assert loss.attributes["procent_text"] == "9,1 %"
    assert loss.attributes["od_text"] == ""            # porovnává se od začátku období
    assert loss.attributes["posunuty_zacatek_l"] == 240

    # Portál má novější stav: jen se ukáže, že jsou nová data k nahrání.
    coordinator = entry.runtime_data
    seen = (dt_util.now() - timedelta(hours=1)).replace(second=0, microsecond=0, tzinfo=None)
    coordinator.data.reading_m3, coordinator.data.last_reading = 951.2, seen
    await coordinator.submeters.async_recompute()
    state = _reading(hass, entry, MAIN_METER)
    assert state.attributes["nova_data_z_portalu"] is True
    assert state.attributes["zdroj_text"] == "ruční odečet"
    when = _local(2, 12, 5)
    assert state.attributes["popis"] == f"ruční odečet {when.day}. {when.month}. 12:05"
    button = er.async_get(hass).async_get_entity_id(
        "button", DOMAIN, f"{entry.entry_id}_adopt_portal"
    )
    assert hass.states.get(button).attributes["popis"] == "nová data k nahrání"
    assert hass.states.get(button).attributes["icon"] == "mdi:download-circle"
    assert int(_billing(hass, entry, MAIN_METER).state) == 900

    # Tlačítko Nahrát data z portálu: stav z portálu je nový bod pro výpočty.
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    await hass.async_block_till_done()
    assert int(_billing(hass, entry, MAIN_METER).state) == 1200         # 951,2 − 950
    state = _reading(hass, entry, MAIN_METER)
    assert state.attributes["zdroj_text"].startswith("z portálu, nahráno ")
    assert state.attributes["nova_data_z_portalu"] is False
    assert state.attributes["popis"].startswith("z portálu ")
    assert hass.states.get(button).attributes["popis"] == ""
    # Podružné k času portálu odečet nemají: ztráta se nemění.
    assert int(_billing(hass, entry, MAIN_METER, "billing_loss").state) == 60

    # Novější ruční odečet má přednost a převzetí staršího stavu z portálu odmítne.
    await _record(hass, main_number, 951300, dt_util.now() - timedelta(minutes=1))
    assert int(_billing(hass, entry, MAIN_METER).state) == 1300
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)

    # Restart: odečty i převzatý stav z portálu zůstanou.
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    stored = await storage.Store(hass, 1, f"{DOMAIN}.readings.{entry.entry_id}").async_load()
    sources = [item["s"] for item in stored["readings"][MAIN_METER]]
    assert sources == ["api", "portal", "api"]
    assert "a" in stored["readings"][MAIN_METER][1]
    assert int(_billing(hass, entry, MAIN_METER).state) == 1300


def test_end_meters_are_listed_only_where_shared_meters_sit_between():
    from custom_components.vhs_benesov.submeters import leaves_of

    groups = {MAIN_METER: ["spol_a", "spol_b", "zahrada"], "spol_a": ["byt1", "byt2"],
              "spol_b": ["byt3"]}
    assert leaves_of(groups) == {MAIN_METER: ["byt1", "byt2", "byt3", "zahrada"]}


async def test_main_is_compared_with_the_sum_of_flats(hass: HomeAssistant):
    entry = _entry(HOUSE, **{CONF_MAIN_SOURCE: "manual"})
    await _setup(hass, entry)
    keys = (MAIN_METER, "spol_a", "byt1", "byt2", "spol_b", "byt3", "byt4")
    rounds = (
        (3, (950000, 30000, 10000, 100, 18000, 1000, 2000)),
        (1, (951000, 30500, 10260, 330, 18400, 1150, 2300)),
    )
    for days, values in rounds:
        for key, value in zip(keys, values):
            await _record(hass, _number(hass, entry, key), value, _local(days, 12))
    registry = er.async_get(hass)
    leaves = hass.states.get(registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{MAIN_METER}_loss_leaves"))
    # Hlavní 1000 l, byty 260 + 230 + 150 + 300 = 940 l; společné 500 + 400 = 900 l.
    assert int(leaves.state) == 60
    assert leaves.attributes["podruzne_l"] == 940
    assert leaves.attributes["podruzne"] == ["Byt 1", "Byt 2", "Byt 3", "Byt 4"]
    assert int(_loss(hass, entry, MAIN_METER).state) == 100
    # Jen hlavní má senzor proti bytům; společné vodoměry mají byty přímo pod sebou.
    assert registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_spol_a_loss_leaves") is None


async def test_flats_without_a_start_reading_are_filled_from_their_shared_meter(hass: HomeAssistant):
    start = dt_util.now().date() - timedelta(days=6)
    entry = _entry(HOUSE, main_source="manual", billing_start=start.isoformat(), billing_months=12)
    await _setup(hass, entry)
    keys = (MAIN_METER, "spol_a", "byt1", "byt2", "spol_b", "byt3", "byt4")
    rounds = (
        # Před začátkem období: byt 2 má starý vodoměr bez stavu, byty 3 a 4 odečet nemají.
        (7, (950000, 30000, 10000, None, 18000, None, None)),
        # Nový vodoměr v bytě 2, první odečty bytů 3 a 4.
        (3, (951000, 30500, 10200, 50, 18400, 1150, 2300)),
        (1, (951500, 30800, 10350, 190, 18600, 1250, 2400)),
    )
    for days, values in rounds:
        for key, value in zip(keys, values):
            if value is not None:
                await _record(hass, _number(hass, entry, key), value, _local(days, 12))
    leaves = hass.states.get(er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{MAIN_METER}_billing_loss_leaves"))
    # Začátek období půl dne po prvním kole: hlavní 950 125 → 1 375 l.
    # Byt 1: 325 l; byt 2: (437,5 − 175) + 140 = 402,5 l (doplněk ve společném A);
    # byty 3 + 4 dohromady: 350 ze společného B do prvního odečtu + 100 + 100 = 550 l.
    assert leaves.attributes["hlavni_l"] == 1375
    assert leaves.attributes["podruzne_l"] == pytest.approx(1277.5, abs=1)
    assert float(leaves.state) == pytest.approx(97.5, abs=1)
    assert leaves.attributes["od_text"] == ""          # od začátku období, ne od prvního kola


async def test_load_button_offers_only_what_it_would_load(hass: HomeAssistant):
    entry = _entry(HOUSE[:3], main_source="manual")
    await _setup(hass, entry)
    manager = entry.runtime_data.submeters
    data = entry.runtime_data.data
    portal_at = _local(1, 12)
    data.reading_m3 = 951.2
    data.last_reading = portal_at.replace(tzinfo=None)
    # Ruční odečet 20 minut před daty z portálu: převzetí by tlačítko odmítlo, nic se nenabízí.
    await _record(hass, _number(hass, entry, MAIN_METER), 951100, _local(1, 11, 40))
    assert manager.portal_is_newer is False
    with pytest.raises(ServiceValidationError):
        await manager.async_adopt_portal()
    # Starší ruční odečet: nabízí se, po převzetí už ne.
    await hass.services.async_call(
        DOMAIN, "delete_reading", {"entity_id": _number(hass, entry, MAIN_METER),
                                   "time": _local(1, 11, 40)}, blocking=True)
    await _record(hass, _number(hass, entry, MAIN_METER), 951000, _local(2, 12))
    assert manager.portal_is_newer is True
    await manager.async_adopt_portal()
    assert manager.portal_is_newer is False


async def test_load_button_offers_nothing_when_the_portal_is_used_automatically(hass: HomeAssistant):
    entry = _entry(HOUSE[:3])
    await _setup(hass, entry)
    data = entry.runtime_data.data
    data.reading_m3 = 951.2
    data.last_reading = _local(1, 12).replace(tzinfo=None)
    manager = entry.runtime_data.submeters
    assert manager.portal_is_newer is False
    # Tlačítko je vypnuté (na stránce zařízení se neukazuje) a nic nepřevezme.
    registry = er.async_get(hass)
    button = registry.async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_adopt_portal")
    assert registry.async_get(button).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(button) is None
    assert manager.readings.get(MAIN_METER, []) == []

    # Stav pro výpočty ukazuje data z portálu, ze kterých se počítá.
    await _record(hass, _number(hass, entry, MAIN_METER), 951000, _local(2, 12))
    state = _reading(hass, entry, MAIN_METER)
    assert float(state.state) == pytest.approx(951200)
    assert state.attributes["zdroj_text"] == "z portálu"
    when = _local(1, 12)
    assert state.attributes["popis"] == f"z portálu {when.day}. {when.month}. 12:00"
    # Novější ruční odečet má přednost.
    await _record(hass, _number(hass, entry, MAIN_METER), 951300, dt_util.now() - timedelta(minutes=1))
    state = _reading(hass, entry, MAIN_METER)
    assert float(state.state) == pytest.approx(951300)
    assert state.attributes["zdroj_text"] == "ruční odečet"


async def test_load_button_is_shown_again_in_manual_mode(hass: HomeAssistant):
    entry = _entry(HOUSE[:3])
    await _setup(hass, entry)
    registry = er.async_get(hass)
    button = registry.async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_adopt_portal")
    assert registry.async_get(button).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_MAIN_SOURCE: "manual"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert registry.async_get(button).disabled_by is None
    assert hass.states.get(button) is not None
    # Vypnutí uživatelem integrace nepřepíše.
    registry.async_update_entity(button, disabled_by=er.RegistryEntryDisabler.USER)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_MAIN_SOURCE: "portal"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_MAIN_SOURCE: "manual"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert registry.async_get(button).disabled_by is er.RegistryEntryDisabler.USER


async def test_flat_under_the_main_meter_is_filled_from_manual_main_readings(hass: HomeAssistant):
    start = dt_util.now().date() - timedelta(days=4)
    entry = _entry(
        (_sub("byt1", "Byt 1"), _sub("byt2", "Byt 2")),
        main_source="manual", billing_start=start.isoformat(), billing_months=12,
    )
    await _setup(hass, entry)
    for key, value in ((MAIN_METER, 950000), ("byt1", 10000)):
        await _record(hass, _number(hass, entry, key), value, _local(6, 12))
    for key, value in ((MAIN_METER, 950900), ("byt1", 10400), ("byt2", 50)):
        await _record(hass, _number(hass, entry, key), value, _local(2, 12))
    for key, value in ((MAIN_METER, 951100), ("byt1", 10500), ("byt2", 120)):
        await _record(hass, _number(hass, entry, key), value, _local(1, 12))
    usage = _billing(hass, entry, "byt2")
    # Začátek období 1,5 dne po prvním kole (ze 4 dnů): hlavní do výměny +562,5, byt 1 +250
    # → byt 2 dopočteno 312,5 l, dál 70 l.
    assert usage.attributes["dopocteno_l"] == 312
    assert float(usage.state) == pytest.approx(0.3825, abs=0.001)    # m³


async def test_comparison_with_flats_disappears_when_no_meter_sits_between(hass: HomeAssistant):
    entry = _entry(HOUSE[:3])
    await _setup(hass, entry)
    registry = er.async_get(hass)
    unique = f"{entry.entry_id}_{MAIN_METER}_loss_leaves"
    assert registry.async_get_entity_id("sensor", DOMAIN, unique) is not None
    # Bez bytů pod společným je společný sám koncový: srovnání by jen opakovalo ztrátu.
    for sid in ("byt1", "byt2"):
        assert hass.config_entries.async_remove_subentry(entry, sid)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert registry.async_get_entity_id("sensor", DOMAIN, unique) is None


async def test_billing_sensors_only_with_a_start_date(hass: HomeAssistant):
    entry = _entry(HOUSE[:3])
    await _setup(hass, entry)
    registry = er.async_get(hass)
    unique = f"{entry.entry_id}_spol_a_billing_usage"
    assert registry.async_get_entity_id("sensor", DOMAIN, unique) is None

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"compare_months": "3", "units": "m3", "billing_start": "2026-06-15",
         "billing_months": "6", "price": 120.5},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["billing_start"] == "2026-06-15"
    assert entry.options["billing_months"] == 6
    assert entry.options["price"] == 120.5
    assert registry.async_get_entity_id("sensor", DOMAIN, unique) is not None

    # Vymazané nepovinné pole volbu odstraní.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"compare_months": "3", "units": "m3", "billing_months": "6"},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "billing_start" not in entry.options and "price" not in entry.options
