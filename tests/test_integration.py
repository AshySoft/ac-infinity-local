from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components import ac_infinity_local as integration
from custom_components.ac_infinity_local.const import CONF_PORTS, DOMAIN, RETRY_SECONDS
from custom_components.ac_infinity_local.hub import Hub
from custom_components.ac_infinity_local.messages import KIND_SET, MODE_OFF, MODE_ON

from .conftest import FAST
from .simulator import Controller

FAN = "fan.tent_3x3_2_exhaust"
LEVEL = "sensor.tent_3x3_2_exhaust_level"
RUNNING = "binary_sensor.tent_3x3_2_exhaust"
CONNECTED = "binary_sensor.ac_infinity_controller_connected"


@pytest.fixture(autouse=True)
def use_custom_integrations(enable_custom_integrations: None) -> None:
    return None


@pytest.fixture(autouse=True)
def fast_timing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(integration, "TIMING", FAST)


class Bench:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.entry: MockConfigEntry | None = None
        self.controllers: list[Controller] = []

    @property
    def hub(self) -> Hub:
        assert self.entry is not None
        return self.entry.runtime_data

    async def start(self, ports: dict[str, str] | None = None, port: int = 0) -> Hub:
        self.entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_HOST: "127.0.0.1",
                CONF_PORT: port,
                CONF_PORTS: ports or {"1": "tent_3x3_2_exhaust"},
            },
        )
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()
        return self.hub

    async def attach(self, controller: Controller | None = None) -> Controller:
        controller = controller or Controller()
        self.controllers.append(controller)
        await controller.connect("127.0.0.1", self.hub.port)
        async with asyncio.timeout(3):
            while not self.hub.connected:
                await asyncio.sleep(0.01)
        await self.hass.async_block_till_done()
        return controller

    async def close(self) -> None:
        for controller in self.controllers:
            await controller.disconnect()
        if self.entry is not None and self.entry.state is ConfigEntryState.LOADED:
            await self.hass.config_entries.async_unload(self.entry.entry_id)
        await self.hass.async_block_till_done()


@pytest.fixture
async def bench(hass: HomeAssistant) -> AsyncIterator[Bench]:
    bench = Bench(hass)
    yield bench
    await bench.close()


async def call(hass: HomeAssistant, service: str, **data: Any) -> None:
    await hass.services.async_call("fan", service, {"entity_id": FAN, **data}, blocking=True)


def state(hass: HomeAssistant, entity_id: str) -> str:
    found = hass.states.get(entity_id)
    assert found is not None, entity_id
    return found.state


async def wait_for(hass: HomeAssistant, condition) -> None:
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.01)
    await hass.async_block_till_done()


