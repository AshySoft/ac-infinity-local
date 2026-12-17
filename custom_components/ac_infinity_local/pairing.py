from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .blufi import NOTIFY_UUID, WRITE_UUID, WifiReport, pair

COMPANY = 2306
TYPE_CONTROLLER_69_PRO = 11
NAME_START = 6
NAME_END = 11
TYPE_AT = 12


class BluetoothUnavailable(Exception):
    pass


class BluetoothFailed(Exception):
    pass


@dataclass(frozen=True)
class Found:
    address: str
    label: str


class Advertiser(Protocol):
    address: str
    manufacturer_data: dict[int, bytes]


def find_controllers(advertisers: Iterable[Advertiser]) -> list[Found]:
    found: dict[str, Found] = {}
    for advertiser in advertisers:
        data = advertiser.manufacturer_data.get(COMPANY)
        if data is None or len(data) <= TYPE_AT or data[TYPE_AT] != TYPE_CONTROLLER_69_PRO:
            continue
        suffix = data[NAME_START:NAME_END].decode("ascii", errors="replace")
        label = f"Controller 69 Pro {suffix} ({advertiser.address})"
        found[advertiser.address] = Found(advertiser.address, label)
    return sorted(found.values(), key=lambda item: item.address)


async def exchange(client: Any, name: str, password: str, server: str) -> WifiReport:
    replies: asyncio.Queue[bytes] = asyncio.Queue()
    await client.start_notify(NOTIFY_UUID, lambda _, data: replies.put_nowait(bytes(data)))

    async def write(data: bytes) -> None:
        await client.write_gatt_char(WRITE_UUID, data, response=True)

    return await pair(write, replies, name, password, server)


def home_assistant_bluetooth(hass: HomeAssistant) -> Any:
    if "bluetooth" not in hass.config.components:
        raise BluetoothUnavailable
    from homeassistant.components import bluetooth

    return bluetooth


def controllers(hass: HomeAssistant) -> list[Found]:
    bluetooth = home_assistant_bluetooth(hass)
    return find_controllers(bluetooth.async_discovered_service_info(hass, connectable=True))


async def pair_controller(
    hass: HomeAssistant, address: str, name: str, password: str, server: str
) -> WifiReport:
    bluetooth = home_assistant_bluetooth(hass)
    from bleak.exc import BleakError
    from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

    device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    if device is None:
        raise BluetoothFailed("the controller is no longer in pairing mode")
    try:
        client = await establish_connection(BleakClientWithServiceCache, device, address)
        try:
            return await exchange(client, name, password, server)
        finally:
            await client.disconnect()
    except (BleakError, TimeoutError) as error:
        raise BluetoothFailed(str(error)) from error


async def own_address(hass: HomeAssistant) -> str | None:
    if "network" not in hass.config.components:
        return None
    from homeassistant.components import network

    try:
        return await network.async_get_source_ip(hass)
    except HomeAssistantError:
        return None
