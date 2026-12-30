"""Admin-only on-demand recording list and playback for the Kiwibit timeline."""
from __future__ import annotations
import asyncio
import math
import time
from uuid import uuid4
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers import entity_registry as er
from .api import ApiError, ExpiredError
from .const import DOMAIN
from .recordings_probe import LIST_PATH, DETAIL_PATH
from .media_relay import KEY as RELAY_KEY, RelayError, media_url, fetch, rewrite_playlist
from .recording_cache import cache_key
from .compat import MAX_SECONDS, segments

KEY = DOMAIN + "_recordings_timeline"
CACHE = 300
MAX_ROWS = 100
# Media URLs come only from this account's verified library response and
# are passed to the authenticated administrator's browser, never fetched by HA.
HOST_SUFFIXES = ("kiwibit.com", "vicohome.io", "amazonaws.com", "cloudfront.net", "a4x.io")


def safe_media(value, kind):
    if not isinstance(value, str) or len(value) > 8192:
        return None
    try:
        p = urlsplit(value)
        host = p.hostname or ""
        if (p.scheme != "https" or p.username or p.password or p.port not in (None, 443)
                or not any(host == h or host.endswith("." + h) for h in HOST_SUFFIXES)):
            return None
        ext = p.path.lower().rsplit(".", 1)[-1]
        if ext not in (("jpg", "jpeg", "png", "webp") if kind == "image" else ("m3u8", "mp4")):
            return None
        return value
    except ValueError:
        return None


def number(v):
    if type(v) in (int, float) and math.isfinite(v):
        return v
    if isinstance(v, str):
        try:
            n = float(v)
            return n if math.isfinite(n) else None
        except ValueError:
            pass
    return None


def parse_rows(data, serial, end):
    items = data.get("list") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ApiError("invalid_recording_list")
    result, seen = [], set()
    for row in items:
        if not isinstance(row, dict) or row.get("serialNumber") != serial:
            continue
        trace = row.get("traceId")
        ts = number(row.get("timestamp"))
        if not isinstance(trace, str) or not 0 < len(trace) <= 256 or trace in seen or ts is None:
            continue
        if ts > 10**12:
            ts /= 1000
        if not end - 86400 - 60 <= ts <= end + 60:
            continue
        seen.add(trace)
        bird = row.get("birdName")
        bird = bird.strip()[:100] if isinstance(bird, str) and bird.strip() else None
        duration = number(row.get("period"))
        if duration is not None and not 0 <= duration <= 3600:
            duration = None
        thumb = media_url(row.get("imageUrl"))
        clip = safe_media(row.get("videoUrl"), "video")
        result.append({"trace": trace, "handle": uuid4().hex, "timestamp": int(ts),
                       "bird": bird, "duration": duration, "thumbnail": thumb, "clip": clip})
    return sorted(result, key=lambda r: r["timestamp"], reverse=True)[:MAX_ROWS]


async def post(client, path, fields):
    async with client._lock:
        if client._token is None:
            await client._login()
        try:
            return await client._post(path, {**client._common(), **fields})
        except ExpiredError:
            client._token = None
            await client._login()
            return await client._post(path, {**client._common(), **fields})


class Timeline:
    def __init__(self):
        self.cache = {}
        self.lock = asyncio.Lock()

    async def list_rows(self, client, serial, key, refresh=False):
        async with self.lock:
            cached = self.cache.get(key)
            now = time.monotonic()
            if cached and now - cached[0] < (60 if refresh else CACHE):
                return cached[1]
            end = int(time.time())
            data = await post(client, LIST_PATH, {"startTimestamp":str(end-86400), "endTimestamp":str(end)})
            rows = parse_rows(data, serial, end)
            # Reuse the opaque handle on refresh so visible cards remain selectable.
            old_handles = {r["trace"]:r["handle"] for r in cached[1]} if cached else {}
            for row in rows:
                row["handle"] = old_handles.get(row["trace"],row["handle"])
            self.cache[key] = (now, rows)
            return rows

    def row_for_handle(self,key,handle):
        cached=self.cache.get(key)
        if not cached or time.monotonic()-cached[0]>900: return None
        return next((r for r in cached[1] if r["handle"]==handle),None)

    async def playback(self, client, serial, key, handle):
        async with self.lock:
            cached = self.cache.get(key)
            if not cached or time.monotonic() - cached[0] > 900:
                raise ApiError("refresh_required")
            row = next((r for r in cached[1] if r["handle"] == handle),None)
            if row is None:
                raise ApiError("recording_not_found")
            data = await post(client, DETAIL_PATH, {"traceId":row["trace"]})
            if isinstance(data, dict) and isinstance(data.get("event"),dict):
                data = data["event"]
            if not isinstance(data,dict) or data.get("serialNumber") not in (None, serial):
                raise ApiError("recording_not_found")
            if data.get("traceId") not in (None,row["trace"]):
                raise ApiError("recording_not_found")
            url = safe_media(data.get("videoUrl"),"video")
            if not url:
                raise ApiError("playback_url_unavailable")
            return {"url":url, "format":"hls" if urlsplit(url).path.lower().endswith(".m3u8") else "mp4"}