async def test_the_entities_exist_but_are_unavailable_until_the_controller_connects(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    assert state(hass, FAN) == STATE_UNAVAILABLE
    assert state(hass, LEVEL) == STATE_UNAVAILABLE
    assert state(hass, RUNNING) == STATE_UNAVAILABLE
    assert state(hass, CONNECTED) == STATE_OFF


async def test_a_connected_controller_shows_its_port(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start()
    await bench.attach()
    assert state(hass, CONNECTED) == STATE_ON
    assert state(hass, FAN) == STATE_OFF
    assert hass.states.get(FAN).attributes["percentage"] == 0
    assert state(hass, LEVEL) == "0"
    assert state(hass, RUNNING) == STATE_OFF


async def test_the_integration_never_sets_a_port_on_its_own(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start({"1": "tent_3x3_2_exhaust", "2": "tent_3x3_1_exhaust"})
    controller = await bench.attach()
    assert controller.settings == []
    assert state(hass, "fan.tent_3x3_1_exhaust") == STATE_ON
    assert hass.states.get("fan.tent_3x3_1_exhaust").attributes["percentage"] == 100


async def test_setting_a_percentage_sets_the_level(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start()
    controller = await bench.attach()
    await call(hass, "set_percentage", percentage=70)
    assert (controller.ports[1].mode, controller.ports[1].speed) == (MODE_ON, 7)
    assert state(hass, FAN) == STATE_ON
    assert hass.states.get(FAN).attributes["percentage"] == 70
    assert state(hass, LEVEL) == "7"
    assert state(hass, RUNNING) == STATE_ON


async def test_turning_off_sets_level_zero(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start()
    controller = await bench.attach()
    await call(hass, "set_percentage", percentage=40)
    await call(hass, "turn_off")
    assert controller.ports[1].mode == MODE_OFF
    assert state(hass, FAN) == STATE_OFF
    assert state(hass, LEVEL) == "0"
    assert state(hass, RUNNING) == STATE_OFF


async def test_turning_on_with_no_percentage_restores_the_last_level(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    controller = await bench.attach()
    await call(hass, "turn_on")
    assert controller.ports[1].speed == 1
    await call(hass, "set_percentage", percentage=40)
    await call(hass, "turn_off")
    await call(hass, "turn_on")
    assert (controller.ports[1].mode, controller.ports[1].speed) == (MODE_ON, 4)


@pytest.mark.parametrize(
    ("percentage", "level"), [(100, 10), (95, 10), (25, 3), (24, 2), (5, 1), (4, 0), (0, 0)]
)
async def test_a_percentage_rounds_to_the_nearest_level(
    hass: HomeAssistant, bench: Bench, percentage: int, level: int
) -> None:
    await bench.start()
    controller = await bench.attach()
    await call(hass, "set_percentage", percentage=percentage)
    assert controller.ports[1].speed == level
    assert state(hass, LEVEL) == str(level)


async def test_the_second_port_has_its_own_entities(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start({"1": "tent_3x3_2_exhaust", "2": "tent_3x3_1_exhaust"})
    controller = await bench.attach()
    await hass.services.async_call(
        "fan", "turn_off", {"entity_id": "fan.tent_3x3_1_exhaust"}, blocking=True
    )
    assert controller.ports[2].mode == MODE_OFF
    assert controller.ports[1].mode == MODE_OFF
    assert state(hass, "fan.tent_3x3_1_exhaust") == STATE_OFF
    assert state(hass, "sensor.tent_3x3_1_exhaust_level") == "0"
    assert {setting.port for setting in controller.settings} == {2}


async def test_a_disconnected_controller_makes_its_ports_unavailable(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    controller = await bench.attach()
    await controller.disconnect()
    await wait_for(hass, lambda: not bench.hub.connected)
    assert state(hass, CONNECTED) == STATE_OFF
    assert state(hass, FAN) == STATE_UNAVAILABLE
    assert state(hass, LEVEL) == STATE_UNAVAILABLE
    assert state(hass, RUNNING) == STATE_UNAVAILABLE


async def test_a_command_with_no_controller_connected_fails(
    hass: HomeAssistant, bench: Bench
) -> None:
    hub = await bench.start()
    with pytest.raises(HomeAssistantError):
        await hub.async_set_level(1, 3)
    await call(hass, "turn_on")
    assert state(hass, FAN) == STATE_UNAVAILABLE


async def test_a_command_the_controller_does_not_answer_fails_and_disconnects(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    controller = await bench.attach()
    controller.silent_kinds.add(KIND_SET)
    with pytest.raises(HomeAssistantError):
        await call(hass, "set_percentage", percentage=50)
    await wait_for(hass, lambda: not bench.hub.connected)
    assert state(hass, CONNECTED) == STATE_OFF


async def test_the_entity_ids_are_those_the_exhaust_automation_uses(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    ids = {
        entry.entity_id
        for entry in er.async_entries_for_config_entry(er.async_get(hass), bench.entry.entry_id)
    }
    assert ids == {FAN, LEVEL, RUNNING, CONNECTED}


async def test_listening_is_retried_until_the_address_is_free(
    hass: HomeAssistant, bench: Bench
) -> None:
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen()
    hub = await bench.start(port=blocker.getsockname()[1])
    assert not hub.listening
    blocker.close()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=RETRY_SECONDS + 1))
    await hass.async_block_till_done()
    assert hub.listening
    await bench.attach()
    assert state(hass, CONNECTED) == STATE_ON


async def test_unloading_stops_listening(hass: HomeAssistant, bench: Bench) -> None:
    hub = await bench.start()
    port = hub.port
    assert await hass.config_entries.async_unload(bench.entry.entry_id)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1).close()


async def test_the_config_flow_asks_for_the_ports_and_makes_the_entry(
    hass: HomeAssistant,
) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    empty = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: 0}
    )
    assert empty["type"] is FlowResultType.FORM
    assert empty["errors"] == {"base": "no_ports"}
    done = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "127.0.0.1", CONF_PORT: 0, "port_1": " tent_3x3_2_exhaust "},
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"] == {
        CONF_HOST: "127.0.0.1",
        CONF_PORT: 0,
        CONF_PORTS: {"1": "tent_3x3_2_exhaust"},
    }
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(done["result"].entry_id)
    await hass.async_block_till_done()


async def test_the_options_flow_adds_a_port(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start()
    result = await hass.config_entries.options.async_init(bench.entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    done = await hass.config_entries.options.async_configure(
        result["flow_id"], {"port_1": "tent_3x3_2_exhaust", "port_2": "tent_3x3_1_exhaust"}
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hass.states.get("fan.tent_3x3_1_exhaust") is not None
    assert hass.states.get(FAN) is not None
    await bench.attach()
    assert state(hass, "fan.tent_3x3_1_exhaust") == STATE_ON


async def test_removing_a_port_in_the_options_removes_its_device_and_entities(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start({"1": "tent_3x3_2_exhaust", "2": "tent_3x3_1_exhaust"})
    assert hass.states.get("fan.tent_3x3_1_exhaust") is not None
    result = await hass.config_entries.options.async_init(bench.entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"port_1": "tent_3x3_2_exhaust"}
    )
    await hass.async_block_till_done()
    assert hass.states.get("fan.tent_3x3_1_exhaust") is None
    assert hass.states.get("sensor.tent_3x3_1_exhaust_level") is None
    assert hass.states.get(FAN) is not None
    registry = er.async_get(hass)
    assert registry.async_get("fan.tent_3x3_1_exhaust") is None


async def test_the_options_flow_refuses_no_ports(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start()
    result = await hass.config_entries.options.async_init(bench.entry.entry_id)
    refused = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert refused["type"] is FlowResultType.FORM
    assert refused["errors"] == {"base": "no_ports"}
