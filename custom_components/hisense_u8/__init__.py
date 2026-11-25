"""Hisense U8 TV integration for Home Assistant."""
from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall

from .const import DOMAIN, SERVICE_NOTIFY
from .coordinator import HisenseU8Coordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SELECT, Platform.SENSOR]

_NOTIFY_SCHEMA = vol.Schema(
    {
        vol.Required("message"): str,
        vol.Optional("title", default="Home Assistant"): str,
        vol.Optional("duration", default=5): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=30)
        ),
        vol.Optional("position", default=0): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=4)
        ),
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Hisense U8 from a config entry."""
    coordinator = HisenseU8Coordinator(hass, entry)

    # Perform the first refresh.  Raises ConfigEntryNotReady if the TV is
    # unreachable, which causes HA to retry setup automatically.
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Register the hisense_u8.notify service.
    async def _handle_notify(call: ServiceCall) -> None:
        message: str = call.data["message"]
        title: str = call.data.get("title", "Home Assistant")
        duration: int = call.data.get("duration", 5)
        position: int = call.data.get("position", 0)
        await coordinator.async_notify(title, message, duration, position)

    hass.services.async_register(
        DOMAIN, SERVICE_NOTIFY, _handle_notify, schema=_NOTIFY_SCHEMA
    )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: HisenseU8Coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_close()

        # Remove the notify service if no more entries remain.
        if not hass.data.get(DOMAIN):
            hass.services.async_remove(DOMAIN, SERVICE_NOTIFY)

    return unload_ok
