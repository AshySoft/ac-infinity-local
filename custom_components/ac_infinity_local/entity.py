from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONTROLLER_MODEL, CONTROLLER_NAME, DOMAIN, MANUFACTURER, PROBE, PROBE_NAME
from .hub import Hub


class HubEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, hub: Hub) -> None:
        self._hub = hub

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._hub.async_add_listener(self.async_write_ha_state))


class ControllerEntity(HubEntity):
    def __init__(self, hub: Hub, entry_id: str, key: str) -> None:
        super().__init__(hub)
        self._attr_unique_id = f"{entry_id}-{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=CONTROLLER_NAME,
            manufacturer=MANUFACTURER,
            model=CONTROLLER_MODEL,
        )


def part_of_controller(hub: Hub, identifier: str, name: str, model: str) -> DeviceInfo:
    """A device of its own for a part of the controller, linked to the controller's device."""
    fields: dict[str, Any] = {
        "identifiers": {(DOMAIN, identifier)},
        "name": name,
        "manufacturer": MANUFACTURER,
        "model": model,
    }
    if hub.controller_device_id is not None:
        fields["via_device_id"] = hub.controller_device_id
    return DeviceInfo(**fields)


class ProbeEntity(HubEntity):
    def __init__(self, hub: Hub, entry_id: str, key: str) -> None:
        super().__init__(hub)
        self._attr_unique_id = f"{entry_id}-{key}"
        self._attr_device_info = part_of_controller(
            hub, f"{entry_id}-{PROBE}", PROBE_NAME, f"{CONTROLLER_MODEL} {PROBE}"
        )


class PortEntity(HubEntity):
    _attr_name = None

    def __init__(self, hub: Hub, entry_id: str, port: int) -> None:
        super().__init__(hub)
        self._port = port
        self._attr_unique_id = f"{entry_id}-{port}-{hub.kinds[port]}"
        self._attr_device_info = part_of_controller(
            hub, f"{entry_id}-{port}", hub.ports[port], f"{CONTROLLER_MODEL} port"
        )

    @property
    def available(self) -> bool:
        return self._hub.connected and self._port in self._hub.reports

    @property
    def level(self) -> int | None:
        report = self._hub.reports.get(self._port)
        return None if report is None else report.level

    @property
    def is_on(self) -> bool | None:
        level = self.level
        return None if level is None else level > 0

    async def set_level(self, level: int | None) -> None:
        """Sets the port to a level, or with none to the last level above 0 it had."""
        if level is None:
            level = self._hub.last_level.get(self._port, 1)
        await self._hub.async_set_level(self._port, level)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.set_level(0)
