from __future__ import annotations

from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcInfinityConfigEntry
from .const import LEVEL_STEP
from .entity import PortEntity
from .hub import Hub
from .messages import MAX_LEVEL


def level_of(percentage: int) -> int:
    return max(0, min(MAX_LEVEL, int(percentage / LEVEL_STEP + 0.5)))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcInfinityConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    async_add_entities(PortFan(hub, entry.entry_id, port, name) for port, name in hub.ports.items())


class PortFan(PortEntity, FanEntity):
    _attr_name = None
    _attr_speed_count = MAX_LEVEL
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
    )

    def __init__(self, hub: Hub, entry_id: str, port: int, name: str) -> None:
        super().__init__(hub, entry_id, port, name)
        self._attr_unique_id = f"{entry_id}-{port}-fan"

    @property
    def percentage(self) -> int | None:
        level = self.level
        return None if level is None else level * LEVEL_STEP

    @property
    def is_on(self) -> bool | None:
        level = self.level
        return None if level is None else level > 0

    async def async_set_percentage(self, percentage: int) -> None:
        await self._hub.async_set_level(self._port, level_of(percentage))

    async def async_turn_on(
        self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any
    ) -> None:
        if percentage is None:
            level = self._hub.last_level.get(self._port, 1)
        else:
            level = level_of(percentage)
        await self._hub.async_set_level(self._port, level)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._hub.async_set_level(self._port, 0)
