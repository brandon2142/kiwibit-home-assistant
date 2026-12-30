"""Local UI configuration for the secondary Kiwibit account."""
import hashlib
from uuid import uuid4

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers import selector

from .api import ApiError, AuthError, KiwibitClient
from .const import CONF_DEVICE_ID, DOMAIN


def form_schema(email=""):
    return vol.Schema({
        vol.Required(CONF_EMAIL, default=email): selector.TextSelector(),
        vol.Required(CONF_PASSWORD): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    })


class KiwibitConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _validate(self, email, password, device_id):
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar()) as session:
            return await KiwibitClient(session, email, password, device_id).devices()

    async def async_step_user(self, user_input=None):
        errors = {}
        email = ""
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            password = user_input[CONF_PASSWORD]
            client_id = str(uuid4()).upper()
            await self.async_set_unique_id(hashlib.sha256(email.lower().encode()).hexdigest())
            self._abort_if_unique_id_configured()
            try:
                devices = await self._validate(email, password, client_id)
            except AuthError:
                errors["base"] = "invalid_auth"
            except ApiError:
                errors["base"] = "cannot_connect"
            else:
                if not devices:
                    errors["base"] = "no_devices"
                else:
                    return self.async_create_entry(title="Kiwibit", data={
                        CONF_EMAIL: email, CONF_PASSWORD: password, CONF_DEVICE_ID: client_id,
                    })
        return self.async_show_form(step_id="user", data_schema=form_schema(email), errors=errors)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            if email.lower() != entry.data[CONF_EMAIL].lower():
                errors["base"] = "wrong_account"
            else:
                try:
                    devices = await self._validate(
                        email, user_input[CONF_PASSWORD], entry.data[CONF_DEVICE_ID]
                    )
                except AuthError:
                    errors["base"] = "invalid_auth"
                except ApiError:
                    errors["base"] = "cannot_connect"
                else:
                    if not devices:
                        errors["base"] = "no_devices"
                    else:
                        return self.async_update_reload_and_abort(
                            entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                        )
        return self.async_show_form(step_id="reauth_confirm",
                                    data_schema=form_schema(entry.data[CONF_EMAIL]), errors=errors)
