from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import NexGenCoordinator
from .entity import NexGenEntity, async_setup_device_entities, relay_count

DEFAULT_PULSE_SECONDS = 3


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
            NexGenTriggerButton(coord, device_id, index)
            for index in range(1, relay_count(device) + 1)
        ],
    )


class NexGenTriggerButton(NexGenEntity, ButtonEntity):
    """Momentary pulse on one relay channel, for the device's pulse length."""

    def __init__(self, coordinator: NexGenCoordinator, device_id: str, relay_index: int) -> None:
        super().__init__(coordinator, device_id)
        self._relay_index = relay_index
        self._attr_unique_id = f"{device_id}_relay_{relay_index}_trigger"

    @property
    def name(self) -> str:
        return f"{self._device_data.get('name', 'NexGen')} Trigger {self._relay_index}"

    @property
    def _pulse_seconds(self) -> int:
        try:
            seconds = int(self._device_data.get("pulseSeconds") or DEFAULT_PULSE_SECONDS)
        except (TypeError, ValueError):
            seconds = DEFAULT_PULSE_SECONDS
        return max(1, min(10, seconds))

    async def async_press(self) -> None:
        await self.coordinator.async_send_command(
            self._device_id,
            {
                "command": "relay",
                "relay": self._relay_index,
                "state": "pulse",
                "pulse_s": self._pulse_seconds,
            },
        )
