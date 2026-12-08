from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import aiohttp_client

from .api import CannotConnect, InvalidAuth, NexGenApiClient
from .const import CONF_API_URL, CONF_TOKEN, DOMAIN
from .coordinator import NexGenCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["switch", "button", "binary_sensor", "sensor"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = NexGenApiClient(
        api_url=entry.data[CONF_API_URL],
        session=aiohttp_client.async_get_clientsession(hass),
        token=entry.data[CONF_TOKEN],
    )
    coordinator = NexGenCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    if entry.unique_id is None:
        await _async_backfill_unique_id(hass, entry, client)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.start_websocket()
    return True


async def _async_backfill_unique_id(
    hass: HomeAssistant, entry: ConfigEntry, client: NexGenApiClient
) -> None:
    """Give entries created before 1.2.0 their account id as unique id."""
    try:
        account_id = await client.get_account_id()
    except InvalidAuth as err:
        raise ConfigEntryAuthFailed from err
    except CannotConnect as err:
        _LOGGER.debug("Could not read NexGen account id yet: %s", err)
        return

    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id != entry.entry_id and other.unique_id == account_id:
            _LOGGER.warning(
                "NexGen IoT account is configured more than once; "
                "remove the duplicate entry to avoid duplicate entities"
            )
            return
    hass.config_entries.async_update_entry(entry, unique_id=account_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: NexGenCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_shutdown()
    return unload_ok
