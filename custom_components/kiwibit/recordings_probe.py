"""Temporary admin-only recording metadata diagnostics; no media or tokens returned."""
from __future__ import annotations

import time
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers import entity_registry as er

from .api import ApiError, ExpiredError
from .const import DOMAIN

LIST_PATH = "/library/newselectlibrary"
DETAIL_PATH = "/library/newselectsinglelibrary"
KEY = DOMAIN + "_recordings_probe"
# Recognized structural keys only: never echo dynamic keys or arbitrary values.
FIELDS = frozenset((
    "list", "event", "records", "items", "events", "recordList", "eventList", "videoList", "libraryList", "total", "totalCount", "hasMore", "nextPage", "nextTimestamp",
    "traceId", "timestamp", "serialNumber", "deviceName", "period", "duration",
    "imageUrl", "videoUrl", "keyShotUrl", "thumbnailUrl", "downloadUrl",
    "subCategoryInfoList", "subcategoryInfoList", "keyshots", "keyShots",
    "birdName", "birdLatin", "birdConfidence", "category", "categoryInfo",
    "subCategoryName", "subCategoryInfo", "confidence", "recordType", "storageType",
    "videoType", "eventType", "videoStatus", "startTimestamp", "endTimestamp",
))
MEDIA = ("imageUrl", "keyShotUrl", "thumbnailUrl", "videoUrl", "downloadUrl")


def keys(obj):
    return sorted(FIELDS.intersection(obj)) if isinstance(obj, dict) else []


def media_kind(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        u = urlsplit(value)
        if u.scheme != "https" or not u.hostname:
            return "non_https_or_relative"
        ext = u.path.lower().rsplit(".", 1)[-1]
        return ext if ext in ("mp4", "m3u8", "jpg", "jpeg", "png", "webp", "ts") else "https_other"
    except ValueError:
        return "invalid"


def event_summary(obj):
    if not isinstance(obj, dict):
        return {"shape": type(obj).__name__}
    return {
        "keys": keys(obj),
        "other_key_count": len(obj) - len(keys(obj)),
        "media": {k: media_kind(obj.get(k)) for k in MEDIA if obj.get(k)},
        "bird_metadata_present": any(bool(obj.get(k)) for k in (
            "birdName", "subcategoryInfoList", "subCategoryInfoList", "keyshots", "keyShots")),
        "timestamp_type": type(obj.get("timestamp")).__name__,
        "duration_type": type(obj.get("period", obj.get("duration"))).__name__,
    }


async def run_probe(client, serial, now=None):
    """Do two bounded read-only calls using the existing login and its lock."""
    end = int(time.time() if now is None else now)
    async with client._lock:
        if client._token is None:
            await client._login()

        async def request(path, fields):
            try:
                return await client._post(path, {**client._common(), **fields})
            except ExpiredError:
                client._token = None
                await client._login()
                return await client._post(path, {**client._common(), **fields})

        data = await request(LIST_PATH, {
            "startTimestamp": str(end - 86400), "endTimestamp": str(end),
        })
        list_field = next((k for k in ("list", "events", "records", "items", "eventList", "recordList", "videoList", "libraryList")
                           if isinstance(data, dict) and isinstance(data.get(k), list)), None)
        items = data[list_field] if list_field else data
        out = {"window_hours": 24, "response_type": type(data).__name__,
               "response_keys": keys(data), "list_field": list_field, "list_type": type(items).__name__}
        if not isinstance(items, list):
            return out
        rows = [x for x in items if isinstance(x, dict)]
        matched = [x for x in rows if x.get("serialNumber") == serial]
        out.update({"returned_count": len(items), "camera_match_count": len(matched),
                    "missing_camera_id_count": sum(not x.get("serialNumber") for x in rows)})
        if not matched:
            # Do not return information about another device's recordings.
            return out
        out["sample"] = event_summary(matched[0])
        trace = matched[0].get("traceId")
        if isinstance(trace, str) and 0 < len(trace) <= 256:
            try:
                detail = await request(DETAIL_PATH, {"traceId": trace})
                if isinstance(detail, dict) and isinstance(detail.get("event"), dict):
                    detail = detail["event"]
                if isinstance(detail, dict) and detail.get("serialNumber") not in (None, serial):
                    out["detail"] = {"status": "camera_mismatch"}
                else:
                    out["detail"] = event_summary(detail)
            except ApiError as err:
                out["detail"] = {"api_error": err.code}
        return out


@websocket_api.websocket_command({
    vol.Required("type"): "kiwibit/recordings/probe",
    vol.Required("entity_id"): str,
})
@websocket_api.async_response
async def probe(hass, connection, msg):
    if not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator access required")
        return
    entity = er.async_get(hass).async_get(msg["entity_id"])
    if not entity or entity.platform != DOMAIN or not entity.unique_id.endswith("_online"):
        connection.send_error(msg["id"], "not_found", "Kiwibit online entity not found")
        return
    entry = hass.config_entries.async_get_entry(entity.config_entry_id)
    coordinator = getattr(entry, "runtime_data", None)
    serial = entity.unique_id.removesuffix("_online")
    if not coordinator or not coordinator.data or serial not in coordinator.data:
        connection.send_error(msg["id"], "unavailable", "Kiwibit device not loaded")
        return
    # One request per account per minute; an in-flight call cannot be repeated.
    state = hass.data[KEY]
    now = time.monotonic()
    if entry.entry_id in state and now - state[entry.entry_id] < 60:
        connection.send_error(msg["id"], "rate_limited", "Wait 60 seconds before retrying")
        return
    state[entry.entry_id] = now
    try:
        result = await run_probe(coordinator.client, serial)
    except ApiError as err:
        result = {"api_error": err.code, "stage": "library_list"}
    except Exception:
        # No tracebacks from this probe contain potentially sensitive URLs or metadata.
        result = {"api_error": "unexpected_probe_error"}
    connection.send_result(msg["id"], result)


def register_commands(hass):
    if KEY not in hass.data:
        hass.data[KEY] = {}
        websocket_api.async_register_command(hass, probe)
