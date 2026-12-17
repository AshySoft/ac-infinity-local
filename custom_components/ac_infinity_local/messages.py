from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .frames import FIRST_REQUEST, SERVER, ProtocolError

KIND_READ = 0x0001
KIND_SET = 0x0003
KIND_CLOCK = 0x0014
KIND_KEEPALIVE = 0x0016

TAG_MODE = 0x10
TAG_FLAG = 0x11
TAG_SPEED = 0x12
TAG_PORT = 0xFF

MODE_OFF = 1
MODE_ON = 2
MAX_LEVEL = 10
FIRST_PORT = 1
LAST_PORT = 4

TEMPERATURE_AT = 8
HUMIDITY_AT = 10
NO_READING = -0x8000

CLOCK_SUFFIX = bytes.fromhex("00000025")


@dataclass(frozen=True)
class Request:
    frame_type: int
    kind: int
    body: bytes = b""


@dataclass(frozen=True)
class PortReport:
    mode: int
    speed: int

    @property
    def level(self) -> int:
        return self.speed if self.mode == MODE_ON else 0


@dataclass(frozen=True)
class Climate:
    temperature: float | None
    humidity: float | None


@dataclass(frozen=True)
class Step:
    flag: int
    speed: int
    mode: int
    pause: float


def read_body(port: int) -> bytes:
    return bytes([0x00, TAG_PORT, port])


def clock_body(now: datetime) -> bytes:
    stamp = [now.year - 2000, now.month, now.day, now.hour, now.minute, now.second]
    return bytes(stamp) + CLOCK_SUFFIX


def setup_requests(now: datetime) -> list[Request]:
    return [
        Request(FIRST_REQUEST, KIND_READ, read_body(0)),
        Request(SERVER, KIND_READ, read_body(4)),
        Request(SERVER, KIND_READ, read_body(3)),
        Request(SERVER, KIND_READ, read_body(2)),
        Request(SERVER, KIND_READ, read_body(1)),
        Request(SERVER, KIND_READ, bytes.fromhex("3637ff00")),
        Request(FIRST_REQUEST, KIND_READ, bytes.fromhex("01ff00")),
        Request(SERVER, KIND_CLOCK, clock_body(now)),
        Request(SERVER, KIND_KEEPALIVE),
    ]


def settings_body(flag: int, speed: int, mode: int, port: int) -> bytes:
    return bytes([TAG_FLAG, 1, flag, TAG_SPEED, 1, speed, TAG_MODE, 1, mode, TAG_PORT, port])


def settings_reply_body(port: int) -> bytes:
    return bytes([TAG_FLAG, 0, TAG_SPEED, 0, TAG_MODE, 0, TAG_PORT, port])


def parse_entries(body: bytes) -> dict[int, bytes]:
    entries: dict[int, bytes] = {}
    index = 0
    while index < len(body):
        tag = body[index]
        if index + 1 >= len(body):
            raise ProtocolError("entry is cut off")
        if tag == TAG_PORT:
            return entries
        length = body[index + 1]
        value = body[index + 2 : index + 2 + length]
        if len(value) != length:
            raise ProtocolError("entry is cut off")
        entries[tag] = value
        index += 2 + length
    return entries


def parse_report(body: bytes) -> PortReport:
    entries = parse_entries(body)
    mode = entries.get(TAG_MODE)
    speed = entries.get(TAG_SPEED)
    if mode is None or speed is None or len(mode) != 1 or len(speed) != 1:
        raise ProtocolError("report has no mode and speed")
    return PortReport(mode=mode[0], speed=speed[0])


def parse_climate(status: bytes) -> Climate:
    def reading(at: int) -> float | None:
        hundredths = int.from_bytes(status[at : at + 2], "big", signed=True)
        return None if hundredths == NO_READING else hundredths / 100

    return Climate(temperature=reading(TEMPERATURE_AT), humidity=reading(HUMIDITY_AT))


def plan_command(report: PortReport, level: int, on_gap: float, off_gap: float) -> list[Step]:
    if level == 0:
        if report.mode == MODE_OFF:
            return []
        return [
            Step(1, 0, MODE_ON, off_gap),
            Step(1, 0, MODE_OFF, off_gap),
            Step(0, 0, MODE_OFF, 0),
        ]
    if report.mode != MODE_ON:
        return [
            Step(1, 0, MODE_OFF, on_gap),
            Step(1, 0, MODE_ON, on_gap),
            Step(1, level, MODE_ON, 0),
        ]
    if report.speed == level:
        return []
    return [Step(1, level, MODE_ON, 0)]
