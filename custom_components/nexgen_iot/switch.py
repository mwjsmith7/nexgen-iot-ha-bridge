from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import NexGenCoordinator
from .entity import NexGenEntity, async_setup_device_entities, relay_count


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: NexGenCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_setup_device_entities(
        coordinator,
        entry,
        async_add_entities,
        lambda coord, device_id, device: [
            NexGenRelaySwitch(coord, device_id, index)
            for index in range(1, relay_count(device) + 1)
        ],
    )


class NexGenRelaySwitch(NexGenEntity, SwitchEntity):
    """Represents one relay channel on a NexGen device (1-indexed to match API)."""

    def __init__(
        self, coordinator: NexGenCoordinator, device_id: str, relay_index: int
    ) -> None:
        super().__init__(coordinator, device_id)
        self._relay_index = relay_index  # 1-based
        self._attr_unique_id = f"{device_id}_relay_{relay_index}"

    @property
    def name(self) -> str:
        label = self._device_data.get(f"relay{self._relay_index}Label")
        if label:
            return label
        return f"{self._device_data.get('name', 'NexGen')} Relay {self._relay_index}"

    @property
    def is_on(self) -> bool:
        state_key = f"relay{self._relay_index}State"
        return str(self._device_data.get(state_key) or "").upper() == "ON"

    async def _async_set(self, state: str) -> None:
        await self.coordinator.async_send_command(
            self._device_id,
            {"command": "relay", "relay": self._relay_index, "state": state},
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set("on")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set("off")
