from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import NexGenCoordinator
from .entity import NexGenEntity, async_setup_device_entities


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
        lambda coord, device_id, device: (
            [NexGenDoorSensor(coord, device_id)] if device.get("doorStatusEnabled") else []
        ),
    )


class NexGenDoorSensor(NexGenEntity, BinarySensorEntity):
    """Door/gate open-closed sensor."""

    _attr_device_class = BinarySensorDeviceClass.DOOR

    def __init__(self, coordinator: NexGenCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_door"

    @property
    def name(self) -> str:
        return f"{self._device_data.get('name', 'NexGen')} Door"

    @property
    def is_on(self) -> bool | None:
        state = str(self._device_data.get("doorState") or "").upper()
        if state == "OPEN":
            return True
        if state == "CLOSED":
            return False
        return None
