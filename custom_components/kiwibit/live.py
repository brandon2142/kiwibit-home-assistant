"""On-demand signalling transport; media stays between authorized viewer and camera."""
from __future__ import annotations

import asyncio
import base64
import json
import time
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp
try:
    import probatio as schema
except ImportError:
    import voluptuous as schema

from homeassistant.components import websocket_api
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

KEY = "kiwibit_live_sessions"
MAX_SECONDS = 180
MESSAGES = {"offer": "SDP_OFFER", "answer": "SDP_ANSWER", "ice": "ICE_CANDIDATE"}


def ice_servers(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    if isinstance(value, dict):
        value = value.get("iceServers", [value])
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        urls = item.get("urls", item.get("url"))
        if not isinstance(urls, (str, list)) or not urls:
            continue
        clean = {"urls": urls}
        for key in ("username", "credential"):
            if isinstance(item.get(key), str):
                clean[key] = item[key]
        out.append(clean)
    return out


def signal_url(ticket):
    host = ticket["signalServer"]
    parsed = urlsplit(host if "://" in host else "wss://" + host)
    path = ticket.get("websocketPath") or "/iot-channel/connect"
    if (parsed.scheme != "wss" or not parsed.hostname or parsed.username or
            parsed.password or not isinstance(path, str) or not path.startswith("/") or
            path.startswith("//")):
        raise ValueError("Invalid signalling address")
    return "wss://" + parsed.netloc + path, "https://" + parsed.netloc


class LiveSession:
    def __init__(self, coordinator, entry_id, serial, connection, subscription_id, sessions):
        self.coordinator = coordinator
        self.entry_id = entry_id
        self.serial = serial
        self.connection = connection
        self.subscription_id = subscription_id
        self.sessions = sessions
        self.id = uuid4().hex
        self.task = None
        self.ws = None
        self.ticket = None
        self.cid = None
        self.sid = None
        self.peer = None
        self.cancelled = False
        self.joined = False
        self.count = 0

    @callback
    def emit(self, kind, **fields):
        if not self.cancelled:
            self.connection.send_event(self.subscription_id, {"type": kind, **fields})

    @callback
    def cancel(self):
        self.cancelled = True
        if self.task and not self.task.done():
            self.task.cancel()

    async def run(self):
        try:
            async with asyncio.timeout(MAX_SECONDS):
                self.emit("status", text="Waking camera and requesting ticket")
                self.ticket = ticket = await self.coordinator.client.live_ticket(self.serial)
                url, origin = signal_url(ticket)
                self.cid = str(ticket["id"])
                self.sid = f"Web-{self.cid}-{int(time.time()*1000)}"
                self.peer = ticket.get("realCxSerialNumber") or self.serial
                group = ticket.get("groupId") or self.serial
                async with self.coordinator.session.ws_connect(
                    url, origin=origin, heartbeat=5, max_msg_size=512*1024
                ) as ws:
                    self.ws = ws
                    self.emit("status", text="Connected to signalling server")
                    await ws.send_json({"method": "AUTH", "accessToken": ticket["accessToken"],
                                        "clientId": self.cid, "version": "0.0.1"})
                    self.emit("config", serial=self.serial, ice=ice_servers(ticket.get("iceServer")),
                              session=self.id)
                    async for item in ws:
                        if item.type != aiohttp.WSMsgType.TEXT:
                            continue
                        try:
                            m = json.loads(item.data)
                        except ValueError:
                            continue
                        if not isinstance(m, dict):
                            continue
                        method = m.get("method")
                        if method == "AUTH_RESPONSE":
                            if str(m.get("code")) != "0":
                                self.emit("error", text="Signalling authentication rejected")
                                return
                            await ws.send_json({"method": "JOIN_LIVE", "group": group, "role": "viewer",
                                                "name": self.cid, "traceId": ticket.get("traceId")})
                            self.emit("status", text="Authenticated; joining camera")
                        elif method == "WEBRTC_CONFIG":
                            self.emit("config", serial=self.serial, session=self.id,
                                      ice=ice_servers(m.get("iceServers") or m.get("iceServer")))
                        elif method == "PEER_IN":
                            self.joined = True
                            self.emit("peer")
                        elif method == "PEER_OUT":
                            self.emit("status", text="Camera left the session")
                            return
                        kind = next((k for k, v in MESSAGES.items() if v == m.get("messageType")), None)
                        if kind and isinstance(m.get("messagePayload"), str):
                            try:
                                payload = json.loads(base64.b64decode(m["messagePayload"] + "==="))
                            except (ValueError, TypeError):
                                continue
                            if isinstance(payload, dict):
                                self.emit(kind, payload=payload)
        except asyncio.TimeoutError:
            self.emit("status", text="Three-minute battery-saving limit reached")
        except asyncio.CancelledError:
            raise
        except Exception:
            self.emit("error", text="Live connection failed; check camera and retry")
        finally:
            self.ws = None
            self.ticket = None
            self.sessions.pop(self.id, None)
            self.emit("ended")

    async def transmit(self, kind, payload):
        if not self.joined or not self.ws or self.ws.closed:
            raise ValueError("Camera not joined")
        if self.count >= 256:
            raise ValueError("Signalling limit reached")
        self.count += 1
        if kind in ("offer", "answer"):
            if payload.get("type") != kind or not isinstance(payload.get("sdp"), str):
                raise ValueError("Invalid SDP")
            payload = {"type": kind, "sdp": payload["sdp"]}
        else:
            payload = {k: payload[k] for k in ("candidate", "sdpMid", "sdpMLineIndex", "usernameFragment")
                       if k in payload}
            if not isinstance(payload.get("candidate"), str):
                raise ValueError("Invalid ICE")
        raw = json.dumps(payload).encode()
        if len(raw) > 65536:
            raise ValueError("Signal too large")
        await self.ws.send_json({"method": "TRANSMIT", "messageType": MESSAGES[kind],
                                 "messagePayload": base64.b64encode(raw).decode(),
                                 "recipientClientId": self.peer, "senderClientId": self.cid,
                                 "sessionId": self.sid, "version": "0.0.1"})


@websocket_api.websocket_command({schema.Required("type"): "kiwibit/live/subscribe",
                                 schema.Required("entity_id"): str})
@callback
def subscribe(hass, connection, msg):
    # Pilot: deliberately admin-only, rather than granting video rights based on a diagnostic sensor.
    if not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Kiwibit live view currently requires administrator access")
        return
    entity = er.async_get(hass).async_get(msg["entity_id"])
    if not entity or entity.platform != DOMAIN or not entity.unique_id.endswith("_online"):
        connection.send_error(msg["id"], "not_found", "Kiwibit online entity not found")
        return
    entry = hass.config_entries.async_get_entry(entity.config_entry_id)
    coordinator = getattr(entry, "runtime_data", None)
    serial = entity.unique_id.removesuffix("_online")
    device = coordinator.data.get(serial) if coordinator and coordinator.data else None
    if not device or device.can_watch_live is not True or device.stream_protocol != "webrtc":
        connection.send_error(msg["id"], "unavailable", "Camera not available for WebRTC")
        return
    sessions = hass.data[KEY]
    if any(s.serial == serial for s in sessions.values()):
        connection.send_error(msg["id"], "busy", "Another live viewer is active; stop it first")
        return
    live = LiveSession(coordinator, entry.entry_id, serial, connection, msg["id"], sessions)
    sessions[live.id] = live
    connection.subscriptions[msg["id"]] = live.cancel
    connection.send_result(msg["id"])
    live.task = hass.async_create_task(live.run(), "kiwibit live connection")
    live.task.add_done_callback(lambda _: sessions.pop(live.id, None))


@websocket_api.websocket_command({schema.Required("type"): "kiwibit/live/signal",
                                 schema.Required("session"): str,
                                 schema.Required("kind"): str,
                                 schema.Required("payload"): dict})
@websocket_api.async_response
async def signal(hass, connection, msg):
    live = hass.data[KEY].get(msg["session"])
    if (not connection.user.is_admin or not live or live.connection is not connection
            or msg["kind"] not in MESSAGES):
        connection.send_error(msg["id"], "unauthorized", "Live session unavailable")
        return
    try:
        await live.transmit(msg["kind"], msg["payload"])
    except (ValueError, aiohttp.ClientError, OSError):
        connection.send_error(msg["id"], "invalid_signal", "Unable to transmit signal")
        return
    connection.send_result(msg["id"])


def register_commands(hass):
    if KEY in hass.data:
        return
    hass.data[KEY] = {}
    websocket_api.async_register_command(hass, subscribe)
    websocket_api.async_register_command(hass, signal)


async def stop_entry_sessions(hass, entry_id):
    sessions = [s for s in hass.data.get(KEY, {}).values() if s.entry_id == entry_id]
    for session in sessions:
        session.cancel()
    await asyncio.gather(*(s.task for s in sessions if s.task), return_exceptions=True)
