from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later

from .const import (
    CONF_CONTROLLER_ADDRESS,
    CONF_KINDS,
    CONF_PORTS,
    DOMAIN,
    ISSUE_REFUSED,
    KIND_FAN,
    RETRY_SECONDS,
)
from .messages import Climate, PortReport
from .server import Server
from .session import DEFAULT_TIMING, Session, SessionError, Timing

_LOGGER = logging.getLogger(__name__)


def ports_of(entry: ConfigEntry) -> dict[int, str]:
    raw = entry.options.get(CONF_PORTS, entry.data[CONF_PORTS])
    return {
        int(number): name for number, name in sorted(raw.items(), key=lambda item: int(item[0]))
    }


def kinds_of(entry: ConfigEntry) -> dict[int, str]:
    """The kind of each managed port. A port with none stored is a fan."""
    raw = entry.options.get(CONF_KINDS, entry.data.get(CONF_KINDS, {}))
    return {port: raw.get(str(port), KIND_FAN) for port in ports_of(entry)}


class Hub:
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        timing: Timing = DEFAULT_TIMING,
    ) -> None:
        self.hass = hass
        self.ports = ports_of(entry)
        self.kinds = kinds_of(entry)
        self.connected = False
        self.controller_device_id: str | None = None
        self.reports: dict[int, PortReport] = {}
        self.last_level: dict[int, int] = {}
        self._listeners: list[Callable[[], None]] = []
        self._cancel_retry: CALLBACK_TYPE | None = None
        self._listening = False
        self._entry = entry
        self._server = Server(
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
            self.ports,
            timing,
            on_report=self._on_report,
            on_connected=self._on_connected,
            on_disconnected=self._on_disconnected,
            on_climate=self._notify,
            controller=entry.data.get(CONF_CONTROLLER_ADDRESS),
            on_refused=self._on_refused,
        )

    @property
    def port(self) -> int:
        return self._server.port

    @property
    def listening(self) -> bool:
        return self._listening

    @property
    def climate(self) -> Climate | None:
        session = self._server.session
        return None if session is None else session.climate

    async def async_start(self) -> None:
        await self._listen()

    async def async_stop(self) -> None:
        if self._cancel_retry is not None:
            self._cancel_retry()
            self._cancel_retry = None
        await self._server.stop()
        self._listening = False
        self.connected = False
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_REFUSED)

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    async def async_set_level(self, port: int, level: int) -> None:
        session = self._server.session
        if not self.connected or session is None:
            raise HomeAssistantError("The controller is not connected")
        try:
            await session.set_port(port, level)
        except SessionError as error:
            raise HomeAssistantError(f"The controller did not take the command: {error}") from error

    async def _listen(self) -> None:
        self._cancel_retry = None
        try:
            await self._server.start()
        except OSError as error:
            _LOGGER.warning("Cannot listen for the controller yet (%s), trying again", error)
            self._cancel_retry = async_call_later(self.hass, RETRY_SECONDS, self._retry)
            return
        self._listening = True

    async def _retry(self, now: datetime) -> None:
        await self._listen()

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def _on_report(self, port: int, report: PortReport) -> None:
        self.reports[port] = report
        if report.level > 0:
            self.last_level[port] = report.level
        self._notify()

    def _on_connected(self, session: Session) -> None:
        self.connected = True
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_REFUSED)
        self.hass.config_entries.async_update_entry(
            self._entry,
            data={**self._entry.data, CONF_CONTROLLER_ADDRESS: self._server.controller},
        )
        self._notify()

    def _on_refused(self, address: str) -> None:
        if self.connected:
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_REFUSED,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_REFUSED,
            translation_placeholders={"refused": address, "stored": self._server.controller},
        )

    def _on_disconnected(self) -> None:
        self.connected = False
        self._notify()
