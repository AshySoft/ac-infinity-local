from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcInfinityConfigEntry
from .const import CONTROLLER_MODEL, DOMAIN, MANUFACTURER
from .entity import PortEntity
from .hub import Hub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcInfinityConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    entities: list[BinarySensorEntity] = [ControllerConnected(hub, entry.entry_id)]
    entities.extend(
        PortRunning(hub, entry.entry_id, port, name) for port, name in hub.ports.items()
    )
    async_add_entities(entities)


class PortRunning(PortEntity, BinarySensorEntity):
    _attr_name = None
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, hub: Hub, entry_id: str, port: int, name: str) -> None:
        super().__init__(hub, entry_id, port, name)
        self._attr_unique_id = f"{entry_id}-{port}-running"

    @property
    def is_on(self) -> bool | None:
        level = self.level
        return None if level is None else level > 0


class ControllerConnected(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_name = "Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, hub: Hub, entry_id: str) -> None:
        self._hub = hub
        self._attr_unique_id = f"{entry_id}-connected"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="AC Infinity Controller",
            manufacturer=MANUFACTURER,
            model=CONTROLLER_MODEL,
        )

    @property
    def is_on(self) -> bool:
        return self._hub.connected

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._hub.async_add_listener(self.async_write_ha_state))
