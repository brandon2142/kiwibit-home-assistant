"""Kiwibit integration."""
from datetime import timedelta
import asyncio
from contextlib import suppress

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ApiError, AuthError, Device, KiwibitClient
from .const import CONF_DEVICE_ID, DOMAIN, UPDATE_INTERVAL
from .live import register_commands, stop_entry_sessions
from .recordings_probe import register_commands as register_recordings_probe
from .recordings import register_commands as register_recordings, clear_entry, prepare_background
from .media_relay import register as register_media_relay, KEY as RELAY_KEY
from .frontend_assets import register_frontend

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    register_commands(hass)
    register_recordings_probe(hass)
    register_media_relay(hass)
    register_recordings(hass)
    await register_frontend(hass)
    return True


class KiwibitCoordinator(DataUpdateCoordinator[dict[str, Device]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, session: aiohttp.ClientSession):
        import logging
        super().__init__(
            hass, logging.getLogger(__name__), config_entry=entry,
            name=DOMAIN, update_interval=timedelta(seconds=UPDATE_INTERVAL),
        )
        self.session = session
        self.client = KiwibitClient(
            session, entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD], entry.data[CONF_DEVICE_ID]
        )

    async def _async_update_data(self):
        try:
            return await self.client.devices()
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from None
        except ApiError as err:
            raise UpdateFailed(str(err)) from None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # A dedicated cookie jar keeps each account isolated.
    session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar())
    coordinator = KiwibitCoordinator(hass, entry, session)
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await session.close()
        raise
    coordinator.recording_task=entry.async_create_background_task(
        hass,prepare_background(hass,entry.entry_id,coordinator),"kiwibit_recording_prepare")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        task=getattr(entry.runtime_data,"recording_task",None)
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await stop_entry_sessions(hass, entry.entry_id)
        clear_entry(hass, entry.entry_id)
        hass.data[RELAY_KEY].clear_entry(entry.entry_id)
        await entry.runtime_data.session.close()
        return True
    return False
