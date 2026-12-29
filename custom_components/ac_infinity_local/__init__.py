from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONTROLLER_MODEL, CONTROLLER_NAME, DOMAIN, KINDS, MANUFACTURER, PROBE
from .hub import Hub
from .session import DEFAULT_TIMING

PLATFORMS = [Platform.BINARY_SENSOR, Platform.FAN, Platform.LIGHT, Platform.SENSOR]
TIMING = DEFAULT_TIMING

type AcInfinityConfigEntry = ConfigEntry[Hub]


async def async_setup_entry(hass: HomeAssistant, entry: AcInfinityConfigEntry) -> bool:
    hub = Hub(hass, entry, TIMING)
    entry.runtime_data = hub
    controller = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=CONTROLLER_NAME,
        manufacturer=MANUFACTURER,
        model=CONTROLLER_MODEL,
    )
    hub.controller_device_id = controller.id
    _remove_other_devices(hass, entry, hub.ports)
    _remove_other_kinds(hass, entry, hub.kinds)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await hub.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AcInfinityConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


def _remove_other_devices(
    hass: HomeAssistant, entry: AcInfinityConfigEntry, ports: dict[int, str]
) -> None:
    """Removes the entry's devices other than the controller, its probe and its managed ports."""
    registry = dr.async_get(hass)
    kept = {
        entry.entry_id,
        f"{entry.entry_id}-{PROBE}",
        *(f"{entry.entry_id}-{port}" for port in ports),
    }
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if any(
            domain == DOMAIN and identifier not in kept for domain, identifier in device.identifiers
        ):
            registry.async_remove_device(device.id)


def _remove_other_kinds(
    hass: HomeAssistant, entry: AcInfinityConfigEntry, kinds: dict[int, str]
) -> None:
    """Removes the entity a port had as another kind."""
    registry = er.async_get(hass)
    for port, kind in kinds.items():
        for other in KINDS:
            entity_id = registry.async_get_entity_id(
                other, DOMAIN, f"{entry.entry_id}-{port}-{other}"
            )
            if other != kind and entity_id is not None:
                registry.async_remove(entity_id)
