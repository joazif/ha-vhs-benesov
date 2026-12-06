"""Config flow integrace VHS Benešov."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from homeassistant.helpers.selector import (
    DateSelector,
    TimeSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .api import InvalidAuth, VhsBenesovClient, VhsError
from .const import (
    BILLING_MONTHS_CHOICES,
    COMPARE_MONTHS_CHOICES,
    CONF_BILLING_MONTHS,
    CONF_BILLING_START,
    CONF_COMPARE_MONTHS,
    CONF_IMPORT_HISTORY,
    CONF_INITIAL_DATE,
    CONF_INITIAL_READING,
    CONF_INITIAL_TIME,
    CONF_INITIAL_VALUE,
    CONF_MAIN_SOURCE,
    CONF_OFFSET_L,
    CONF_READING_UNITS,
    CONF_PARENT,
    CONF_PRICE,
    CONF_SERIAL,
    CONF_SOURCE,
    CONF_SOURCE_ENTITY,
    CONF_UNITS,
    DEFAULT_BILLING_MONTHS,
    DEFAULT_COMPARE_MONTHS,
    DEFAULT_MAIN_SOURCE,
    DEFAULT_READING_UNITS,
    DEFAULT_UNITS,
    DOMAIN,
    MAIN_METER,
    MAIN_SOURCE_CHOICES,
    SOURCE_CHOICES,
    SOURCE_ENTITY,
    SOURCE_MANUAL,
    SUBENTRY_SUBMETER,
    UNITS_CHOICES,
)

_LOGGER = logging.getLogger(__name__)

def _selector(values: tuple, translation_key: str) -> SelectSelector:
    """Rozbalovací výběr; popisky jsou v překladech (sekce selector)."""
    return SelectSelector(
        SelectSelectorConfig(
            options=[str(v) for v in values],
            mode=SelectSelectorMode.DROPDOWN,
            translation_key=translation_key,
        )
    )


def _compare_selector() -> SelectSelector:
    """Výběr, za kolik měsíců se srovnává spotřeba s loňskem."""
    return _selector(COMPARE_MONTHS_CHOICES, "compare_months")


def _units_selector() -> SelectSelector:
    """Jednotky zobrazení: litry nebo m³."""
    return _selector(UNITS_CHOICES, "units")


async def _validate(login: str, password: str) -> tuple[str | None, str | None]:
    """Vrátí (číslo měřidla, chybový klíč); přesně jedno z nich je None."""
    client = VhsBenesovClient(login, password)
    try:
        return await client.async_validate(), None
    except InvalidAuth:
        _LOGGER.warning("Přihlášení účtu %s: portál odmítl jméno nebo heslo", login)
        return None, "invalid_auth"
    except VhsError as err:
        _LOGGER.warning("Přihlášení účtu %s selhalo: %s", login, err)
        return None, "cannot_connect"
    finally:
        await client.async_close()


class VhsBenesovConfigFlow(ConfigFlow, domain=DOMAIN):
    """Přihlášení k portálu."""

    VERSION = 1
    # 1.2: z voleb zmizel interval stahování (viz async_migrate_entry).
    MINOR_VERSION = 2

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            meter, error = await _validate(
                user_input[CONF_USERNAME].strip(), user_input[CONF_PASSWORD]
            )
            if error:
                errors["base"] = error
            else:
                # Identifikátor je číslo měřidla: stejné měřidlo nejde přidat
                # dvakrát ani pod dvěma přihlášeními. Bez čísla (portál ho
                # neukázal) se použije login.
                await self.async_set_unique_id(meter or user_input[CONF_USERNAME].strip())
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=meter or f"Vodoměr {user_input[CONF_USERNAME].strip()}",
                    data={
                        CONF_USERNAME: user_input[CONF_USERNAME].strip(),
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                    options={
                        CONF_IMPORT_HISTORY: bool(user_input[CONF_IMPORT_HISTORY]),
                        CONF_UNITS: user_input[CONF_UNITS],
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): str,
                vol.Required(CONF_UNITS, default=DEFAULT_UNITS): _units_selector(),
                vol.Required(CONF_IMPORT_HISTORY, default=True): bool,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Nové heslo, když to původní přestalo platit."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            meter, error = await _validate(
                entry.data[CONF_USERNAME], user_input[CONF_PASSWORD]
            )
            if error:
                errors["base"] = error
            elif meter and entry.unique_id and meter != entry.unique_id:
                # Přihlášení jiného odběrného místa by tiše zaměnilo vodoměr.
                return self.async_abort(reason="wrong_account")
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"login": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> VhsBenesovOptionsFlow:
        return VhsBenesovOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_SUBMETER: SubmeterFlow}


class VhsBenesovOptionsFlow(OptionsFlow):
    """Počet měsíců pro srovnání s loňskem a jednotky objemu."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            # Ostatní volby (např. import historie) zůstanou zachované; vymazané
            # nepovinné pole (začátek fakturace, cena) volbu odstraní.
            kept = {
                k: v for k, v in self.config_entry.options.items()
                if k not in (CONF_BILLING_START, CONF_PRICE)
            }
            billing: dict[str, Any] = {
                CONF_BILLING_MONTHS: int(
                    user_input.get(CONF_BILLING_MONTHS, DEFAULT_BILLING_MONTHS)
                ),
            }
            if user_input.get(CONF_BILLING_START):
                billing[CONF_BILLING_START] = str(user_input[CONF_BILLING_START])
            if user_input.get(CONF_PRICE) is not None:
                billing[CONF_PRICE] = float(user_input[CONF_PRICE])
            return self.async_create_entry(
                data={
                    **kept,
                    **billing,
                    CONF_COMPARE_MONTHS: int(user_input[CONF_COMPARE_MONTHS]),
                    CONF_UNITS: user_input[CONF_UNITS],
                    CONF_MAIN_SOURCE: user_input.get(CONF_MAIN_SOURCE, DEFAULT_MAIN_SOURCE),
                    CONF_READING_UNITS: user_input.get(
                        CONF_READING_UNITS, DEFAULT_READING_UNITS
                    ),
                }
            )

        options = self.config_entry.options
        compare = options.get(CONF_COMPARE_MONTHS, DEFAULT_COMPARE_MONTHS)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_COMPARE_MONTHS, default=str(compare)
                    ): _compare_selector(),
                    vol.Required(
                        CONF_UNITS,
                        default=self.config_entry.options.get(CONF_UNITS, DEFAULT_UNITS),
                    ): _units_selector(),
                    vol.Required(
                        CONF_MAIN_SOURCE,
                        default=self.config_entry.options.get(
                            CONF_MAIN_SOURCE, DEFAULT_MAIN_SOURCE
                        ),
                    ): _selector(MAIN_SOURCE_CHOICES, "main_source"),
                    vol.Required(
                        CONF_READING_UNITS,
                        default=self.config_entry.options.get(
                            CONF_READING_UNITS, DEFAULT_READING_UNITS
                        ),
                    ): _units_selector(),
                    vol.Optional(
                        CONF_BILLING_START,
                        description={"suggested_value": options.get(CONF_BILLING_START)},
                    ): DateSelector(),
                    vol.Required(
                        CONF_BILLING_MONTHS,
                        default=str(options.get(CONF_BILLING_MONTHS, DEFAULT_BILLING_MONTHS)),
                    ): _selector(BILLING_MONTHS_CHOICES, "billing_months"),
                    vol.Optional(
                        CONF_PRICE,
                        description={"suggested_value": options.get(CONF_PRICE)},
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0, max=1000, step=0.01, mode=NumberSelectorMode.BOX,
                            unit_of_measurement="Kč/m³",
                        )
                    ),
                }
            ),
        )


