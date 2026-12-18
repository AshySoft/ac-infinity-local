from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import CONTROLLER_MODEL, CONTROLLER_NAME, DOMAIN, MANUFACTURER, PROBE
from .hub import Hub, ports_of
from .session import DEFAULT_TIMING

PLATFORMS = [Platform.BINARY_SENSOR, Platform.FAN, Platform.SENSOR]
TIMING = DEFAULT_TIMING

type AcInfinityConfigEntry = ConfigEntry[Hub]


async def async_setup_entry(hass: HomeAssistant, entry: AcInfinityConfigEntry) -> bool:
    hub = Hub(hass, entry.data[CONF_HOST], entry.data[CONF_PORT], ports_of(entry), TIMING)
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
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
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


async def _reload(hass: HomeAssistant, entry: AcInfinityConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
