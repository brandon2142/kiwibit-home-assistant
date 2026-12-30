"""Offline tests using synthetic responses; no account or network access."""
import importlib.util
import pathlib
import sys
import unittest
from unittest.mock import patch, AsyncMock

spec = importlib.util.spec_from_file_location("kiwibit_api", pathlib.Path(__file__).parents[1] / "custom_components/kiwibit/api.py")
api = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = api
spec.loader.exec_module(api)

FAKE = {"serialNumber": "test-serial", "deviceName": "Test feeder", "displayModelNo": "Beako Smart Bird Feeder",
        "modelNo": "TEST", "batteryLevel": 66, "signalStrength": -44, "online": 1, "isCharging": 1,
        "awake": 1, "firmwareId": "1.0.0", "deviceModel": {"streamProtocol": "webrtc"},
        "codec": "main=h265&sub=h265", "canWatchLive": True, "adminEmail": "private@example.invalid"}
LOGIN = {"result": 0, "data": {"token": {"token": "fake-token"}}}
DEVICES = {"result": 0, "data": {"list": [FAKE]}}


class Response:
    def __init__(self, body, status=200):
        self.body, self.status = body, status
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        pass
    async def json(self, **kwargs):
        return self.body


class FakeSession:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []
    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response(next(self.responses))


class Tests(unittest.IsolatedAsyncioTestCase):
    def client(self, session):
        return api.KiwibitClient(session, "test@example.invalid", "fake-password", "test-device")

    async def test_login_and_device_poll(self):
        s = FakeSession(LOGIN, DEVICES, DEVICES)
        c = self.client(s)
        devices = await c.devices()
        d = devices["test-serial"]
        self.assertEqual(d.battery, 66)
        self.assertEqual(d.signal, -44)
        self.assertTrue(d.online and d.charging and d.awake)
        self.assertEqual(d.stream_protocol, "webrtc")
        self.assertFalse(hasattr(d, "adminEmail"))
        await c.devices()
        self.assertEqual(len(s.calls), 3)
        self.assertEqual(s.calls[0][1]["json"]["app"]["tenantId"], "kiwibit")
        self.assertEqual(s.calls[1][1]["headers"]["Authorization"], "Bearer fake-token")
        self.assertNotIn("password", s.calls[1][1]["json"])
        self.assertFalse(s.calls[0][1]["allow_redirects"])

    async def test_live_ticket_existing_account(self):
        ticket = {"id": "test-id", "signalServer": "wss://example.invalid", "accessToken": "fake-ticket"}
        session = FakeSession(LOGIN, DEVICES, {"result": 0}, {"result": 0, "data": ticket})
        client = self.client(session)
        await client.devices()
        with patch.object(api.asyncio, "sleep", new_callable=AsyncMock):
            self.assertEqual(await client.live_ticket("test-serial"), ticket)
        self.assertEqual(len(session.calls), 4)
        self.assertTrue(session.calls[2][0].endswith("/device/wakeupDevice"))
        self.assertTrue(session.calls[3][0].endswith("/device/getWebrtcTicket"))
        self.assertEqual(session.calls[3][1]["headers"]["Authorization"], "Bearer fake-token")
        self.assertTrue(session.calls[3][1]["json"]["supportUnlimitedWebsocket"])
        self.assertNotIn("password", session.calls[3][1]["json"])

    async def test_expired_session(self):
        s = FakeSession(LOGIN, {"result": -1027}, LOGIN, DEVICES)
        self.assertEqual(len(await self.client(s).devices()), 1)
        self.assertEqual(len(s.calls), 4)

    async def test_kicked_session_no_retry(self):
        s = FakeSession(LOGIN, {"result": -1024})
        with self.assertRaises(api.AuthError):
            await self.client(s).devices()
        self.assertEqual(len(s.calls), 2)

    async def test_invalid_login(self):
        s = FakeSession({"result": -1001, "msg": "private data"})
        with self.assertRaises(api.AuthError) as e:
            await self.client(s).devices()
        self.assertNotIn("private data", str(e.exception))

    async def test_malformed_list(self):
        s = FakeSession(LOGIN, {"result": 0, "data": {}})
        with self.assertRaises(api.ApiError):
            await self.client(s).devices()

    def test_missing_and_unknown_values(self):
        d = api.parse_devices({"list": [{"serialNumber": "x", "batteryLevel": 255, "online": -1}]})["x"]
        self.assertIsNone(d.battery)
        self.assertIsNone(d.online)
        self.assertIsNone(d.signal)


if __name__ == "__main__":
    unittest.main()
