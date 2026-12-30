"""Read-only Kiwibit binary sensors."""
from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorEntityDescription, BinarySensorDeviceClass
from homeassistant.const import EntityCategory
from .entity import KiwibitEntity

DESCRIPTIONS = (
    BinarySensorEntityDescription(key="online", translation_key="online", device_class=BinarySensorDeviceClass.CONNECTIVITY),
    BinarySensorEntityDescription(key="charging", translation_key="charging", device_class=BinarySensorDeviceClass.BATTERY_CHARGING),
    BinarySensorEntityDescription(key="awake", translation_key="awake", icon="mdi:sleep-off", entity_category=EntityCategory.DIAGNOSTIC),
    BinarySensorEntityDescription(key="can_watch_live", translation_key="can_watch_live", icon="mdi:video", entity_category=EntityCategory.DIAGNOSTIC),
)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    seen = set()

    def add_new():
        new = set(coordinator.data) - seen
        seen.update(new)
        async_add_entities([KiwibitBinarySensor(coordinator, serial, desc) for serial in new for desc in DESCRIPTIONS])

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class KiwibitBinarySensor(KiwibitEntity, BinarySensorEntity):
    @property
    def is_on(self):
        return getattr(self.device, self.entity_description.key, None)
