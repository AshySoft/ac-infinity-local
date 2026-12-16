from __future__ import annotations

from dataclasses import dataclass

MARKER = 0xA5
SERVER = 0x07
CONTROLLER = 0x17
FIRST_REQUEST = 0x00
STATUS_PREFIX = b"\x1e\xff"
STATUS_LENGTH = 54
HEADER_LENGTH = 8
KIND_LENGTH = 2
CHECKSUM_LENGTH = 2


class ProtocolError(Exception):
    pass


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


@dataclass(frozen=True)
class Frame:
    frame_type: int
    counter: int
    kind: int
    body: bytes = b""

    def encode(self) -> bytes:
        header = bytes([MARKER, self.frame_type])
        header += len(self.body).to_bytes(2, "big") + self.counter.to_bytes(2, "big")
        tail = self.kind.to_bytes(KIND_LENGTH, "big") + self.body
        return (
            header
            + crc16(header).to_bytes(CHECKSUM_LENGTH, "big")
            + tail
            + crc16(tail).to_bytes(CHECKSUM_LENGTH, "big")
        )


@dataclass(frozen=True)
class Status:
    data: bytes


class Reader:
    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[Frame | Status]:
        self._buffer.extend(data)
        messages: list[Frame | Status] = []
        while self._buffer:
            message = self._take()
            if message is None:
                break
            messages.append(message)
        return messages

    def _take(self) -> Frame | Status | None:
        buffer = self._buffer
        first = buffer[0]
        if first == MARKER:
            return self._take_frame()
        if first == STATUS_PREFIX[0]:
            return self._take_status()
        raise ProtocolError(f"unexpected byte {first:#04x}")

    def _take_frame(self) -> Frame | None:
        buffer = self._buffer
        if len(buffer) < HEADER_LENGTH:
            return None
        if crc16(bytes(buffer[:6])) != int.from_bytes(buffer[6:8], "big"):
            raise ProtocolError("header checksum is wrong")
        total = HEADER_LENGTH + KIND_LENGTH + int.from_bytes(buffer[2:4], "big") + CHECKSUM_LENGTH
        if len(buffer) < total:
            return None
        tail = bytes(buffer[HEADER_LENGTH : total - CHECKSUM_LENGTH])
        if crc16(tail) != int.from_bytes(buffer[total - CHECKSUM_LENGTH : total], "big"):
            raise ProtocolError("body checksum is wrong")
        frame = Frame(
            frame_type=buffer[1],
            counter=int.from_bytes(buffer[4:6], "big"),
            kind=int.from_bytes(tail[:KIND_LENGTH], "big"),
            body=tail[KIND_LENGTH:],
        )
        del buffer[:total]
        return frame

    def _take_status(self) -> Status | None:
        buffer = self._buffer
        if len(buffer) >= len(STATUS_PREFIX) and bytes(buffer[:2]) != STATUS_PREFIX:
            raise ProtocolError("status message does not start as one")
        if len(buffer) < STATUS_LENGTH:
            return None
        status = Status(bytes(buffer[:STATUS_LENGTH]))
        del buffer[:STATUS_LENGTH]
        return status
