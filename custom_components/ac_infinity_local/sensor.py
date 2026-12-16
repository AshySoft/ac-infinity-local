from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcInfinityConfigEntry
from .entity import PortEntity
from .hub import Hub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcInfinityConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    async_add_entities(
        PortLevelSensor(hub, entry.entry_id, port, name) for port, name in hub.ports.items()
    )


class PortLevelSensor(PortEntity, SensorEntity):
    _attr_name = "Level"

    def __init__(self, hub: Hub, entry_id: str, port: int, name: str) -> None:
        super().__init__(hub, entry_id, port, name)
        self._attr_unique_id = f"{entry_id}-{port}-level"

    @property
    def native_value(self) -> int | None:
        return self.level
