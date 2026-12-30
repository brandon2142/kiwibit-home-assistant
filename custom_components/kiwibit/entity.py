"""Common Kiwibit device entity."""
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN


class KiwibitEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, serial, description):
        super().__init__(coordinator)
        self.serial = serial
        self.entity_description = description
        self._attr_unique_id = f"{serial}_{description.key}"
        device = coordinator.data[serial]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            name=device.name, manufacturer="Kiwibit",
            model=device.model, model_id=device.model_id, sw_version=device.firmware,
        )

    @property
    def available(self):
        return super().available and self.serial in self.coordinator.data

    @property
    def device(self):
        return self.coordinator.data.get(self.serial)
