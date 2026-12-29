from __future__ import annotations

import socket
from typing import Any

import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ac_infinity_local import config_flow
from custom_components.ac_infinity_local.blufi import NotConnected, PairingError
from custom_components.ac_infinity_local.const import (
    CONF_CONTROLLER,
    CONF_CONTROLLER_ADDRESS,
    CONF_KINDS,
    CONF_PORTS,
    CONF_SERVER,
    CONF_WIFI_NAME,
    DOMAIN,
)
from custom_components.ac_infinity_local.pairing import (
    BluetoothFailed,
    BluetoothUnavailable,
    Found,
)

ADDRESS = "02:00:00:00:00:02"
FOUND = Found(ADDRESS, f"Controller 69 Pro ABCDE ({ADDRESS})")
OWN_ADDRESS = "192.0.2.10"
PASSWORD = "0123456789abcdef"
PORTS = {"1": "tent_3x3_2_exhaust"}
MANAGED = {CONF_PORTS: PORTS, CONF_KINDS: {"1": "fan"}}


@pytest.fixture(autouse=True)
def use_custom_integrations(enable_custom_integrations: None) -> None:
    return None


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Bluetooth:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.found: list[Found] | Exception = [FOUND]
        self.failure: Exception | None = None
        self.paired: list[tuple[str, str, str, str]] = []
        monkeypatch.setattr(config_flow, "controllers", self.controllers)
        monkeypatch.setattr(config_flow, "pair_controller", self.pair_controller)
        monkeypatch.setattr(config_flow, "own_address", self.own_address)

    def controllers(self, hass: HomeAssistant) -> list[Found]:
        if isinstance(self.found, Exception):
            raise self.found
        return self.found

    async def pair_controller(
        self, hass: HomeAssistant, address: str, name: str, password: str, server: str
    ) -> None:
        if self.failure is not None:
            raise self.failure
        self.paired.append((address, name, password, server))

    async def own_address(self, hass: HomeAssistant) -> str:
        return OWN_ADDRESS


@pytest.fixture
def bluetooth(monkeypatch: pytest.MonkeyPatch) -> Bluetooth:
    return Bluetooth(monkeypatch)


async def to_the_menu(hass: HomeAssistant, port: int) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: port, "port_1": PORTS["1"]}
    )


async def choose(hass: HomeAssistant, result: dict[str, Any], step: str) -> dict[str, Any]:
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": step})


async def submit(hass: HomeAssistant, result: dict[str, Any], **values: Any) -> dict[str, Any]:
    return await hass.config_entries.flow.async_configure(result["flow_id"], values)


def network(password: str = PASSWORD) -> dict[str, str]:
    return {
        CONF_CONTROLLER: ADDRESS,
        CONF_WIFI_NAME: "Home",
        CONF_PASSWORD: password,
        CONF_SERVER: OWN_ADDRESS,
    }


async def unload(hass: HomeAssistant, result: dict[str, Any]) -> None:
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(result["result"].entry_id)
    await hass.async_block_till_done()


async def test_an_entry_is_made_without_pairing_for_a_controller_already_paired(
    hass: HomeAssistant, bluetooth: Bluetooth
) -> None:
    port = free_port()
    menu = await to_the_menu(hass, port)
    assert menu["type"] is FlowResultType.MENU
    assert menu["menu_options"] == ["find", "paired"]
    done = await choose(hass, menu, "paired")
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"] == {CONF_HOST: "127.0.0.1", CONF_PORT: port, **MANAGED}
    assert bluetooth.paired == []
    await unload(hass, done)


async def test_pairing_while_adding_asks_for_the_button_and_then_the_network(
    hass: HomeAssistant, bluetooth: Bluetooth
) -> None:
    port = free_port()
    bluetooth.found = []
    find = await choose(hass, await to_the_menu(hass, port), "find")
    assert find["type"] is FlowResultType.FORM
    assert find["step_id"] == "find"
    none = await submit(hass, find)
    assert none["step_id"] == "find"
    assert none["errors"] == {"base": "no_controller"}
    bluetooth.found = [FOUND]
    pair = await submit(hass, none)
    assert pair["step_id"] == "pair"
    assert pair["errors"] == {}
    suggested = {
        key.schema: key.description for key in pair["data_schema"].schema if key.description
    }
    assert suggested[CONF_SERVER] == {"suggested_value": OWN_ADDRESS}
    done = await submit(hass, pair, **network())
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"] == {CONF_HOST: "127.0.0.1", CONF_PORT: port, **MANAGED}
    assert bluetooth.paired == [(ADDRESS, "Home", PASSWORD, f"{OWN_ADDRESS}:{port}")]
    await unload(hass, done)


async def test_looking_for_a_controller_says_when_bluetooth_is_not_set_up(
    hass: HomeAssistant, bluetooth: Bluetooth
) -> None:
    bluetooth.found = BluetoothUnavailable()
    find = await choose(hass, await to_the_menu(hass, free_port()), "find")
    refused = await submit(hass, find)
    assert refused["step_id"] == "find"
    assert refused["errors"] == {"base": "no_bluetooth"}


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (BluetoothFailed("gone"), "cannot_connect"),
        (BluetoothUnavailable(), "no_bluetooth"),
        (NotConnected("the controller is not connected"), "wifi_failed"),
        (PairingError("the controller did not answer"), "pairing_failed"),
    ],
)
async def test_a_failed_pairing_keeps_the_form_and_says_what_happened(
    hass: HomeAssistant, bluetooth: Bluetooth, failure: Exception, error: str
) -> None:
    find = await choose(hass, await to_the_menu(hass, free_port()), "find")
    pair = await submit(hass, find)
    bluetooth.failure = failure
    failed = await submit(hass, pair, **network())
    assert failed["type"] is FlowResultType.FORM
    assert failed["step_id"] == "pair"
    assert failed["errors"] == {"base": error}
    kept = {key.schema: key.description for key in failed["data_schema"].schema if key.description}
    assert kept[CONF_WIFI_NAME] == {"suggested_value": "Home"}
    assert CONF_PASSWORD not in kept
    bluetooth.failure = None
    done = await submit(hass, failed, **network())
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await unload(hass, done)


async def test_a_value_that_cannot_be_sent_is_refused_before_the_controller_is_contacted(
    hass: HomeAssistant, bluetooth: Bluetooth
) -> None:
    find = await choose(hass, await to_the_menu(hass, free_port()), "find")
    pair = await submit(hass, find)
    refused = await submit(hass, pair, **network(password="short"))
    assert refused["step_id"] == "pair"
    assert refused["errors"] == {"base": "bad_value"}
    assert bluetooth.paired == []


async def test_reconfiguring_pairs_again_and_forgets_the_controller_address(
    hass: HomeAssistant, bluetooth: Bluetooth
) -> None:
    port = free_port()
    data = {CONF_HOST: "127.0.0.1", CONF_PORT: port, CONF_PORTS: PORTS}
    entry = MockConfigEntry(domain=DOMAIN, data={**data, CONF_CONTROLLER_ADDRESS: "192.0.2.20"})
    entry.add_to_hass(hass)
    menu = await entry.start_reconfigure_flow(hass)
    assert menu["menu_options"] == ["find", "address"]
    pair = await submit(hass, await choose(hass, menu, "find"))
    assert pair["step_id"] == "pair"
    done = await submit(hass, pair, **network())
    assert done["type"] is FlowResultType.ABORT
    assert done["reason"] == "reconfigure_successful"
    assert bluetooth.paired == [(ADDRESS, "Home", PASSWORD, f"{OWN_ADDRESS}:{port}")]
    assert entry.data == data
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
