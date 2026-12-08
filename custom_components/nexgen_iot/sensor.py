from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONCENTRATION_PARTS_PER_MILLION,
    PERCENTAGE,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import NexGenCoordinator
from .entity import NexGenEntity, async_setup_device_entities, first_value


def _number(value) -> float | None:
    """A reading as a float; None for missing or unparseable values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _build(coordinator: NexGenCoordinator, device_id: str, device: dict) -> list[SensorEntity]:
    entities: list[SensorEntity] = []
    if device.get("dhtEnabled"):
        entities.append(NexGenTemperatureSensor(coordinator, device_id))
        entities.append(NexGenHumiditySensor(coordinator, device_id))
    if device.get("aqEnabled") or device.get("airQualityEnabled"):
        entities.append(NexGenAQISensor(coordinator, device_id))
        entities.append(NexGenCO2Sensor(coordinator, device_id))
    return entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: NexGenCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_setup_device_entities(coordinator, entry, async_add_entities, _build)


class _NexGenSensor(NexGenEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _suffix = ""
    _label = ""
    _keys: tuple[str, ...] = ()

    def __init__(self, coordinator: NexGenCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_{self._suffix}"

    @property
    def name(self) -> str:
        return f"{self._device_data.get('name', 'NexGen')} {self._label}"

    @property
    def native_value(self) -> float | None:
        return _number(first_value(self._device_data, *self._keys))


class NexGenTemperatureSensor(_NexGenSensor):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _suffix = "temperature"
    _label = "Temperature"
    _keys = ("temp", "lastTemp")


class NexGenHumiditySensor(_NexGenSensor):
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_native_unit_of_measurement = PERCENTAGE
    _suffix = "humidity"
    _label = "Humidity"
    _keys = ("humidity", "lastHumidity")


class NexGenAQISensor(_NexGenSensor):
    _attr_device_class = SensorDeviceClass.AQI
    _suffix = "aqi"
    _label = "Air Quality"
    _keys = ("aqi", "airQuality")


class NexGenCO2Sensor(_NexGenSensor):
    _attr_device_class = SensorDeviceClass.CO2
    _attr_native_unit_of_measurement = CONCENTRATION_PARTS_PER_MILLION
    _suffix = "co2"
    _label = "CO\u2082"
    _keys = ("co2", "co2_ppm", "carbonDioxide")
