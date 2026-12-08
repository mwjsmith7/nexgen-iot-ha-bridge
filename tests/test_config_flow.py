from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nexgen_iot.api import LinkCodeExpired, NotYetApproved
from custom_components.nexgen_iot.const import (
    CONF_API_URL,
    CONF_TOKEN,
    DEFAULT_API_URL,
    DOMAIN,
)

CLIENT = "custom_components.nexgen_iot.config_flow.NexGenApiClient"


def _patch_client(verify=None, account_id="uid-1", codes=("ABC123",)):
    """Patch the API client used by the config flow."""
    return (
        patch(f"{CLIENT}.request_link_code", AsyncMock(side_effect=list(codes))),
        patch(
            f"{CLIENT}.verify_link_code",
            AsyncMock(side_effect=verify or ["ha_token"]),
        ),
        patch(f"{CLIENT}.get_account_id", AsyncMock(return_value=account_id)),
        patch("custom_components.nexgen_iot.async_setup_entry", AsyncMock(return_value=True)),
    )


async def _start(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_URL: DEFAULT_API_URL}
    )


async def test_creates_entry_with_account_unique_id(hass):
    p1, p2, p3, p4 = _patch_client()
    with p1, p2, p3, p4:
        result = await _start(hass)
        assert result["step_id"] == "link"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_API_URL: DEFAULT_API_URL, CONF_TOKEN: "ha_token"}
    assert result["result"].unique_id == "uid-1"


async def test_same_account_twice_aborts(hass):
    MockConfigEntry(domain=DOMAIN, unique_id="uid-1", data={
        CONF_API_URL: DEFAULT_API_URL, CONF_TOKEN: "old"}).add_to_hass(hass)
    p1, p2, p3, p4 = _patch_client()
    with p1, p2, p3, p4:
        result = await _start(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_not_approved_then_expired_shows_new_code(hass):
    p1, p2, p3, p4 = _patch_client(
        verify=[NotYetApproved(), LinkCodeExpired(), "ha_token"],
        codes=("OLD111", "NEW222"),
    )
    with p1, p2, p3, p4:
        result = await _start(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["errors"] == {"base": "not_yet_approved"}
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["errors"] == {"base": "code_expired"}
        assert result["description_placeholders"]["link_code"] == "NEW222"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_rejects_http_url(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_URL: "http://example.com"}
    )
    assert result["errors"] == {"base": "invalid_url"}


async def _reauth(hass, entry, account_id):
    p1, p2, p3, p4 = _patch_client(verify=["new_token"], account_id=account_id)
    with p1, p2, p3, p4:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
            data=entry.data,
        )
        assert result["step_id"] == "reauth_confirm"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["step_id"] == "link"
        return await hass.config_entries.flow.async_configure(result["flow_id"], {})


async def test_reauth_updates_token(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="uid-1", data={
        CONF_API_URL: DEFAULT_API_URL, CONF_TOKEN: "old"})
    entry.add_to_hass(hass)
    result = await _reauth(hass, entry, "uid-1")

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == "new_token"


async def test_reauth_with_other_account_aborts(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="uid-1", data={
        CONF_API_URL: DEFAULT_API_URL, CONF_TOKEN: "old"})
    entry.add_to_hass(hass)
    result = await _reauth(hass, entry, "uid-2")

    assert result["reason"] == "wrong_account"
    assert entry.data[CONF_TOKEN] == "old"
