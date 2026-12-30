"""European Kiwibit API client. Credentials never appear in errors."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import aiohttp

BASE_URL = "https://api-eu.kiwibit.com"
APP = {
    "versionName": "2.28.3(b9778ad8f2)",
    "timeZone": "Europe/London",
    "bundle": "com.kb.kiwibit",
    "appName": "Kiwibit",
    "tenantId": "kiwibit",
    "env": "prod-k8s",
    "version": 5496,
    "appType": "iOS",
}


class ApiError(Exception):
    """Sanitized API error."""
    def __init__(self, code: int | str):
        self.code = code
        super().__init__(f"Kiwibit API error ({code})")


class AuthError(ApiError):
    """Credentials or session rejected."""


class ExpiredError(AuthError):
    """Session expired; one new login is permitted."""


@dataclass(frozen=True)
class Device:
    serial: str
    name: str
    model: str
    model_id: str | None
    firmware: str | None
    battery: int | None
    signal: int | None
    online: bool | None
    charging: bool | None
    awake: bool | None
    stream_protocol: str | None
    codec: str | None
    can_watch_live: bool | None


def as_int(value: Any) -> int | None:
    return value if type(value) is int else None


def as_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def as_flag(value: Any) -> bool | None:
    if (type(value) is int or type(value) is bool) and value in (0, 1):
        return bool(value)
    return None


def parse_devices(data: Any) -> dict[str, Device]:
    if not isinstance(data, dict) or not isinstance(data.get("list"), list):
        raise ApiError("invalid_device_list")
    devices = {}
    for obj in data["list"]:
        if not isinstance(obj, dict) or not (serial := as_text(obj.get("serialNumber"))):
            continue
        model = obj.get("deviceModel")
        model = model if isinstance(model, dict) else {}
        battery = as_int(obj.get("batteryLevel"))
        if battery is not None and not 0 <= battery <= 100:
            battery = None
        devices[serial] = Device(
            serial=serial,
            name=as_text(obj.get("deviceName")) or "Kiwibit camera",
            model=as_text(obj.get("displayModelNo")) or as_text(model.get("modelName")) or "Camera",
            model_id=as_text(obj.get("modelNo")),
            firmware=as_text(obj.get("firmwareId")),
            battery=battery,
            signal=as_int(obj.get("signalStrength")),
            online=as_flag(obj.get("online")),
            charging=as_flag(obj.get("isCharging")),
            awake=as_flag(obj.get("awake")),
            stream_protocol=as_text(model.get("streamProtocol")),
            codec=as_text(obj.get("codec")),
            can_watch_live=as_flag(obj.get("canWatchLive")),
        )
    return devices


class KiwibitClient:
    def __init__(self, session: aiohttp.ClientSession, email: str, password: str, device_id: str):
        self._session = session
        self._email = email
        self._password = password
        self._device_id = device_id
        self._token: str | None = None
        self._lock = asyncio.Lock()

    def _common(self) -> dict[str, Any]:
        return {
            "app": APP.copy(),
            "language": "en",
            "countryNo": "GB",
            "userDeviceId": self._device_id,
            "userDeviceName": "Home Assistant",
            "requestId": uuid4().hex,
        }

    async def _post(self, path: str, payload: dict[str, Any], *, login: bool = False) -> Any:
        headers = {"Accept": "application/json", "Accept-Language": "en-GB"}
        if not login and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            async with self._session.post(
                BASE_URL + path, json=payload, headers=headers,
                allow_redirects=False, timeout=aiohttp.ClientTimeout(total=20),
            ) as res:
                if res.status == 401:
                    raise AuthError(401) if login else ExpiredError(401)
                if res.status == 403:
                    raise AuthError(403)
                if res.status != 200:
                    raise ApiError(res.status)
                try:
                    response = await res.json(content_type=None)
                except (ValueError, aiohttp.ClientError):
                    raise ApiError("invalid_json") from None
        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise ApiError("connection_failed") from None
        if not isinstance(response, dict) or type(response.get("result")) is not int:
            raise ApiError("invalid_response")
        code = response["result"]
        if code != 0:
            if login and code in (-1001, -1002, -1003, -1024, -1025, -1026, -1027):
                raise AuthError(code)
            if code == -1027 and not login:
                raise ExpiredError(code)
            if code in (-1024, -1025, -1026):
                raise AuthError(code)
            raise ApiError(code)
        return response.get("data")

    async def _login(self) -> None:
        data = await self._post("/account/login", {
            **self._common(), "email": self._email, "password": self._password,
            "loginType": 0, "msgType": 202, "code": "", "msgToken": "", "iosVoipToken": "",
        }, login=True)
        token_obj = data.get("token") if isinstance(data, dict) else None
        token = token_obj.get("token") if isinstance(token_obj, dict) else None
        if not isinstance(token, str) or not token:
            raise ApiError("missing_token")
        self._token = token

    async def devices(self) -> dict[str, Device]:
        async with self._lock:
            if self._token is None:
                await self._login()
            body = {**self._common(), "needLoginAlert": True}
            try:
                data = await self._post("/device/listuserdevices", body)
            except ExpiredError:
                self._token = None
                await self._login()
                data = await self._post("/device/listuserdevices", {**self._common(), "needLoginAlert": True})
            return parse_devices(data)

    async def live_ticket(self, serial: str) -> dict[str, Any]:
        """Wake and request a live ticket using the existing account session."""
        async with self._lock:
            if self._token is None:
                await self._login()
            async def request(path, extra):
                try:
                    return await self._post(path, {**self._common(), **extra})
                except ExpiredError:
                    self._token = None
                    await self._login()
                    return await self._post(path, {**self._common(), **extra})
            try:
                await request("/device/wakeupDevice", {"serialNumber": serial})
            except AuthError:
                raise
            except ApiError:
                pass  # A camera can already be awake.
            await asyncio.sleep(1)
            ticket = await request("/device/getWebrtcTicket", {
                "serialNumber": serial, "supportUnlimitedWebsocket": True,
                "verifyDormancyStatus": True,
            })
            if not isinstance(ticket, dict) or not all(ticket.get(k) for k in (
                "id", "signalServer", "accessToken"
            )):
                raise ApiError("invalid_live_ticket")
            return ticket
