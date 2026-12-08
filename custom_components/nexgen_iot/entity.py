from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import NexGenCoordinator


def relay_count(device: dict) -> int:
    """Number of relays a device exposes (relay 2 only when enabled)."""
    explicit = device.get("relayCount") or device.get("relay_count")
    if explicit is not None:
        try:
            return max(1, min(2, int(explicit)))
        except (TypeError, ValueError):
            pass
    return 2 if device.get("relay2Enabled") else 1


def first_value(data: dict, *keys: str):
    """The first of `keys` present with a non-None value (0 counts)."""
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return None


def async_setup_device_entities(
    coordinator: NexGenCoordinator,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    build: Callable[[NexGenCoordinator, str, dict], Iterable[Entity]],
) -> None:
    """Add entities now, and again whenever a refresh brings new ones.

    `build` returns the entities a device should have; any whose unique ID
    is new (a newly added or shared device, or relay 2 being enabled) are
    added without restarting Home Assistant.
    """
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new: list[Entity] = []
        for device_id, device in (coordinator.data or {}).items():
            for entity in build(coordinator, device_id, device):
                if entity.unique_id and entity.unique_id not in known:
                    known.add(entity.unique_id)
                    new.append(entity)
        if new:
            async_add_entities(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class NexGenEntity(CoordinatorEntity[NexGenCoordinator]):
    """Base entity for all NexGen IoT entities."""

    def __init__(self, coordinator: NexGenCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id

    @property
    def _device_data(self) -> dict:
        return (self.coordinator.data or {}).get(self._device_id, {})

    @property
    def available(self) -> bool:
        data = (self.coordinator.data or {}).get(self._device_id)
        return (
            self.coordinator.last_update_success
            and data is not None
            and bool(data.get("isOnline", True))
        )

    @property
    def device_info(self) -> DeviceInfo:
        data = self._device_data
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=data.get("name") or f"NexGen {self._device_id}",
            manufacturer="NexGen IoT",
            model=data.get("deviceType") or "Smart Device",
            sw_version=data.get("firmwareVersion"),
        )
