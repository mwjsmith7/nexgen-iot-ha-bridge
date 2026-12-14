from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from datetime import timedelta

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CannotConnect, InvalidAuth, NexGenApiClient
from .const import DOMAIN, LIVE_UPDATE_INTERVAL_SECONDS, UPDATE_INTERVAL_SECONDS

_LOGGER = logging.getLogger(__name__)

# /devices names some fields differently from the live events and /state.
_DEVICE_FIELD_ALIASES = {"lastTemp": "temp", "lastHumidity": "humidity"}

# Live event field names -> coordinator data keys.
_EVENT_FIELD_ALIASES = {
    "door1State": "doorState",
    "relay1": "relay1State",
    "relay2": "relay2State",
    "tempC": "temp",
    "temperature": "temp",
}

# Live events that change which devices this account can see.
_MEMBERSHIP_EVENTS = {"device_removed", "device_shared"}


class NexGenCoordinator(DataUpdateCoordinator[dict[str, dict]]):
    """Keeps every device's state, from live events plus a periodic refresh."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: NexGenApiClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="NexGen IoT",
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
        )
        self.entry = entry
        self.client = client
        self._websocket_task: asyncio.Task | None = None

    # ── Commands ───────────────────────────────────────────────────────────

    async def async_send_command(self, device_id: str, payload: dict) -> None:
        """Send a device command, reporting failures the way HA expects."""
        try:
            await self.client.send_command(device_id, payload)
        except InvalidAuth as err:
            self.entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                "NexGen IoT rejected the link; re-link the integration"
            ) from err
        except CannotConnect as err:
            raise HomeAssistantError(f"Could not reach NexGen IoT: {err}") from err

    # ── Live updates ───────────────────────────────────────────────────────

    def start_websocket(self) -> None:
        """Start receiving live state updates from the backend."""
        if self._websocket_task is None or self._websocket_task.done():
            self._websocket_task = self.entry.async_create_background_task(
                self.hass, self._websocket_loop(), "NexGen IoT WebSocket"
            )

    async def async_shutdown(self) -> None:
        """Stop the live update task and the periodic refresh."""
        if self._websocket_task is not None:
            self._websocket_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._websocket_task
            self._websocket_task = None
        await super().async_shutdown()

    def _set_live(self, live: bool) -> None:
        """Refresh rarely while live events flow, often while they don't."""
        seconds = LIVE_UPDATE_INTERVAL_SECONDS if live else UPDATE_INTERVAL_SECONDS
        self.update_interval = timedelta(seconds=seconds)

    async def _websocket_loop(self) -> None:
        """Maintain the backend connection, reconnecting with bounded backoff."""
        retry_delay = 1
        while True:
            try:
                websocket = await self.client.websocket_connect()
                try:
                    async for message in websocket:
                        if message.type != aiohttp.WSMsgType.TEXT:
                            if message.type in (
                                aiohttp.WSMsgType.CLOSE,
                                aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR,
                            ):
                                break
                            continue
                        if self._is_connected_message(message.data):
                            # Authenticated. Catch up on anything missed while
                            # disconnected, then rely on live events.
                            retry_delay = 1
                            self._set_live(True)
                            _LOGGER.debug("NexGen IoT live updates connected")
                            await self.async_request_refresh()
                            continue
                        self._handle_websocket_message(message.data)
                finally:
                    self._set_live(False)
                    await websocket.close()
                if websocket.close_code == 1008 and await self._token_rejected():
                    # The link was revoked or expired: stop reconnecting and
                    # ask the user to link again. Reloading the entry after
                    # the re-link starts a fresh loop.
                    _LOGGER.warning("NexGen IoT rejected the link; live updates stopped")
                    self.entry.async_start_reauth(self.hass)
                    return
            except asyncio.CancelledError:
                raise
            except (CannotConnect, aiohttp.ClientError, OSError, ValueError) as err:
                _LOGGER.debug("NexGen IoT live updates unavailable: %s", err)

            _LOGGER.debug("NexGen IoT live updates reconnecting in %s s", retry_delay)
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 60)

    async def _token_rejected(self) -> bool:
        """Check over REST whether a WebSocket policy close means a bad token.

        The backend also closes with 1008 when it cannot verify a token for a
        moment, so only a 401 from the API counts as a rejected link.
        """
        try:
            await self.client.get_devices()
        except InvalidAuth:
            return True
        except CannotConnect:
            return False
        return False

    @staticmethod
    def _is_connected_message(raw_message: str) -> bool:
        try:
            return json.loads(raw_message).get("type") == "connected"
        except (TypeError, ValueError, AttributeError):
            return False

    def _handle_websocket_message(self, raw_message: str) -> None:
        """Merge a live backend event into coordinator data."""
        try:
            message = json.loads(raw_message)
        except (TypeError, ValueError):
            _LOGGER.debug("Ignoring invalid NexGen IoT WebSocket message")
            return
        if not isinstance(message, dict):
            return

        message_type = message.get("type")
        if message_type in _MEMBERSHIP_EVENTS:
            self.hass.async_create_task(self.async_request_refresh())
            return

        device_id = message.get("deviceId")
        if not self.data or not device_id or device_id not in self.data:
            return

        updates: dict = {}
        if message_type == "availability":
            updates["isOnline"] = message.get("status") == "online"
        elif message_type == "telemetry":
            event_data = message.get("data")
            if not isinstance(event_data, dict):
                return
            updates.update(event_data)
            for source, target in _EVENT_FIELD_ALIASES.items():
                if source in event_data:
                    updates[target] = event_data[source]
            updates["isOnline"] = True
        else:
            return

        new_data = dict(self.data)
        new_data[device_id] = {**new_data[device_id], **updates}
        self.async_set_updated_data(new_data)

    # ── Periodic refresh ───────────────────────────────────────────────────

    async def _async_update_data(self) -> dict[str, dict]:
        try:
            devices = await self.client.get_devices()
        except InvalidAuth as err:
            # Starts Home Assistant's re-link (reauth) flow.
            raise ConfigEntryAuthFailed(f"Authentication failed: {err}") from err
        except CannotConnect as err:
            raise UpdateFailed(f"Cannot reach NexGen IoT API: {err}") from err

        # /devices already carries each device's state, so one request
        # refreshes everything.
        data: dict[str, dict] = {}
        for device in devices:
            device_id = device.get("deviceId")
            if not device_id:
                continue
            entry = dict(device)
            for source, target in _DEVICE_FIELD_ALIASES.items():
                if source in device:
                    entry[target] = device[source]
            data[device_id] = entry

        self._remove_stale_devices(data)
        return data

    def _remove_stale_devices(self, data: dict[str, dict]) -> None:
        """Drop devices that were removed from, or unshared with, the account."""
        if not data:
            # An empty list is more likely a backend hiccup than every device
            # being removed at once; never wipe the user's devices on it.
            return
        registry = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(registry, self.entry.entry_id):
            device_ids = {
                identifier for domain, identifier in device.identifiers if domain == DOMAIN
            }
            if device_ids and not device_ids & data.keys():
                registry.async_update_device(
                    device.id, remove_config_entry_id=self.entry.entry_id
                )
