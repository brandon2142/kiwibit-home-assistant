import asyncio
import importlib
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from test_recordings_probe import probe
import voluptuous
voluptuous.Optional = lambda x, default=None: x

import sys
import types
http = types.ModuleType("homeassistant.components.http")
http.HomeAssistantView = type("HomeAssistantView", (), {})
sys.modules[http.__name__]=http
auth=types.ModuleType("homeassistant.components.http.auth")
auth.async_sign_path=lambda hass,path,expiration,**kwargs:path+"?authSig=mock"
sys.modules[auth.__name__]=auth
recordings = importlib.import_module("kiwibit_probe_test.recordings")

def example(serial="mine",trace="trace1",timestamp=None):
    return {"serialNumber":serial,"traceId":trace,"timestamp":int(time.time()) if timestamp is None else timestamp,
            "birdName":"Robin","period":19.4,"imageUrl":"https://bucket.s3.eu-west-1.amazonaws.com/x.jpg?secret=1",
            "videoUrl":"https://api-eu.kiwibit.com/video/x.m3u8?token=private"}

class RecordingsTests(unittest.IsolatedAsyncioTestCase):
    def test_scope_order_and_dedupe(self):
        now=int(time.time())
        rows=recordings.parse_rows({"list":[example(timestamp=now-30),example(serial="other"),
            example(trace="trace2",timestamp=now-5),example(timestamp=now-30),
            example(trace="old",timestamp=now-90000)]},"mine",now)
        self.assertEqual([r["trace"] for r in rows],["trace2","trace1"])
        self.assertEqual(rows[0]["bird"],"Robin")
        self.assertEqual(rows[0]["duration"],19.4)
        self.assertTrue(rows[0]["thumbnail"].endswith("secret=1"))
    def test_scientific_names_in_existing_captures(self):
        now = int(time.time())
        labels = [
            ("Erithacus rubecula", "Robin"),
            ("Turdus merula", "Blackbird"),
            ("Corvus corax", "Raven"),
            ("  PARUS_MAJOR  ", "Great Tit"),
            ("Cyanistes   caeruleus", "Blue Tit"),
            ("Robin", "Robin"),
            ("Unknown species", "Unknown species"),
            (None, None),
        ]
        events = [{**example(trace=str(i), timestamp=now-i), "birdName": label}
                  for i, (label, _) in enumerate(labels)]
        rows = recordings.parse_rows({"list": events}, "mine", now)
        self.assertEqual([row["bird"] for row in rows], [expected for _, expected in labels])
        self.assertEqual([row["trace"] for row in rows], [str(i) for i in range(len(labels))])
        self.assertTrue(all(row["clip"] == example()["videoUrl"] for row in rows))

    def test_url_validation(self):
        for u in ("https://kiwibit.com.evil.invalid/x.mp4","https://localhost/x.mp4",
                  "http://api-eu.kiwibit.com/v.mp4","https://u:p@kiwibit.com/v.mp4",
                  "https://api-eu.kiwibit.com:444/v.mp4","https://api-eu.kiwibit.com/v.html"):
            self.assertIsNone(recordings.safe_media(u,"video"))
        self.assertEqual(recordings.safe_media(example()["videoUrl"],"video"),example()["videoUrl"])
    async def test_list_and_play_fresh_link(self):
        row=example()
        detail={**row,"videoUrl":"https://api-eu.kiwibit.com/video/x.m3u8?token=fresh"}
        c=SimpleNamespace(_lock=asyncio.Lock(),_token="token",_login=AsyncMock(),_common=lambda:{},
                          _post=AsyncMock(side_effect=[{"list":[row]},detail]))
        t=recordings.Timeline()
        rows=await t.list_rows(c,"mine",("entry","mine"))
        self.assertEqual(c._post.await_count,1)
        again=await t.list_rows(c,"mine",("entry","mine"))
        self.assertEqual(rows,again)
        result=await t.playback(c,"mine",("entry","mine"),rows[0]["handle"])
        self.assertEqual(result,{"url":detail["videoUrl"],"format":"hls"})
        self.assertEqual(c._post.await_args.args[1],{"traceId":"trace1"})
        with self.assertRaises(recordings.ApiError):
            await t.playback(c,"mine",("entry","other"),rows[0]["handle"])
        with self.assertRaises(recordings.ApiError):
            await t.playback(c,"mine",("entry","mine"),"fake")
    async def test_detail_wrong_camera(self):
        c=SimpleNamespace(_lock=asyncio.Lock(),_token="token",_login=AsyncMock(),_common=lambda:{},
                          _post=AsyncMock(side_effect=[{"list":[example()]},example(serial="wrong")]))
        t=recordings.Timeline()
        rows=await t.list_rows(c,"mine",("entry","mine"))
        with self.assertRaises(recordings.ApiError):
            await t.playback(c,"mine",("entry","mine"),rows[0]["handle"])
