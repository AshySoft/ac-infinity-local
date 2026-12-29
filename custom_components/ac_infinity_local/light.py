from __future__ import annotations

from typing import Any

from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcInfinityConfigEntry
from .const import KIND_LIGHT
from .entity import PortEntity
from .messages import MAX_LEVEL

BRIGHTNESS_STEP = 255 / MAX_LEVEL


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcInfinityConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    async_add_entities(
        PortLight(hub, entry.entry_id, port)
        for port, kind in hub.kinds.items()
        if kind == KIND_LIGHT
    )


class PortLight(PortEntity, LightEntity):
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = frozenset({ColorMode.BRIGHTNESS})

    @property
    def brightness(self) -> int | None:
        level = self.level
        return None if level is None else round(level * BRIGHTNESS_STEP)

    async def async_turn_on(self, **kwargs: Any) -> None:
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        await self.set_level(
            None if brightness is None else max(1, round(brightness / BRIGHTNESS_STEP))
        )