def context(hass, connection, msg):
    if not connection.user.is_admin:
        connection.send_error(msg["id"],"unauthorized","Administrator access required")
        return None
    entity = er.async_get(hass).async_get(msg["entity_id"])
    if not entity or entity.platform != DOMAIN or not entity.unique_id.endswith("_online"):
        connection.send_error(msg["id"],"not_found","Kiwibit online entity not found")
        return None
    entry = hass.config_entries.async_get_entry(entity.config_entry_id)
    coordinator = getattr(entry,"runtime_data",None)
    serial = entity.unique_id.removesuffix("_online")
    if not coordinator or not coordinator.data or serial not in coordinator.data:
        connection.send_error(msg["id"],"unavailable","Kiwibit device not loaded")
        return None
    return coordinator.client, serial, (entry.entry_id,serial)


@websocket_api.websocket_command({
    vol.Required("type"):"kiwibit/recordings/list", vol.Required("entity_id"):str,
    vol.Optional("refresh",default=False):bool,
})
@websocket_api.async_response
async def list_recordings(hass, connection, msg):
    ctx = context(hass,connection,msg)
    if not ctx:
        return
    try:
        rows = await hass.data[KEY].list_rows(*ctx,refresh=msg.get("refresh",False))
        result = []
        for r in rows:
            item = {k:r[k] for k in ("handle","timestamp","bird","duration")}
            disk=hass.data[RELAY_KEY].disk
            item["ready"]=bool(disk and await disk.get(cache_key(*ctx[2],r["trace"],r["timestamp"]),read=False))
            item["thumbnail"] = hass.data[RELAY_KEY].issue(r["thumbnail"],"image",connection.user.id,ctx[2][0],
                                                           connection.refresh_token_id) if r["thumbnail"] else None
            result.append(item)
    except ApiError as e:
        connection.send_error(msg["id"],"recordings_unavailable",str(e))
        return
    except Exception:
        connection.send_error(msg["id"],"recordings_unavailable","Unable to retrieve recordings")
        return
    connection.send_result(msg["id"],{"recordings":result,"window_hours":24})


@websocket_api.websocket_command({
    vol.Required("type"):"kiwibit/recordings/play", vol.Required("entity_id"):str,
    vol.Required("handle"):str, vol.Optional("force",default=False):bool, vol.Optional("original",default=False):bool,
})
@websocket_api.async_response
async def play_recording(hass,connection,msg):
    ctx = context(hass,connection,msg)
    if not ctx:
        return
    try:
        timeline=hass.data[KEY]
        row=timeline.row_for_handle(ctx[2],msg["handle"])
        if row is None: raise ApiError("refresh_required")
        force=msg.get("force",False)
        key=cache_key(*ctx[2],row["trace"],row["timestamp"],force)
        relay=hass.data[RELAY_KEY]
        ready=bool(relay.disk and await relay.disk.get(key,read=False))
        if ready and row["clip"] and not msg.get("original",False):
            result={"url":row["clip"],"format":"hls" if urlsplit(row["clip"]).path.lower().endswith(".m3u8") else "mp4"}
        else:
            result=await timeline.playback(*ctx,msg["handle"])
        path = hass.data[RELAY_KEY].issue(result["url"],"video",connection.user.id,ctx[2][0],connection.refresh_token_id)
        if not path:
            raise ApiError("relay_url_unavailable")
        compat=relay.issue(result["url"],"compat",connection.user.id,ctx[2][0],connection.refresh_token_id,cache_key=key,force=force)
        result = {"url":path,"format":result["format"],"compatible":compat,"ready":ready}
    except ApiError as e:
        connection.send_error(msg["id"],"playback_unavailable",str(e))
        return
    except Exception:
        connection.send_error(msg["id"],"playback_unavailable","Unable to retrieve playback")
        return
    connection.send_result(msg["id"],result)


