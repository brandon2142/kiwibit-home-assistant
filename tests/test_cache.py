import importlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from test_relay import m
c=importlib.import_module("kiwibit_probe_test.recording_cache")
compat=importlib.import_module("kiwibit_probe_test.compat")
MP4=b"\x00\x00\x00\x20ftyp"+b"mockdata"

class CacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_persistence_and_expiry(self):
        with tempfile.TemporaryDirectory() as folder:
            key=c.cache_key("entry","camera","clip",int(time.time()))
            self.assertNotEqual(key,c.cache_key("other","camera","clip",int(time.time())))
            await c.DiskCache(folder).put(key,MP4)
            self.assertEqual(await c.DiskCache(folder).get(key),MP4)
            old=c.cache_key("entry","camera","old",int(time.time())-90000)
            path=Path(folder)/old;path.write_bytes(MP4)
            await c.DiskCache(folder).prune()
            self.assertFalse(path.exists())
    async def test_cache_bounds(self):
        with tempfile.TemporaryDirectory() as folder:
            now=int(time.time())
            d=c.DiskCache(folder)
            with patch.object(c,"MAX_FILES",2):
                for i in range(3): await d.put(c.cache_key("entry","cam",str(i),now-i),MP4)
            self.assertEqual(len(list(Path(folder).glob("*.mp4"))),2)
    async def test_relay_uses_persistent_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            key=c.cache_key("entry","cam","test",int(time.time()))
            relay=m.Relay(None);relay.disk=c.DiskCache(folder)
            with patch.object(compat,"convert",AsyncMock(return_value=(MP4,"remux"))) as convert:
                self.assertEqual(await relay.prepare("https://example.com/first",key),MP4)
                second=m.Relay(None);second.disk=c.DiskCache(folder)
                self.assertEqual(await second.prepare("https://example.com/second",key),MP4)
                self.assertEqual(convert.await_count,1)
                self.assertEqual(second.last["compat"]["method"],"disk_cache")
