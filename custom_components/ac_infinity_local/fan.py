from __future__ import annotations

from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcInfinityConfigEntry
from .const import KIND_FAN, LEVEL_STEP
from .entity import PortEntity
from .messages import MAX_LEVEL


def level_of(percentage: int) -> int:
    return max(0, min(MAX_LEVEL, int(percentage / LEVEL_STEP + 0.5)))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcInfinityConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    async_add_entities(
        PortFan(hub, entry.entry_id, port) for port, kind in hub.kinds.items() if kind == KIND_FAN
    )


class PortFan(PortEntity, FanEntity):
    _attr_speed_count = MAX_LEVEL
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
    )

    @property
    def percentage(self) -> int | None:
        level = self.level
        return None if level is None else level * LEVEL_STEP

    async def async_set_percentage(self, percentage: int) -> None:
        await self.set_level(level_of(percentage))

    async def async_turn_on(
        self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any
    ) -> None:
        await self.set_level(None if percentage is None else level_of(percentage))
