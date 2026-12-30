import asyncio
import importlib
import socket
import unittest
from unittest.mock import AsyncMock,patch
from types import SimpleNamespace
from aiohttp import web
from test_recordings import recordings

m=importlib.import_module("kiwibit_probe_test.media_relay")

class RelayTests(unittest.IsolatedAsyncioTestCase):
    def test_media_url(self):
        for u in ("http://good.example/x","https://127.0.0.1/x","https://[::1]/x","https://my.local/x",
                  "https://x.example:8080/x","https://u:p@x.example/x","https://x.example/a#bad","https://x.example/a\\b"):
            self.assertIsNone(m.media_url(u),u)
        self.assertEqual(m.media_url("https://new-cdn.example/clip.jpg?sig=x"),
                         "https://new-cdn.example/clip.jpg?sig=x")
    async def test_dns_blocks_private(self):
        loop=asyncio.get_running_loop()
        resolver=m.PublicResolver()
        for ip in ("127.0.0.1","192.168.1.1","169.254.169.254","10.0.0.1","100.64.1.1","224.0.0.1"):
            with patch.object(loop,"getaddrinfo",AsyncMock(return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,"",(ip,443))])):
                with self.assertRaises(OSError): await resolver.resolve("example.com",443)
        with patch.object(loop,"getaddrinfo",AsyncMock(return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,"",("8.8.8.8",443))])):
            self.assertEqual((await resolver.resolve("example.com",443))[0]["host"],"8.8.8.8")
    def test_playlist_rewrite(self):
        refs=[]
        def issue(url): refs.append(url);return "/api/kiwibit/media/mock/media?authSig=test"
        raw=b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key?sig=secret"\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:10,\nclip.ts?token=secret\n#EXT-X-ENDLIST\n'
        out=m.rewrite_playlist(raw,"https://api.kiwibit.com/a/index.m3u8?token=parent",issue)
        self.assertEqual(refs,["https://api.kiwibit.com/a/key?sig=secret","https://api.kiwibit.com/a/init.mp4","https://api.kiwibit.com/a/clip.ts?token=secret"])
        self.assertNotIn(b"secret",out)
        self.assertEqual(out.count(b"authSig=test"),3)
        with self.assertRaises(m.RelayError):m.rewrite_playlist(b"#EXTM3U\nhttp://127.0.0.1/x\n","https://x.example/y",issue)
        with self.assertRaises(m.RelayError):m.rewrite_playlist(b'#EXTM3U\n#EXT-X-DEFINE:NAME="x",VALUE="v"\n',"https://x.example/y",issue)
    def test_formats(self):
        self.assertEqual(m.classify(b"\xff\xd8\xffdata"),"image/jpeg")
        self.assertEqual(m.classify(b"#EXTM3U\n"),"application/vnd.apple.mpegurl")
        self.assertEqual(m.classify(b"\x00\x00\x00\x20ftypmp42"),"video/mp4")
        self.assertIsNone(m.classify(b"<html>error</html>","text/html"))
    async def test_auth_and_owner(self):
        state=m.Relay(None)
        path=state.issue("https://new-cdn.example/x.jpg","image","owner","entry","refresh")
        handle=path.split("/")[4]
        v=m.MediaView(state)
        for user in (None,SimpleNamespace(is_admin=False,id="owner")):
            with self.assertRaises(web.HTTPForbidden):
                await v.get({"hass_user":user},handle,"media")
        with self.assertRaises(web.HTTPNotFound):
            await v.get({"hass_user":SimpleNamespace(is_admin=True,id="other")},handle,"media")
        state.clear_entry("entry")
        self.assertFalse(state.items)
    async def test_signed_subpaths(self):
        state=m.Relay(None)
        path=state.issue("https://api.kiwibit.com/x.m3u8","video","owner","entry","refresh")
        handle=path.split("/")[4]
        req=SimpleNamespace(headers={},get=lambda k,d=None:{"hass_user":SimpleNamespace(is_admin=True,id="owner"),"hass_refresh_token_id":"refresh"}.get(k,d))
        state.read=AsyncMock(return_value=(b"#EXTM3U\n#EXTINF:10,\nclip.ts\n#EXT-X-ENDLIST\n","application/vnd.apple.mpegurl","https://api.kiwibit.com/x.m3u8",200,None))
        result=await m.MediaView(state).get(req,handle,"media.m3u8")
        self.assertEqual(result.status,200)
        self.assertNotIn(b"api.kiwibit.com",result.body)
        self.assertIn(b"?authSig=mock",result.body)
        self.assertEqual(len(state.items),2)
