from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from .blufi import NOTIFY_UUID, WRITE_UUID, PairingError, pair, pairing_frames


def read_password() -> str:
    if sys.stdin.isatty():
        return getpass.getpass("WiFi password: ")
    return sys.stdin.readline().rstrip("\r\n")


async def run(address: str, name: str, password: str, server: str, search: float) -> int:
    device = await BleakScanner.find_device_by_address(address, timeout=search)
    if device is None:
        print("The controller is not offering pairing. Hold its Port button for 5 seconds.")
        return 2
    replies: asyncio.Queue[bytes] = asyncio.Queue()
    try:
        async with BleakClient(device) as client:
            await client.start_notify(NOTIFY_UUID, lambda _, data: replies.put_nowait(bytes(data)))

            async def write(data: bytes) -> None:
                await client.write_gatt_char(WRITE_UUID, data, response=True)

            report = await pair(write, replies, name, password, server)
    except (PairingError, BleakError) as error:
        print(f"Pairing failed: {error}")
        return 1
    print(f"Paired: the controller joined {report.name} and was given the server {server}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="pairing", description="Pair a UIS Controller 69 Pro with a WiFi network and a server."
    )
    parser.add_argument("--address", required=True, help="the controller's Bluetooth address")
    parser.add_argument("--name", required=True, help="the WiFi network's name")
    parser.add_argument("--server", required=True, help="the server, as ADDRESS:PORT")
    parser.add_argument("--search", type=float, default=30.0, help="seconds to look for it")
    arguments = parser.parse_args()
    password = read_password()
    try:
        pairing_frames(arguments.name, password, arguments.server)
    except ValueError as error:
        print(f"Cannot pair: {error}.")
        return 2
    return asyncio.run(
        run(arguments.address, arguments.name, password, arguments.server, arguments.search)
    )


if __name__ == "__main__":
    sys.exit(main())
