from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback

from .const import CONF_PORTS, DEFAULT_HOST, DEFAULT_PORT, DOMAIN
from .hub import ports_of
from .messages import FIRST_PORT, LAST_PORT


def port_field(number: int) -> str:
    return f"port_{number}"


def ports_from_input(user_input: dict[str, Any]) -> dict[str, str]:
    ports: dict[str, str] = {}
    for number in range(FIRST_PORT, LAST_PORT + 1):
        name = (user_input.get(port_field(number)) or "").strip()
        if name:
            ports[str(number)] = name
    return ports


def port_schema(current: dict[int, str]) -> dict[Any, Any]:
    schema: dict[Any, Any] = {}
    for number in range(FIRST_PORT, LAST_PORT + 1):
        key = vol.Optional(port_field(number), description={"suggested_value": current.get(number)})
        schema[key] = str
    return schema


class AcInfinityConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return AcInfinityOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            ports = ports_from_input(user_input)
            if ports:
                data = {
                    CONF_HOST: user_input[CONF_HOST],
                    CONF_PORT: user_input[CONF_PORT],
                    CONF_PORTS: ports,
                }
                return self.async_create_entry(title="AC Infinity Controller", data=data)
            errors["base"] = "no_ports"
        schema = {
            vol.Required(CONF_HOST, default=DEFAULT_HOST): str,
            vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                int, vol.Range(min=0, max=65535)
            ),
            **port_schema({1: ""}),
        }
        return self.async_show_form(step_id="user", data_schema=vol.Schema(schema), errors=errors)


class AcInfinityOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            ports = ports_from_input(user_input)
            if ports:
                return self.async_create_entry(data={CONF_PORTS: ports})
            errors["base"] = "no_ports"
        schema = vol.Schema(port_schema(ports_of(self.config_entry)))
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
