import asyncio
import importlib.util
import json
import pathlib
import sys
import types
import unittest
from unittest.mock import AsyncMock
from types import SimpleNamespace

path = pathlib.Path(__file__).parents[1] / "custom_components/kiwibit"
def module(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m

module("voluptuous", Required=lambda x: x)
module("homeassistant")
module("homeassistant.components", websocket_api=SimpleNamespace(
    websocket_command=lambda _: lambda fn: fn, async_response=lambda fn: fn))
module("homeassistant.helpers", entity_registry=SimpleNamespace())
pkg = module("kiwibit_probe_test")
pkg.__path__ = [str(path)]
spec = importlib.util.spec_from_file_location("kiwibit_probe_test.recordings_probe", path / "recordings_probe.py")
probe = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = probe
spec.loader.exec_module(probe)

class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_known_camera_and_redaction(self):
        row = {"serialNumber":"own", "traceId":"private-id", "videoUrl":"https://example.invalid/video.m3u8?token=secret", "imageUrl":"https://example.invalid/bird.jpg?signature=secret", "birdName":"Robin", "timestamp":123}
        client = SimpleNamespace(_lock=asyncio.Lock(), _token="private-token", _login=AsyncMock(), _common=lambda: {}, _post=AsyncMock(side_effect=[{"list":[row, {"serialNumber":"other"}]}, {"event":row}]))
        result = await probe.run_probe(client, "own", 100000)
        self.assertEqual(result["camera_match_count"], 1)
        self.assertEqual(result["sample"]["media"], {"imageUrl":"jpg", "videoUrl":"m3u8"})
        self.assertEqual(result["detail"]["media"]["videoUrl"], "m3u8")
        self.assertEqual(client._post.await_args_list[0].args, (probe.LIST_PATH, {"startTimestamp":"13600","endTimestamp":"100000"}))
        self.assertEqual(client._post.await_args_list[1].args, (probe.DETAIL_PATH, {"traceId":"private-id"}))
        for secret in ("private-id", "secret", "example.invalid", "Robin", "private-token"):
            self.assertNotIn(secret, json.dumps(result))
    async def test_missing_or_wrong_camera(self):
        client = SimpleNamespace(_lock=asyncio.Lock(), _token="x", _login=AsyncMock(), _common=lambda: {}, _post=AsyncMock(return_value={"list":[{"serialNumber":"other"}, {"videoUrl":"https://x.invalid/x.mp4"}]}))
        result = await probe.run_probe(client,"own",100000)
        self.assertEqual(result["camera_match_count"],0)
        self.assertEqual(result["missing_camera_id_count"],1)
        self.assertEqual(client._post.await_count,1)
        self.assertNotIn("sample",result)
    async def test_unauthorized(self):
        conn=SimpleNamespace(user=SimpleNamespace(is_admin=False), send_error=__import__("unittest").mock.Mock())
        await probe.probe(None,conn,{"id":1,"entity_id":"binary_sensor.test"})
        self.assertEqual(conn.send_error.call_args.args[1],"unauthorized")
    def test_media_format(self):
        self.assertEqual(probe.media_kind("https://example.invalid/foo.mp4?p=hi"),"mp4")
        self.assertEqual(probe.media_kind("http://localhost/test.mp4"),"non_https_or_relative")
        self.assertEqual(probe.keys({"https://example.invalid/token":1,"list":[]}),["list"])

if __name__ == "__main__":
    unittest.main()