def register_commands(hass):
    if KEY not in hass.data:
        hass.data[KEY] = Timeline()
        websocket_api.async_register_command(hass,list_recordings)
        websocket_api.async_register_command(hass,play_recording)
        websocket_api.async_register_command(hass,diagnose_media)


def clear_entry(hass,entry_id):
    state=hass.data.get(KEY)
    if state:
        for k in list(state.cache):
            if k[0]==entry_id:
                state.cache.pop(k,None)


@websocket_api.websocket_command({
    vol.Required("type"):"kiwibit/recordings/diagnose_media", vol.Required("entity_id"):str,
})
@websocket_api.async_response
async def diagnose_media(hass,connection,msg):
    ctx=context(hass,connection,msg)
    if not ctx: return
    relay=hass.data[RELAY_KEY]
    report={"previous_relay_requests":dict(relay.last)}
    try:
        rows=await hass.data[KEY].list_rows(*ctx)
        report["recording_count"]=len(rows)
        if relay.disk:
            report["prepared_count"]=sum([bool(await relay.disk.get(cache_key(*ctx[2],r["trace"],r["timestamp"]),read=False)) for r in rows])
        if not rows:
            connection.send_result(msg["id"],report)
            return
        row=rows[0]
        async def inspect(url,kind):
            if not url: return {"ok":False,"error":"missing_url"},None,None
            async with relay.gate:
                try:
                    data,typ,base,status,_=await fetch(url,kind)
                    return {"ok":True,"type":typ,"bytes":len(data),"status":status},data,base
                except RelayError as e:
                    return {"ok":False,"error":e.code},None,None
        report["thumbnail"],_,_=await inspect(row["thumbnail"],"image")
        result=await hass.data[KEY].playback(*ctx,row["handle"])
        report["video"],data,base=await inspect(result["url"],"video")
        if data and report["video"]["type"]=="application/vnd.apple.mpegurl":
            refs=[]
            def collect(u): refs.append(u);return "/redacted"
            rewrite_playlist(data,base,collect)
            report["playlist_references"]=len(refs)
            try:
                validated,seconds=segments(data,base)
                report["compat_playlist"]={"ok":True,"segments":len(validated),"duration":round(seconds,3)}
            except RelayError as err:
                report["compat_playlist"]={"ok":False,"error":err.code}
            if refs:
                report["first_reference"],sub,subbase=await inspect(refs[0],"child")
                if sub and report["first_reference"]["type"]=="application/vnd.apple.mpegurl":
                    refs2=[]
                    def collect2(u): refs2.append(u);return "/redacted"
                    rewrite_playlist(sub,subbase,collect2)
                    if refs2:
                        report["nested_reference"],_,_=await inspect(refs2[0],"child")
    except (ApiError,RelayError) as e:
        report["error"]=e.code
    except Exception:
        report["error"]="unexpected_media_diagnostic"
    connection.send_result(msg["id"],report)


async def prepare_background(hass,entry_id,coordinator):
    """Prepare one recent recording per interval, without holding the API lock during encode."""
    failed={}
    relay=hass.data[RELAY_KEY]
    timeline=hass.data[KEY]
    await asyncio.sleep(20)
    while True:
        try:
            if relay.disk:
                await relay.disk.prune()
                now=time.monotonic()
                failed={k:v for k,v in failed.items() if v>now}
                candidates=[]
                for serial in list(coordinator.data or {}):
                    ctx=(coordinator.client,serial,(entry_id,serial))
                    rows=await timeline.list_rows(*ctx)
                    for row in rows[:5]:
                        if row["duration"] is not None and row["duration"]>MAX_SECONDS: continue
                        key=cache_key(entry_id,serial,row["trace"],row["timestamp"])
                        if key not in failed and not await relay.disk.get(key,read=False):
                            candidates.append((row["timestamp"],ctx,row,key))
                if candidates and not relay.compat_lock.locked():
                    _,ctx,row,key=max(candidates,key=lambda x:x[0])
                    try:
                        source=await timeline.playback(*ctx,row["handle"])
                        await relay.prepare(source["url"],key)
                    except (ApiError,RelayError):
                        failed[key]=time.monotonic()+1800
        except asyncio.CancelledError:
            raise
        except Exception:
            # A background recording failure must never break the live integration.
            pass
        await asyncio.sleep(300)