def _descendants(entry: ConfigEntry, subentry_id: str) -> set[str]:
    """Podružné vodoměry pod daným (i nepřímo); nesmí se stát jeho nadřazeným."""
    found: set[str] = set()
    frontier = {subentry_id}
    while frontier:
        children = {
            sid
            for sid, sub in entry.subentries.items()
            if sub.data.get(CONF_PARENT) in frontier and sid not in found
        }
        found |= children
        frontier = children
    return found


class SubmeterFlow(ConfigSubentryFlow):
    """Podružný vodoměr ve dvou krocích.

    1. jméno, pod kterým vodoměrem je, odkud bere stav a volitelně první odečet s časem,
    2. jen u zdroje z jiné entity: entita a posun proti číselníku.
    """

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}

    def _parents(self, own_id: str | None) -> list[SelectOptionDict]:
        entry = self._get_entry()
        excluded = {own_id, *_descendants(entry, own_id)} if own_id else set()
        parents = [SelectOptionDict(value=MAIN_METER, label=f"Hlavní vodoměr ({entry.title})")]
        parents += [
            SelectOptionDict(value=sid, label=sub.title)
            for sid, sub in entry.subentries.items()
            if sub.subentry_type == SUBENTRY_SUBMETER and sid not in excluded
        ]
        return parents

    @property
    def _in_m3(self) -> bool:
        """Zadávají se odečty v m³ (nastavení integrace Jednotka odečtů)?"""
        return self._get_entry().options.get(CONF_READING_UNITS, DEFAULT_READING_UNITS) == "m3"

    def _basic_schema(
        self, current: dict[str, Any], own_id: str | None, with_reading: bool
    ) -> vol.Schema:
        fields: dict[Any, Any] = {
            vol.Required(CONF_NAME, default=current.get(CONF_NAME, "")): TextSelector(),
            vol.Required(
                CONF_PARENT, default=current.get(CONF_PARENT, MAIN_METER)
            ): SelectSelector(
                SelectSelectorConfig(
                    options=self._parents(own_id), mode=SelectSelectorMode.DROPDOWN
                )
            ),
            vol.Required(
                CONF_SOURCE, default=current.get(CONF_SOURCE, SOURCE_MANUAL)
            ): _selector(SOURCE_CHOICES, "source"),
            vol.Optional(
                CONF_SERIAL, description={"suggested_value": current.get(CONF_SERIAL)}
            ): TextSelector(),
        }
        if with_reading:
            fields[
                vol.Optional(
                    CONF_INITIAL_VALUE,
                    description={"suggested_value": current.get(CONF_INITIAL_VALUE)},
                )
            ] = (
                NumberSelector(
                    NumberSelectorConfig(
                        min=0, max=9_999_999.999, step=0.001,
                        mode=NumberSelectorMode.BOX, unit_of_measurement="m³",
                    )
                )
                if self._in_m3
                else NumberSelector(
                    NumberSelectorConfig(
                        min=0, max=9_999_999_999, step=1,
                        mode=NumberSelectorMode.BOX, unit_of_measurement="l",
                    )
                )
            )
            fields[
                vol.Optional(
                    CONF_INITIAL_DATE,
                    description={"suggested_value": current.get(CONF_INITIAL_DATE)},
                )
            ] = DateSelector()
            fields[
                vol.Optional(
                    CONF_INITIAL_TIME,
                    description={"suggested_value": current.get(CONF_INITIAL_TIME)},
                )
            ] = _MinutesTimeSelector()
        return vol.Schema(fields)

    @staticmethod
    def _entity_schema(current: dict[str, Any]) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(
                    CONF_SOURCE_ENTITY,
                    description={"suggested_value": current.get(CONF_SOURCE_ENTITY)},
                ): EntitySelector(EntitySelectorConfig(domain="sensor")),
                vol.Required(
                    CONF_OFFSET_L, default=current.get(CONF_OFFSET_L, 0)
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=-1_000_000, max=1_000_000, step=1,
                        mode=NumberSelectorMode.BOX, unit_of_measurement="l",
                    )
                ),
            }
        )

    @staticmethod
    def _basic_errors(user_input: dict[str, Any]) -> dict[str, str]:
        if not user_input[CONF_NAME].strip():
            return {CONF_NAME: "name_required"}
        day, clock = user_input.get(CONF_INITIAL_DATE), user_input.get(CONF_INITIAL_TIME)
        if day and not clock:
            return {CONF_INITIAL_TIME: "time_required"}
        if clock:
            at = _initial_at(day, clock)
            if at is None:
                return {CONF_INITIAL_TIME: "invalid_time"}
            if at > dt_util.now():
                return {CONF_INITIAL_TIME: "time_in_future"}
            if user_input.get(CONF_INITIAL_VALUE) is None:
                return {CONF_INITIAL_VALUE: "value_required"}
        return {}

    def _finish(self, entity_input: dict[str, Any] | None) -> SubentryFlowResult:
        basic = self._pending
        data: dict[str, Any] = {
            CONF_PARENT: basic[CONF_PARENT],
            CONF_SOURCE: basic[CONF_SOURCE],
            CONF_SOURCE_ENTITY: (entity_input or {}).get(CONF_SOURCE_ENTITY),
            CONF_OFFSET_L: float((entity_input or {}).get(CONF_OFFSET_L) or 0),
            CONF_SERIAL: (basic.get(CONF_SERIAL) or "").strip() or None,
        }
        title = basic[CONF_NAME].strip()
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_and_abort(
                self._get_entry(), self._get_reconfigure_subentry(), title=title, data=data
            )
        if basic.get(CONF_INITIAL_VALUE) is not None:
            # První odečet zapíše integrace po znovunačtení (viz SubmeterManager.async_load).
            at = (
                _initial_at(basic.get(CONF_INITIAL_DATE), basic.get(CONF_INITIAL_TIME))
                or dt_util.now()
            )
            data[CONF_INITIAL_READING] = {
                "value_l": float(basic[CONF_INITIAL_VALUE]) * (1000 if self._in_m3 else 1),
                "time": at.isoformat(),
            }
        return self.async_create_entry(title=title, data=data)

    async def _basic_step(
        self, step_id: str, user_input: dict[str, Any] | None, current: dict[str, Any],
        own_id: str | None,
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._basic_errors(user_input)
            if not errors:
                self._pending = user_input
                if user_input[CONF_SOURCE] == SOURCE_ENTITY:
                    return await self.async_step_entity()
                return self._finish(None)
        return self.async_show_form(
            step_id=step_id,
            data_schema=self._basic_schema(user_input or current, own_id, step_id == "user"),
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        return await self._basic_step("user", user_input, {}, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        current = {CONF_NAME: subentry.title, **subentry.data}
        return await self._basic_step("reconfigure", user_input, current, subentry.subentry_id)

    async def async_step_entity(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Druhý krok jen pro zdroj z jiné entity."""
        if user_input is not None:
            return self._finish(user_input)
        current: dict[str, Any] = {}
        if self.source == SOURCE_RECONFIGURE:
            current = dict(self._get_reconfigure_subentry().data)
        return self.async_show_form(step_id="entity", data_schema=self._entity_schema(current))


class _MinutesTimeSelector(TimeSelector):
    """Výběr času jen s hodinami a minutami (sekundy u odečtu nemají smysl).

    Frontend volbu ``no_second`` zná, výběr v Home Assistantu ji zatím nemá ve schématu.
    """

    CONFIG_SCHEMA = vol.Schema({vol.Optional("no_second"): bool})

    def __init__(self) -> None:
        super().__init__({"no_second": True})


def _initial_at(day: Any, clock: Any) -> datetime | None:
    """Čas prvního odečtu z formuláře (datum a čas zvlášť, bez data dnes) v místním čase."""
    if not clock:
        return None
    parsed_clock = dt_util.parse_time(str(clock))
    if parsed_clock is None:
        return None
    if day:
        parsed_day = dt_util.parse_date(str(day))
        if parsed_day is None:
            return None
    else:
        parsed_day = dt_util.now().date()
    return datetime.combine(parsed_day, parsed_clock, dt_util.get_default_time_zone())
