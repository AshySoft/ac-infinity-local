from __future__ import annotations

from ipaddress import AddressValueError, IPv4Address
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .blufi import NotConnected, PairingError, pairing_frames
from .const import (
    CONF_CONTROLLER,
    CONF_CONTROLLER_ADDRESS,
    CONF_KINDS,
    CONF_PORTS,
    CONF_SERVER,
    CONF_WIFI_NAME,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DOMAIN,
    KIND_FAN,
    KINDS,
)
from .hub import kinds_of, ports_of
from .messages import FIRST_PORT, LAST_PORT
from .pairing import (
    BluetoothFailed,
    BluetoothUnavailable,
    Found,
    controllers,
    own_address,
    pair_controller,
)


def port_field(number: int) -> str:
    return f"port_{number}"


def kind_field(number: int) -> str:
    return f"kind_{number}"


def ports_from_input(user_input: dict[str, Any]) -> dict[str, Any]:
    """The named ports and their kinds as the entry keeps them, empty when no port is named."""
    ports: dict[str, str] = {}
    kinds: dict[str, str] = {}
    for number in range(FIRST_PORT, LAST_PORT + 1):
        name = (user_input.get(port_field(number)) or "").strip()
        if name:
            ports[str(number)] = name
            kinds[str(number)] = user_input[kind_field(number)]
    return {CONF_PORTS: ports, CONF_KINDS: kinds} if ports else {}


def port_schema(names: dict[int, str], kinds: dict[int, str]) -> dict[Any, Any]:
    kind = SelectSelector(
        SelectSelectorConfig(
            options=list(KINDS), mode=SelectSelectorMode.DROPDOWN, translation_key="kind"
        )
    )
    schema: dict[Any, Any] = {}
    for number in range(FIRST_PORT, LAST_PORT + 1):
        key = vol.Optional(port_field(number), description={"suggested_value": names.get(number)})
        schema[key] = str
        schema[vol.Required(kind_field(number), default=kinds.get(number, KIND_FAN))] = kind
    return schema


class AcInfinityConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._found: list[Found] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return AcInfinityOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            ports = ports_from_input(user_input)
            if ports:
                self._data = {
                    CONF_HOST: user_input[CONF_HOST],
                    CONF_PORT: user_input[CONF_PORT],
                    **ports,
                }
                return await self.async_step_controller()
            errors["base"] = "no_ports"
        schema = {
            vol.Required(CONF_HOST, default=DEFAULT_HOST): str,
            vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                int, vol.Range(min=0, max=65535)
            ),
            **port_schema({1: ""}, {}),
        }
        return self.async_show_form(step_id="user", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_controller(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(step_id="controller", menu_options=["find", "paired"])

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(step_id="reconfigure", menu_options=["find", "address"])

    async def async_step_address(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                address = str(IPv4Address(user_input[CONF_CONTROLLER_ADDRESS].strip()))
            except AddressValueError:
                errors[CONF_CONTROLLER_ADDRESS] = "bad_address"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_CONTROLLER_ADDRESS: address}, reason="address_saved"
                )
        return self.async_show_form(
            step_id="address",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_CONTROLLER_ADDRESS): str}), user_input or entry.data
            ),
            errors=errors,
        )

    async def async_step_paired(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self._finish()

    async def async_step_find(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._found = controllers(self.hass)
            except BluetoothUnavailable:
                errors["base"] = "no_bluetooth"
            else:
                if self._found:
                    return await self.async_step_pair()
                errors["base"] = "no_controller"
        return self.async_show_form(step_id="find", data_schema=vol.Schema({}), errors=errors)

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        suggested: dict[str, Any] = {CONF_SERVER: await own_address(self.hass)}
        if user_input is not None:
            suggested = {key: value for key, value in user_input.items() if key != CONF_PASSWORD}
            name, password = user_input[CONF_WIFI_NAME], user_input[CONF_PASSWORD]
            server = f"{user_input[CONF_SERVER].strip()}:{self._port()}"
            try:
                pairing_frames(name, password, server)
                await pair_controller(
                    self.hass, user_input[CONF_CONTROLLER], name, password, server
                )
            except ValueError:
                errors["base"] = "bad_value"
            except BluetoothUnavailable:
                errors["base"] = "no_bluetooth"
            except BluetoothFailed:
                errors["base"] = "cannot_connect"
            except NotConnected:
                errors["base"] = "wifi_failed"
            except PairingError:
                errors["base"] = "pairing_failed"
            else:
                return self._finish()
        choices = {found.address: found.label for found in self._found}
        schema = vol.Schema(
            {
                vol.Required(CONF_CONTROLLER, default=self._found[0].address): vol.In(choices),
                vol.Required(CONF_WIFI_NAME): str,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_SERVER): str,
            }
        )
        return self.async_show_form(
            step_id="pair",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    def _port(self) -> int:
        if self.source == SOURCE_RECONFIGURE:
            return int(self._get_reconfigure_entry().data[CONF_PORT])
        return int(self._data[CONF_PORT])

    def _finish(self) -> ConfigFlowResult:
        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            kept = {
                key: value for key, value in entry.data.items() if key != CONF_CONTROLLER_ADDRESS
            }
            return self.async_update_reload_and_abort(entry, data=kept)
        return self.async_create_entry(title="AC Infinity Controller", data=self._data)


class AcInfinityOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            ports = ports_from_input(user_input)
            if ports:
                return self.async_create_entry(data=ports)
            errors["base"] = "no_ports"
        schema = vol.Schema(port_schema(ports_of(self.config_entry), kinds_of(self.config_entry)))
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
