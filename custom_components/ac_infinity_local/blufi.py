from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

WRITE_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000ff02-0000-1000-8000-00805f9b34fb"
CONTROL = 0
DATA = 1
WANTS_ACK = 0x08
SUBTYPE_ACK = 0
SUBTYPE_MODE = 2
SUBTYPE_CONNECT = 3
SUBTYPE_NAME = 2
SUBTYPE_PASSWORD = 3
SUBTYPE_REPORT = 15
SUBTYPE_ERROR = 18
SUBTYPE_SERVER = 19
STATION_MODE = b"\x01"
CONNECTED = 0
TAG_ACCESS_POINT = 1
TAG_NAME = 2
MAX_DATA = 255
STATES = {
    0: "connected with an address",
    1: "not connected",
    2: "connecting",
    3: "connected without an address",
}


class PairingError(Exception):
    pass


class NotConnected(PairingError):
    pass


@dataclass(frozen=True)
class Reply:
    kind: int
    subtype: int
    sequence: int
    data: bytes

    def is_a(self, kind: int, subtype: int) -> bool:
        return self.kind == kind and self.subtype == subtype


@dataclass(frozen=True)
class WifiReport:
    mode: int
    state: int
    access_point: bytes | None
    name: str | None

    @property
    def connected(self) -> bool:
        return self.state == CONNECTED

    @property
    def state_text(self) -> str:
        return STATES.get(self.state, f"state {self.state}")


def frame(kind: int, subtype: int, sequence: int, data: bytes = b"", ack: bool = False) -> bytes:
    if len(data) > MAX_DATA:
        raise ValueError(f"{len(data)} bytes of data do not fit a frame")
    return bytes([kind | subtype << 2, WANTS_ACK if ack else 0, sequence & 0xFF, len(data)]) + data


def pairing_frames(name: str, password: str, server: str) -> list[bytes]:
    name_bytes, password_bytes, server_bytes = name.encode(), password.encode(), server.encode()
    if not 1 <= len(name_bytes) <= 32:
        raise ValueError("a network name is 1 to 32 bytes")
    if not 8 <= len(password_bytes) <= 63:
        raise ValueError("a password is 8 to 63 bytes")
    address, _, port = server.rpartition(":")
    if not address or not port.isdecimal() or not 0 < int(port) < 65536:
        raise ValueError("a server is an address, a colon and a port")
    return [
        frame(CONTROL, SUBTYPE_MODE, 0, STATION_MODE, ack=True),
        frame(DATA, SUBTYPE_NAME, 1, name_bytes),
        frame(DATA, SUBTYPE_PASSWORD, 2, password_bytes),
        frame(CONTROL, SUBTYPE_CONNECT, 3),
        frame(DATA, SUBTYPE_SERVER, 4, server_bytes),
    ]


def parse_reply(data: bytes) -> Reply:
    if len(data) < 4 or len(data) != 4 + data[3]:
        raise PairingError(f"a reply of {len(data)} bytes is not a frame")
    return Reply(data[0] & 3, data[0] >> 2, data[2], data[4:])


def wifi_report(reply: Reply) -> WifiReport:
    data = reply.data
    if not reply.is_a(DATA, SUBTYPE_REPORT) or len(data) < 3:
        raise PairingError("the reply is not a WiFi report")
    access_point: bytes | None = None
    name: str | None = None
    rest = data[3:]
    while len(rest) >= 2 and len(rest) >= 2 + rest[1]:
        tag, value, rest = rest[0], rest[2 : 2 + rest[1]], rest[2 + rest[1] :]
        if tag == TAG_ACCESS_POINT:
            access_point = value
        elif tag == TAG_NAME:
            name = value.decode(errors="replace")
    return WifiReport(data[0], data[1], access_point, name)


async def pair(
    write: Callable[[bytes], Awaitable[None]],
    replies: asyncio.Queue[bytes],
    name: str,
    password: str,
    server: str,
    reply_timeout: float = 20.0,
    gap: float = 0.1,
) -> WifiReport:
    mode, name_frame, password_frame, connect, server_frame = pairing_frames(name, password, server)

    async def wait_for(kind: int, subtype: int) -> Reply:
        try:
            async with asyncio.timeout(reply_timeout):
                while True:
                    reply = parse_reply(await replies.get())
                    if reply.is_a(DATA, SUBTYPE_ERROR):
                        code = reply.data[0] if reply.data else -1
                        raise PairingError(f"the controller reported error {code}")
                    if reply.is_a(kind, subtype):
                        return reply
        except TimeoutError as error:
            raise PairingError("the controller did not answer") from error

    await write(mode)
    await wait_for(CONTROL, SUBTYPE_ACK)
    await asyncio.sleep(gap)
    await write(name_frame)
    await asyncio.sleep(gap)
    await write(password_frame)
    await asyncio.sleep(gap)
    await write(connect)
    report = wifi_report(await wait_for(DATA, SUBTYPE_REPORT))
    if not report.connected:
        raise NotConnected(f"the controller is {report.state_text}")
    await asyncio.sleep(gap)
    await write(server_frame)
    wanted = server.encode()
    while (await wait_for(DATA, SUBTYPE_SERVER)).data != wanted:
        pass
    return report
