from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    CannotConnect,
    InvalidApiUrl,
    InvalidAuth,
    LinkCodeExpired,
    NexGenApiClient,
    NotYetApproved,
    TooManyAttempts,
)
from .const import CONF_API_URL, CONF_TOKEN, DEFAULT_API_URL, DEFAULT_LINK_URL, DOMAIN

STEP_USER_SCHEMA = vol.Schema(
    {vol.Optional(CONF_API_URL, default=DEFAULT_API_URL): str}
)


class NexGenConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._client: NexGenApiClient | None = None
        self._link_code: str | None = None
        self._reauth_entry: config_entries.ConfigEntry | None = None

    def _make_client(self, api_url: str) -> NexGenApiClient:
        return NexGenApiClient(
            api_url=api_url, session=async_get_clientsession(self.hass)
        )

    async def async_step_user(self, user_input: dict | None = None) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                self._client = self._make_client(
                    user_input.get(CONF_API_URL, DEFAULT_API_URL)
                )
                self._link_code = await self._client.request_link_code()
                return await self.async_step_link()
            except InvalidApiUrl:
                errors["base"] = "invalid_url"
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                errors["base"] = "unknown"

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_SCHEMA,
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult:
        """The stored token was rejected: link the same account again."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        assert self._reauth_entry is not None

        if user_input is not None:
            try:
                self._client = self._make_client(self._reauth_entry.data[CONF_API_URL])
                self._link_code = await self._client.request_link_code()
                return await self.async_step_link()
            except (CannotConnect, InvalidApiUrl):
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                errors["base"] = "unknown"

        return self.async_show_form(
            step_id="reauth_confirm", data_schema=vol.Schema({}), errors=errors
        )

    async def async_step_link(self, user_input: dict | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        assert self._client is not None

        if user_input is not None:
            try:
                token = await self._client.verify_link_code(self._link_code or "")
                self._client.set_token(token)
                account_id = await self._client.get_account_id()
            except NotYetApproved:
                errors["base"] = "not_yet_approved"
            except LinkCodeExpired:
                errors["base"] = "code_expired"
                try:
                    self._link_code = await self._client.request_link_code()
                except CannotConnect:
                    errors["base"] = "cannot_connect"
            except TooManyAttempts:
                errors["base"] = "too_many_attempts"
            except (CannotConnect, InvalidAuth):
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                errors["base"] = "unknown"
            else:
                return await self._async_finish(account_id, token)

        return self.async_show_form(
            step_id="link",
            data_schema=vol.Schema({}),
            description_placeholders={
                "link_code": self._link_code or "—",
                "link_url": DEFAULT_LINK_URL,
            },
            errors=errors,
        )

    async def _async_finish(self, account_id: str, token: str) -> FlowResult:
        assert self._client is not None
        data = {CONF_API_URL: self._client.api_url, CONF_TOKEN: token}

        if self._reauth_entry is not None:
            known_id = self._reauth_entry.unique_id
            if known_id is not None and known_id != account_id:
                return self.async_abort(reason="wrong_account")
            if known_id is None:
                self.hass.config_entries.async_update_entry(
                    self._reauth_entry, unique_id=account_id
                )
            return self.async_update_reload_and_abort(
                self._reauth_entry, data=data, reason="reauth_successful"
            )

        await self.async_set_unique_id(account_id)
        self._abort_if_unique_id_configured(updates=data)
        return self.async_create_entry(title="NexGen IoT", data=data)
