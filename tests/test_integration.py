from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components import ac_infinity_local as integration
from custom_components.ac_infinity_local.const import (
    CONF_CONTROLLER_ADDRESS,
    CONF_KINDS,
    CONF_PORTS,
    DOMAIN,
    ISSUE_REFUSED,
    PROBE,
    RETRY_SECONDS,
)
from custom_components.ac_infinity_local.hub import Hub
from custom_components.ac_infinity_local.messages import KIND_READ, KIND_SET, MODE_OFF, MODE_ON

from .conftest import FAST
from .simulator import Controller, status_message

FAN = "fan.tent_3x3_2_exhaust"
CONNECTED = "binary_sensor.ac_infinity_controller_connected"
TEMPERATURE = "sensor.ac_infinity_probe_temperature"
HUMIDITY = "sensor.ac_infinity_probe_humidity"
MISSING = -0x8000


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

    async def start(
        self,
        ports: dict[str, str] | None = None,
        port: int = 0,
        before: Callable[[MockConfigEntry], None] | None = None,
    ) -> Hub:
        self.entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_HOST: "127.0.0.1",
                CONF_PORT: port,
                CONF_PORTS: ports or {"1": "tent_3x3_2_exhaust"},
            },
        )
        self.entry.add_to_hass(self.hass)
        if before is not None:
            before(self.entry)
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
    assert state(hass, CONNECTED) == STATE_OFF


