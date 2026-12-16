from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONTROLLER_MODEL, DOMAIN, MANUFACTURER
from .hub import Hub


class PortEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, hub: Hub, entry_id: str, port: int, name: str) -> None:
        self._hub = hub
        self._port = port
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}-{port}")},
            name=name,
            manufacturer=MANUFACTURER,
            model=f"{CONTROLLER_MODEL} port",
        )
        if hub.controller_device_id is not None:
            self._attr_device_info["via_device_id"] = hub.controller_device_id

    @property
    def available(self) -> bool:
        return self._hub.connected and self._port in self._hub.reports

    @property
    def level(self) -> int | None:
        report = self._hub.reports.get(self._port)
        return None if report is None else report.level

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._hub.async_add_listener(self.async_write_ha_state))
