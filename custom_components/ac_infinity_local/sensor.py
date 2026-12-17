from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AcInfinityConfigEntry
from .entity import ControllerEntity
from .hub import Hub
from .messages import Climate


@dataclass(frozen=True, kw_only=True)
class ProbeDescription(SensorEntityDescription):
    value: Callable[[Climate], float | None]


SENSORS = (
    ProbeDescription(
        key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda climate: climate.temperature,
    ),
    ProbeDescription(
        key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda climate: climate.humidity,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AcInfinityConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        ProbeSensor(entry.runtime_data, entry.entry_id, description) for description in SENSORS
    )


class ProbeSensor(ControllerEntity, SensorEntity):
    entity_description: ProbeDescription

    def __init__(self, hub: Hub, entry_id: str, description: ProbeDescription) -> None:
        super().__init__(hub, entry_id, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return self._hub.connected and self._hub.climate is not None

    @property
    def native_value(self) -> float | None:
        climate = self._hub.climate
        return None if climate is None else self.entity_description.value(climate)
