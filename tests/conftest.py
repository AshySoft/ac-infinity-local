from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime

import pytest

from custom_components.ac_infinity_local.messages import PortReport
from custom_components.ac_infinity_local.server import Server
from custom_components.ac_infinity_local.session import Session, Timing

from .simulator import Controller

FIXED_TIME = datetime(2026, 12, 16, 4, 25, 52)
FAST = Timing(
    reply_timeout=0.4,
    setup_gap=0.0,
    keepalive_interval=0.05,
    silence_limit=2.0,
    read_delay=0.01,
    on_gap=0.02,
    off_gap=0.01,
)


@pytest.fixture(autouse=True)
def allow_sockets(socket_enabled: None) -> None:
    return None


class Harness:
    def __init__(self, timing: Timing = FAST, ports: tuple[int, ...] = (1, 2)) -> None:
        self.reports: list[tuple[int, PortReport]] = []
        self.connected: list[Session] = []
        self.disconnected = 0
        self.connected_event = asyncio.Event()
        self.disconnected_event = asyncio.Event()
        self.server = Server(
            "127.0.0.1",
            0,
            ports,
            timing,
            clock=lambda: FIXED_TIME,
            on_report=lambda port, report: self.reports.append((port, report)),
            on_connected=self._connected,
            on_disconnected=self._disconnected,
        )

    def _connected(self, session: Session) -> None:
        self.connected.append(session)
        self.connected_event.set()

    def _disconnected(self) -> None:
        self.disconnected += 1
        self.disconnected_event.set()

    async def attach(self, controller: Controller) -> Session:
        self.connected_event.clear()
        await controller.connect("127.0.0.1", self.server.port)
        async with asyncio.timeout(3):
            await self.connected_event.wait()
        assert self.server.session is not None
        return self.server.session


@pytest.fixture
async def harness() -> AsyncIterator[Harness]:
    harness = Harness()
    await harness.server.start()
    yield harness
    await harness.server.stop()
