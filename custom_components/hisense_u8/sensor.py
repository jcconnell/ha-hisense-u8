"""Sensor entities for the Hisense U8 TV integration."""
from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONTENT_TYPE_AUTO,
    CONTENT_TYPE_DV,
    CONTENT_TYPE_HDR,
    CONTENT_TYPE_SDR,
    DOMAIN,
)
from .coordinator import HisenseU8Coordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up content type sensor."""
    coordinator: HisenseU8Coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([HisenseU8ContentTypeSensor(coordinator, entry)])


class HisenseU8ContentTypeSensor(CoordinatorEntity[HisenseU8Coordinator], SensorEntity):
    """Sensor reporting the detected or overridden content type.

    Returns one of: SDR, HDR, Dolby Vision.

    When the content type override is *Auto*, the value is derived from
    ``mIsHdrLayerPresent`` reported by ``dumpsys display``.  This flag
    becomes ``true`` when any HDR layer (HDR10, HLG, HDR10+, or Dolby
    Vision) is composited on the display.  Distinguishing Dolby Vision
    from other HDR formats is not possible from ADB shell without
    privileged Ocean IPC access, so that distinction is left to the manual
    override on the content type select entity.
    """

    _attr_has_entity_name = True
    _attr_name = "Content Type"
    _attr_icon = "mdi:television-ambient-light"

    def __init__(self, coordinator: HisenseU8Coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_content_type_sensor"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Hisense",
            model="U8 Series",
            sw_version="Android 12",
        )

    @property
    def native_value(self) -> str | None:
        """Return the active content type (SDR / HDR / Dolby Vision)."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get("effective_content_type")
