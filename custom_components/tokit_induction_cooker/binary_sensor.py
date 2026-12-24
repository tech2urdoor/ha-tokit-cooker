"""Binary sensors: heating, and whether the cooker reports a fault."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import STATUS, STATUS_HEATING
from .coordinator import TokitConfigEntry
from .entity import TokitEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: TokitConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([
        TokitHeating(entry.runtime_data, "heating"), TokitProblem(entry.runtime_data, "problem"),
        TokitConnected(entry.runtime_data, "connected"),
    ])


class TokitHeating(TokitEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    @property
    def is_on(self) -> bool | None:
        status = self.coordinator.data.get("status")
        return status in STATUS_HEATING if status in STATUS else None


class TokitProblem(TokitEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        # A fault that couldn't be read isn't the same as no fault.
        fault = self.coordinator.data.get("fault")
        return None if fault is None else bool(fault)


class TokitConnected(TokitEntity, BinarySensorEntity):
    """Whether the cooker answers on the network. Off, not unavailable, while it's unplugged."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success
