"""Polls the cooker over the LAN."""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    ACTIVE_INTERVAL,
    DOMAIN,
    FOLLOW_UP_SECONDS,
    IDLE_INTERVAL,
    KEEP_LAST_READING,
    OFFLINE_INTERVAL,
    PROPERTIES,
    STATUS_ADJUSTABLE,
    STATUS_OFF,
    WORK_STATUS,
    WORK_STATUS_TO_STATUS,
)
from .miio import MiioDevice, MiioError

_LOGGER = logging.getLogger(__name__)

type TokitConfigEntry = ConfigEntry[TokitCoordinator]


def _status(work_status: int, reported: int | None) -> int | None:
    """The status to show, from 3.3 work-status and what 2.1 reported. None when neither can be relied on."""
    if work_status in WORK_STATUS_TO_STATUS:
        return WORK_STATUS_TO_STATUS[work_status]
    # 2.1 can stick at off. That will do beside error, stopping and the rest, since none of them is a cook, but a
    # number without a name could be one.
    if reported == STATUS_OFF and work_status not in WORK_STATUS:
        return None
    return reported


class TokitCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    config_entry: TokitConfigEntry

    def __init__(self, hass: HomeAssistant, entry: TokitConfigEntry, device: MiioDevice, info: dict[str, Any]) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=IDLE_INTERVAL)
        self.device = device
        self.info = info
        self._cancel_follow_up: CALLBACK_TYPE | None = None
        self._last_answer: float | None = None  # time.monotonic() of the last read that worked
        # last_update_success stays true through a missed read or two, so this says how the last one really went.
        self.last_read_failed = False

    @property
    def seconds_since_last_answer(self) -> float | None:
        """How old the reading is."""
        return None if self._last_answer is None else time.monotonic() - self._last_answer

    def _read(self) -> dict[str, Any]:
        values = self.device.get_properties(list(PROPERTIES.values()))
        data = {key: values.get(pair) for key, pair in PROPERTIES.items()}
        if data["work_status"] is None:
            # 2.1 can't stand in for it: it can sit at off through a whole cook. So this read has failed.
            raise MiioError("the cooker didn't say what it's doing")
        # 2.1 as the cooker reported it, kept for diagnostics. See WORK_STATUS_TO_STATUS for why.
        data["status_reported"] = data["status"]
        data["status"] = _status(data["work_status"], data["status"])
        return data

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.hass.async_add_executor_job(self._read)
        except MiioError as err:
            self.last_read_failed = True
            quiet = self.seconds_since_last_answer
            if self.data is not None and quiet is not None and quiet < KEEP_LAST_READING.total_seconds():
                _LOGGER.debug("No answer from the cooker (%s), keeping the last reading for now", err)
                return self.data
            self.update_interval = OFFLINE_INTERVAL
            raise UpdateFailed(str(err)) from err
        self.last_read_failed = False
        self._last_answer = time.monotonic()
        # Read faster while it's cooking or paused, so temperature, power and the timer stay current.
        self.update_interval = ACTIVE_INTERVAL if data["status"] in STATUS_ADJUSTABLE else IDLE_INTERVAL
        return data

    async def async_action(self, action: tuple[int, int], inputs: list[tuple[int, Any]] | None = None) -> None:
        try:
            await self.hass.async_add_executor_job(self.device.action, action[0], action[1], inputs or [])
        except MiioError as err:
            raise HomeAssistantError(f"The cooker didn't accept that: {err}") from err
        await self._read_now_and_again_soon()

    async def async_set_property(self, prop: tuple[int, int], value: Any) -> None:
        try:
            await self.hass.async_add_executor_job(self.device.set_property, prop[0], prop[1], value)
        except MiioError as err:
            raise HomeAssistantError(f"The cooker didn't accept that: {err}") from err
        await self._read_now_and_again_soon()

    async def _read_now_and_again_soon(self) -> None:
        # Not async_request_refresh: its debouncer skips the read for a second command within
        # ten seconds of the first, so pause then resume would show "paused" until the follow-up.
        await self.async_refresh()
        if self._cancel_follow_up:
            self._cancel_follow_up()
        self._cancel_follow_up = async_call_later(self.hass, FOLLOW_UP_SECONDS, self._follow_up)

    async def _follow_up(self, _now: datetime) -> None:
        self._cancel_follow_up = None
        await self.async_refresh()

    async def async_shutdown(self) -> None:
        if self._cancel_follow_up:
            self._cancel_follow_up()
            self._cancel_follow_up = None
        await super().async_shutdown()
