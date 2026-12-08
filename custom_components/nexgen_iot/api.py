from __future__ import annotations

import asyncio
from urllib.parse import quote, urlsplit, urlunsplit

import aiohttp

REQUEST_TIMEOUT_SECONDS = 10
HTTP_TIMEOUT = aiohttp.ClientTimeout(
    total=REQUEST_TIMEOUT_SECONDS,
    connect=REQUEST_TIMEOUT_SECONDS,
    sock_connect=REQUEST_TIMEOUT_SECONDS,
    sock_read=REQUEST_TIMEOUT_SECONDS,
)


class CannotConnect(Exception):
    pass


class InvalidAuth(Exception):
    pass


class NotYetApproved(Exception):
    pass


class LinkCodeExpired(Exception):
    """The link code is unknown, used or expired; a new one is needed."""


class TooManyAttempts(Exception):
    pass


class InvalidApiUrl(ValueError):
    pass


def validate_api_url(api_url: str) -> str:
    """Return a normalized, secure API base URL."""
    normalized = str(api_url).strip().rstrip("/")
    parts = urlsplit(normalized)
    if (
        parts.scheme.lower() != "https"
        or not parts.netloc
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise InvalidApiUrl("API URL must be a valid https:// URL")
    return normalized


class NexGenApiClient:
    """Thin client for the NexGen IoT cloud API.

    The session is always Home Assistant's shared session from
    ``async_get_clientsession``; this client never creates or closes one.
    """

    def __init__(
        self,
        api_url: str,
        session: aiohttp.ClientSession,
        token: str | None = None,
    ) -> None:
        self._api_url = validate_api_url(api_url)
        self._session = session
        self._token = token

    @property
    def api_url(self) -> str:
        return self._api_url

    def set_token(self, token: str) -> None:
        self._token = token

    # ── Auth flow ──────────────────────────────────────────────────────────

    async def request_link_code(self) -> str:
        try:
            async with self._session.post(
                f"{self._api_url}/ha/link", timeout=HTTP_TIMEOUT
            ) as resp:
                if not resp.ok:
                    raise CannotConnect(f"Link code request failed: {resp.status}")
                data = await resp.json()
                return data["code"]
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err)) from err

    async def verify_link_code(self, code: str) -> str:
        try:
            async with self._session.post(
                f"{self._api_url}/ha/link/verify",
                json={"code": code},
                timeout=HTTP_TIMEOUT,
            ) as resp:
                if resp.status in (404, 410):
                    raise LinkCodeExpired("Link code expired")
                if resp.status == 429:
                    raise TooManyAttempts("Too many attempts")
                if not resp.ok:
                    raise CannotConnect(f"Link verify failed: {resp.status}")
                data = await resp.json()
                if data.get("status") == "approved" and data.get("token"):
                    return data["token"]
                if data.get("status") == "consumed":
                    raise LinkCodeExpired("Link code already used")
                raise NotYetApproved("Code not yet approved")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err)) from err

    async def get_account_id(self) -> str:
        """Return the id of the NexGen account the token belongs to."""
        data = await self._get("/me")
        uid = data.get("uid")
        if not uid:
            raise CannotConnect("Account id missing from /me response")
        return str(uid)

    # ── Device API ─────────────────────────────────────────────────────────

    async def get_devices(self) -> list[dict]:
        data = await self._get("/devices")
        return data.get("devices", [])

    async def get_device_state(self, device_id: str) -> dict:
        return await self._get(f"/devices/{quote(device_id, safe='')}/state")

    async def send_command(self, device_id: str, payload: dict) -> dict:
        return await self._post(
            f"/devices/{quote(device_id, safe='')}/command", {"payload": payload}
        )

    async def websocket_connect(self) -> aiohttp.ClientWebSocketResponse:
        """Open and authenticate a live event connection."""
        parts = urlsplit(self._api_url)
        ws_url = urlunsplit(("wss", parts.netloc, f"{parts.path.rstrip('/')}/ws", "", ""))
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                websocket = await self._session.ws_connect(ws_url, heartbeat=30)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err)) from err
        await websocket.send_json({"type": "auth", "token": self._token})
        return websocket

    # ── Helpers ────────────────────────────────────────────────────────────

    async def _get(self, path: str) -> dict:
        try:
            async with self._session.get(
                f"{self._api_url}{path}",
                headers=self._auth_headers(),
                timeout=HTTP_TIMEOUT,
            ) as resp:
                if resp.status == 401:
                    raise InvalidAuth("Token rejected")
                if not resp.ok:
                    raise CannotConnect(f"GET {path} failed: {resp.status}")
                return await resp.json()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err)) from err

    async def _post(self, path: str, body: dict) -> dict:
        try:
            async with self._session.post(
                f"{self._api_url}{path}",
                json=body,
                headers=self._auth_headers(),
                timeout=HTTP_TIMEOUT,
            ) as resp:
                if resp.status == 401:
                    raise InvalidAuth("Token rejected")
                if not resp.ok:
                    raise CannotConnect(f"POST {path} failed: {resp.status}")
                return await resp.json()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err)) from err

    def _auth_headers(self) -> dict:
        if not self._token:
            raise InvalidAuth("No token configured")
        return {"Authorization": f"Bearer {self._token}"}
