"""Offline signalling unit tests with stub Home Assistant registration only."""
import asyncio
import importlib.util
import json
import pathlib
import sys
import types
import unittest
from unittest.mock import AsyncMock
from types import SimpleNamespace

path=pathlib.Path(__file__).parents[1]/"custom_components/kiwibit"
def module(name, **attrs):
    obj=types.ModuleType(name)
    obj.__dict__.update(attrs)
    sys.modules[name]=obj
    return obj

# Isolated imports: only simulate the decorators; no HA runtime claim.
module("probatio", Required=lambda x:x)
module("homeassistant")
module("homeassistant.components", websocket_api=SimpleNamespace(
    websocket_command=lambda _:lambda fn:fn, async_response=lambda fn:fn))
module("homeassistant.core",callback=lambda fn:fn)
module("homeassistant.helpers",entity_registry=SimpleNamespace())
pkg=module("kiwibit_stub");pkg.__path__=[str(path)]
spec=importlib.util.spec_from_file_location("kiwibit_stub.live",path/"live.py")
live=importlib.util.module_from_spec(spec);sys.modules[spec.name]=live;spec.loader.exec_module(live)

class LiveTests(unittest.IsolatedAsyncioTestCase):
    def test_signal_url(self):
        self.assertEqual(live.signal_url({"signalServer":"wss://example.invalid","websocketPath":"/connect"}),
                         ("wss://example.invalid/connect","https://example.invalid"))
        with self.assertRaises(ValueError):live.signal_url({"signalServer":"ws://example.invalid"})
    def test_ice(self):
        self.assertEqual(live.ice_servers({"url":"stun:example.invalid"}),[{"urls":"stun:example.invalid"}])
    async def test_message_framing(self):
        connection=SimpleNamespace(send_event=lambda *args:None)
        s=live.LiveSession(None,"entry","serial",connection,1,{})
        s.ws=SimpleNamespace(closed=False,send_json=AsyncMock())
        s.joined=True;s.peer="peer";s.cid="client";s.sid="session"
        await s.transmit("offer",{"type":"offer","sdp":"test"})
        message=s.ws.send_json.await_args.args[0]
        self.assertEqual(message["messageType"],"SDP_OFFER")
        self.assertEqual(message["recipientClientId"],"peer")
        import base64
        self.assertEqual(json.loads(base64.b64decode(message["messagePayload"])),{"type":"offer","sdp":"test"})
        with self.assertRaises(ValueError):await s.transmit("offer",{"type":"offer","sdp":"x"*70000})
    async def test_signal_requires_peer(self):
        s=live.LiveSession(None,"entry","serial",None,1,{})
        with self.assertRaises(ValueError):await s.transmit("offer",{"type":"offer","sdp":"test"})
    async def test_cancel(self):
        s=live.LiveSession(None,"entry","serial",None,1,{})
        s.task=asyncio.create_task(asyncio.sleep(100))
        s.cancel()
        await asyncio.gather(s.task,return_exceptions=True)
        self.assertTrue(s.task.cancelled())

if __name__=="__main__":unittest.main()
