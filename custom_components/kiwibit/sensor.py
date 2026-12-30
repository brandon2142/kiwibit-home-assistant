"""Read-only Kiwibit sensors."""
from homeassistant.components.sensor import SensorEntity, SensorEntityDescription, SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory
from .entity import KiwibitEntity

DESCRIPTIONS = (
    SensorEntityDescription(key="battery", translation_key="battery", device_class=SensorDeviceClass.BATTERY,
                            native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="signal", translation_key="signal", device_class=SensorDeviceClass.SIGNAL_STRENGTH,
                            native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
                            state_class=SensorStateClass.MEASUREMENT, entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="stream_protocol", translation_key="stream_protocol", entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="codec", translation_key="codec", entity_category=EntityCategory.DIAGNOSTIC),
)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    seen = set()

    def add_new():
        new = set(coordinator.data) - seen
        seen.update(new)
        async_add_entities([KiwibitSensor(coordinator, serial, desc) for serial in new for desc in DESCRIPTIONS])

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class KiwibitSensor(KiwibitEntity, SensorEntity):
    @property
    def native_value(self):
        return getattr(self.device, self.entity_description.key, None)
