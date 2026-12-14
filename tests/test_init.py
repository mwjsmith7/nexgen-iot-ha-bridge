import asyncio
import json
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nexgen_iot.api import CannotConnect, InvalidAuth
from custom_components.nexgen_iot.const import (
    CONF_API_URL,
    CONF_TOKEN,
    DEFAULT_API_URL,
    DOMAIN,
)

API = "custom_components.nexgen_iot.api.NexGenApiClient"


def gate(device_id="gate1", **extra):
    device = {
        "deviceId": device_id,
        "name": "Front Gate",
        "isOnline": True,
        "relay1State": "OFF",
        "relay2Enabled": False,
        "doorStatusEnabled": True,
        "doorState": "CLOSED",
        "dhtEnabled": True,
        "lastTemp": 0,
        "lastHumidity": 55.5,
        "pulseSeconds": 7,
    }
    device.update(extra)
    return device


@pytest.fixture
def api():
    """Mock the cloud API; tests change get_devices.return_value as needed."""
    with (
        patch(f"{API}.get_devices", AsyncMock(return_value=[gate()])) as get_devices,
        patch(f"{API}.send_command", AsyncMock(return_value={"ok": True})) as send_command,
        patch(f"{API}.get_account_id", AsyncMock(return_value="uid-1")),
        patch(
            "custom_components.nexgen_iot.coordinator.NexGenCoordinator.start_websocket"
        ),
    ):
        yield type("Api", (), {"get_devices": get_devices, "send_command": send_command})


async def setup(hass, unique_id="uid-1"):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=unique_id,
        data={CONF_API_URL: DEFAULT_API_URL, CONF_TOKEN: "ha_token"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def coordinator(hass, entry):
    return hass.data[DOMAIN][entry.entry_id]


async def test_entities_from_one_devices_request(hass, api):
    await setup(hass)
    assert hass.states.get("switch.front_gate_relay_1").state == "off"
    assert hass.states.get("binary_sensor.front_gate_door").state == "off"
    # 0 °C is a reading, not "unknown".
    assert hass.states.get("sensor.front_gate_temperature").state == "0.0"
    assert hass.states.get("sensor.front_gate_humidity").state == "55.5"
    assert hass.states.get("switch.front_gate_relay_2") is None
    api.get_devices.assert_awaited_once()


async def test_backfills_unique_id(hass, api):
    entry = await setup(hass, unique_id=None)
    assert entry.unique_id == "uid-1"


async def test_live_events_update_state(hass, api):
    entry = await setup(hass)
    coord = coordinator(hass, entry)
    coord._handle_websocket_message(json.dumps(
        {"type": "telemetry", "deviceId": "gate1", "data": {"door1State": "OPEN"}}))
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.front_gate_door").state == "on"

    coord._handle_websocket_message(json.dumps(
        {"type": "availability", "deviceId": "gate1", "status": "offline"}))
    await hass.async_block_till_done()
    assert hass.states.get("switch.front_gate_relay_1").state == "unavailable"


async def test_new_devices_and_relay2_appear_without_restart(hass, api):
    entry = await setup(hass)
    api.get_devices.return_value = [gate(relay2Enabled=True), gate("gate2", name="Back Gate")]
    await coordinator(hass, entry).async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.front_gate_relay_2") is not None
    assert hass.states.get("switch.back_gate_relay_1") is not None


async def test_removed_device_leaves_home_assistant(hass, api):
    entry = await setup(hass)
    api.get_devices.return_value = [gate(), gate("gate2", name="Back Gate")]
    await coordinator(hass, entry).async_refresh()
    await hass.async_block_till_done()

    api.get_devices.return_value = [gate()]
    await coordinator(hass, entry).async_refresh()
    await hass.async_block_till_done()
    registry = dr.async_get(hass)
    assert registry.async_get_device(identifiers={(DOMAIN, "gate2")}) is None
    assert registry.async_get_device(identifiers={(DOMAIN, "gate1")}) is not None
    assert er.async_get(hass).async_get("switch.back_gate_relay_1") is None


async def test_empty_device_list_never_wipes_devices(hass, api):
    entry = await setup(hass)
    api.get_devices.return_value = []
    await coordinator(hass, entry).async_refresh()
    await hass.async_block_till_done()
    assert dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "gate1")}) is not None


async def test_button_uses_device_pulse_length(hass, api):
    await setup(hass)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.front_gate_trigger_1"}, blocking=True)
    api.send_command.assert_awaited_with(
        "gate1", {"command": "relay", "relay": 1, "state": "pulse", "pulse_s": 7})


async def test_command_failure_is_a_clean_error(hass, api):
    await setup(hass)
    api.send_command.side_effect = CannotConnect("timeout")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.front_gate_relay_1"}, blocking=True)


async def test_rejected_token_starts_relink(hass, api):
    entry = await setup(hass)
    api.get_devices.side_effect = InvalidAuth("401")
    await coordinator(hass, entry).async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert any(flow["context"]["source"] == "reauth" for flow in flows)


async def test_unload(hass, api):
    entry = await setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


class FakeWebSocket:
    """A live connection that sends the given messages, then closes."""

    def __init__(self, messages=(), close_code=1006):
        self._messages = list(messages)
        self.close_code = close_code

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._messages:
            raise StopAsyncIteration
        return type("Msg", (), {"type": aiohttp.WSMsgType.TEXT, "data": self._messages.pop(0)})

    async def close(self):
        return None


async def test_websocket_backs_off_until_the_server_confirms_login(hass, api):
    entry = await setup(hass)
    coord = coordinator(hass, entry)
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)
        if len(delays) == 4:
            raise asyncio.CancelledError

    sockets = [FakeWebSocket(), FakeWebSocket(), FakeWebSocket(), FakeWebSocket(
        [json.dumps({"type": "connected", "uid": "uid-1"})])]
    with (
        patch(f"{API}.websocket_connect", AsyncMock(side_effect=sockets)),
        patch("custom_components.nexgen_iot.coordinator.asyncio.sleep", fake_sleep),
        pytest.raises(asyncio.CancelledError),
    ):
        await coord._websocket_loop()
    # Closed before login: 1, 2, 4. Confirmed login resets to 1.
    assert delays == [1, 2, 4, 1]


async def test_websocket_stops_and_relinks_on_rejected_token(hass, api):
    entry = await setup(hass)
    coord = coordinator(hass, entry)
    api.get_devices.side_effect = InvalidAuth("401")
    connect = AsyncMock(return_value=FakeWebSocket(close_code=1008))
    with patch(f"{API}.websocket_connect", connect):
        await coord._websocket_loop()  # returns instead of reconnecting
    await hass.async_block_till_done()
    assert connect.await_count == 1
    flows = hass.config_entries.flow.async_progress()
    assert any(flow["context"]["source"] == "reauth" for flow in flows)


async def test_websocket_keeps_retrying_when_token_is_still_valid(hass, api):
    entry = await setup(hass)
    coord = coordinator(hass, entry)
    connect = AsyncMock(return_value=FakeWebSocket(close_code=1008))
    with (
        patch(f"{API}.websocket_connect", connect),
        patch(
            "custom_components.nexgen_iot.coordinator.asyncio.sleep",
            AsyncMock(side_effect=[None, asyncio.CancelledError]),
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await coord._websocket_loop()
    assert connect.await_count == 2
    assert not hass.config_entries.flow.async_progress()