async def test_a_connected_controller_shows_its_port(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start()
    await bench.attach()
    assert state(hass, CONNECTED) == STATE_ON
    assert state(hass, FAN) == STATE_OFF
    assert hass.states.get(FAN).attributes["percentage"] == 0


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


async def test_turning_off_sets_level_zero(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start()
    controller = await bench.attach()
    await call(hass, "set_percentage", percentage=40)
    await call(hass, "turn_off")
    assert controller.ports[1].mode == MODE_OFF
    assert state(hass, FAN) == STATE_OFF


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
    assert hass.states.get(FAN).attributes["percentage"] == level * 10


async def test_the_second_port_has_its_own_entities(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start({"1": "tent_3x3_2_exhaust", "2": "tent_3x3_1_exhaust"})
    controller = await bench.attach()
    await hass.services.async_call(
        "fan", "turn_off", {"entity_id": "fan.tent_3x3_1_exhaust"}, blocking=True
    )
    assert controller.ports[2].mode == MODE_OFF
    assert controller.ports[1].mode == MODE_OFF
    assert state(hass, "fan.tent_3x3_1_exhaust") == STATE_OFF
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


async def test_the_fan_entity_id_is_the_one_the_exhaust_automation_uses(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    ids = {
        entry.entity_id
        for entry in er.async_entries_for_config_entry(er.async_get(hass), bench.entry.entry_id)
    }
    assert ids == {FAN, CONNECTED, TEMPERATURE, HUMIDITY}


def device_of(hass: HomeAssistant, entity_id: str) -> dr.DeviceEntry:
    entry = er.async_get(hass).async_get(entity_id)
    assert entry is not None and entry.device_id is not None, entity_id
    device = dr.async_get(hass).async_get(entry.device_id)
    assert device is not None
    return device


async def test_the_probe_is_a_device_of_its_own_linked_to_the_controller(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    probe, controller = device_of(hass, TEMPERATURE), device_of(hass, CONNECTED)
    assert device_of(hass, HUMIDITY) == probe
    assert probe.identifiers == {(DOMAIN, f"{bench.entry.entry_id}-{PROBE}")}
    assert (probe.name, probe.model) == ("AC Infinity Probe", "UIS Controller 69 Pro probe")
    assert probe.via_device_id == controller.id
    assert controller.name == "AC Infinity Controller"


async def test_an_earlier_install_keeps_its_entity_ids_on_the_probe_device(
    hass: HomeAssistant, bench: Bench
) -> None:
    def renamed(entry: MockConfigEntry) -> None:
        for key, object_id in (("temperature", "lung_room_temp"), ("humidity", "lung_room_rh")):
            er.async_get(hass).async_get_or_create(
                "sensor",
                DOMAIN,
                f"{entry.entry_id}-{key}",
                suggested_object_id=object_id,
                config_entry=entry,
            )

    await bench.start(before=renamed)
    probe = device_of(hass, "sensor.lung_room_temp")
    assert device_of(hass, "sensor.lung_room_rh") == probe
    assert probe.name == "AC Infinity Probe"
    assert hass.states.get(TEMPERATURE) is None


async def test_the_probe_shows_the_readings_of_the_status_message(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    assert state(hass, TEMPERATURE) == state(hass, HUMIDITY) == STATE_UNAVAILABLE
    await bench.attach()
    await wait_for(hass, lambda: state(hass, TEMPERATURE) != STATE_UNAVAILABLE)
    assert (state(hass, TEMPERATURE), state(hass, HUMIDITY)) == ("22.49", "42.89")
    attributes = hass.states.get(TEMPERATURE).attributes
    assert (attributes["device_class"], attributes["state_class"]) == ("temperature", "measurement")
    assert attributes["unit_of_measurement"] == "°C"
    assert hass.states.get(HUMIDITY).attributes["unit_of_measurement"] == "%"


async def test_every_status_message_is_a_state_even_when_several_arrive_at_once(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    controller = Controller()
    controller.send_status = False
    await bench.attach(controller)
    assert state(hass, TEMPERATURE) == STATE_UNAVAILABLE
    seen: dict[str, list[str]] = {TEMPERATURE: [], HUMIDITY: []}
    async_track_state_change_event(
        hass,
        list(seen),
        callback(lambda event: seen[event.data["entity_id"]].append(event.data["new_state"].state)),
    )
    controller.send(b"".join(status_message(2000 + n, 5000 - n) for n in range(5)))
    await wait_for(hass, lambda: state(hass, TEMPERATURE) == "20.04")
    assert seen[TEMPERATURE] == ["20.0", "20.01", "20.02", "20.03", "20.04"]
    assert seen[HUMIDITY] == ["50.0", "49.99", "49.98", "49.97", "49.96"]


async def test_a_missing_reading_is_unknown_and_leaves_the_other_one(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    controller = Controller()
    controller.status = status_message(MISSING, 4289)
    await bench.attach(controller)
    await wait_for(hass, lambda: state(hass, HUMIDITY) == "42.89")
    assert state(hass, TEMPERATURE) == STATE_UNKNOWN


async def test_the_probe_is_unavailable_after_a_disconnect_until_a_new_reading(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    controller = await bench.attach()
    await wait_for(hass, lambda: state(hass, TEMPERATURE) == "22.49")
    await controller.disconnect()
    await wait_for(hass, lambda: not bench.hub.connected)
    assert state(hass, TEMPERATURE) == state(hass, HUMIDITY) == STATE_UNAVAILABLE
    quiet = Controller()
    quiet.send_status = False
    await bench.attach(quiet)
    assert state(hass, TEMPERATURE) == state(hass, HUMIDITY) == STATE_UNAVAILABLE
    quiet.send(status_message(-550, 100))
    await wait_for(hass, lambda: state(hass, TEMPERATURE) == "-5.5")
    assert state(hass, HUMIDITY) == "1.0"


async def test_a_connection_that_replaces_another_does_not_show_its_reading(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    await bench.attach()
    await wait_for(hass, lambda: state(hass, TEMPERATURE) == "22.49")
    quiet = Controller()
    quiet.send_status = False
    await bench.attach(quiet)
    await wait_for(hass, lambda: state(hass, TEMPERATURE) == STATE_UNAVAILABLE)
    assert state(hass, CONNECTED) == STATE_ON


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


async def test_only_the_first_address_to_answer_as_a_controller_is_served(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start()
    silent, stranger = Controller(), Controller()
    bench.controllers += [silent, stranger]
    silent.silent_kinds.add(KIND_READ)
    await silent.connect("127.0.0.1", bench.hub.port, source="127.0.0.3")
    controller = await bench.attach()
    assert bench.entry.data[CONF_CONTROLLER_ADDRESS] == "127.0.0.1"
    await stranger.connect("127.0.0.1", bench.hub.port, source="127.0.0.2")
    async with asyncio.timeout(3):
        await stranger.closed.wait()
    assert stranger.received == []
    await call(hass, "set_percentage", percentage=30)
    assert controller.ports[1].speed == 3


async def test_a_controller_at_a_new_address_is_refused_until_reconfigure_stores_it(
    hass: HomeAssistant, bench: Bench
) -> None:
    await bench.start(
        before=lambda entry: hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_CONTROLLER_ADDRESS: "127.0.0.2"}
        )
    )
    moved = Controller()
    bench.controllers.append(moved)
    await moved.connect("127.0.0.1", bench.hub.port)
    async with asyncio.timeout(3):
        await moved.closed.wait()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_REFUSED)
    assert issue is not None
    assert issue.translation_placeholders == {"refused": "127.0.0.1", "stored": "127.0.0.2"}
    menu = await bench.entry.start_reconfigure_flow(hass)
    form = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "address"}
    )
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {CONF_CONTROLLER_ADDRESS: "127.0.0.1"}
    )
    assert done["reason"] == "address_saved"
    await hass.async_block_till_done()
    await bench.attach()
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_REFUSED) is None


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
    menu = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "127.0.0.1", CONF_PORT: 0, "port_1": " tent_3x3_2_exhaust "},
    )
    assert menu["type"] is FlowResultType.MENU
    done = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "paired"}
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"] == {
        CONF_HOST: "127.0.0.1",
        CONF_PORT: 0,
        CONF_PORTS: {"1": "tent_3x3_2_exhaust"},
        CONF_KINDS: {"1": "fan"},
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
    assert hass.states.get(FAN) is not None
    registry = er.async_get(hass)
    assert registry.async_get("fan.tent_3x3_1_exhaust") is None
    assert device_of(hass, TEMPERATURE).name == "AC Infinity Probe"


async def test_a_port_changed_to_a_light_is_dimmed_in_ten_levels(
    hass: HomeAssistant, bench: Bench
) -> None:
    light = "light.tent_3x3_2_exhaust"
    await bench.start()
    device = device_of(hass, FAN)
    form = await hass.config_entries.options.async_init(bench.entry.entry_id)
    await hass.config_entries.options.async_configure(
        form["flow_id"], {"port_1": "tent_3x3_2_exhaust", "kind_1": "light"}
    )
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(FAN) is None
    assert device_of(hass, light).id == device.id

    async def turn(service: str, **data: Any) -> None:
        await hass.services.async_call(
            "light", service, {"entity_id": light, **data}, blocking=True
        )

    controller = await bench.attach()
    assert state(hass, light) == STATE_OFF
    await turn("turn_on", brightness=1)
    assert controller.ports[1].speed == 1
    for level in range(1, 11):
        await turn("turn_on", brightness_pct=level * 10)
        assert (controller.ports[1].mode, controller.ports[1].speed) == (MODE_ON, level)
        shown = hass.states.get(light).attributes["brightness"]
        await turn("turn_on", brightness=shown)
        assert controller.ports[1].speed == level
    await turn("turn_on", brightness_pct=60)
    await turn("turn_off")
    assert (controller.ports[1].mode, state(hass, light)) == (MODE_OFF, STATE_OFF)
    await turn("turn_on")
    assert (controller.ports[1].speed, state(hass, light)) == (6, STATE_ON)


async def test_the_options_flow_refuses_no_ports(hass: HomeAssistant, bench: Bench) -> None:
    await bench.start()
    result = await hass.config_entries.options.async_init(bench.entry.entry_id)
    refused = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert refused["type"] is FlowResultType.FORM
    assert refused["errors"] == {"base": "no_ports"}
