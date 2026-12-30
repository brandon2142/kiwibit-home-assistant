import asyncio
import importlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from test_relay import m

c=importlib.import_module("kiwibit_probe_test.compat")

class CompatTests(unittest.IsolatedAsyncioTestCase):
    def test_vod(self):
        refs,duration=c.segments(b"#EXTM3U\n#EXTINF:2,\na.ts\n#EXTINF:3,\nb.ts\n#EXT-X-ENDLIST\n","https://example.com/path/clip.m3u8")
        self.assertEqual(refs,["https://example.com/path/a.ts","https://example.com/path/b.ts"])
        self.assertEqual(duration,5)
    def test_reject_encryption_and_live(self):
        for raw in (b"#EXTM3U\n#EXTINF:2,\na.ts",b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="k"\n#EXTINF:2,\na.ts\n#EXT-X-ENDLIST\n',b"#EXTM3U\n#EXTINF:76,\na.ts\n#EXT-X-ENDLIST\n"):
            with self.assertRaises(m.RelayError): c.segments(raw,"https://example.com/clip.m3u8")
    async def test_range_and_cache(self):
        relay=m.Relay(None)
        path=relay.issue("https://example.com/clip.m3u8","compat","owner","entry","refresh")
        handle=path.split("/")[4]
        req=SimpleNamespace(headers={"Range":"bytes=0-3"},get=lambda k,d=None:{"hass_user":SimpleNamespace(is_admin=True,id="owner")}.get(k,d))
        with patch.object(c,"convert",AsyncMock(return_value=(b"12345678","remux"))) as convert:
            result=await m.MediaView(relay).get(req,handle,"media.mp4")
            self.assertEqual(result.status,206)
            self.assertEqual(result.body,b"1234")
            await m.MediaView(relay).get(req,handle,"media.mp4")
            self.assertEqual(convert.await_count,1)
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg not installed")
    async def test_actual_transcode(self):
        with tempfile.TemporaryDirectory() as directory:
            sample=Path(directory)/"sample.ts"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=320x240:rate=10","-t","1","-c:v","mpeg2video","-f","mpegts",str(sample)],check=True)
            out=await c.transcode(sample.read_bytes(),"mpegts",1)
            target=Path(directory)/"out.mp4";target.write_bytes(out)
            info=subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=codec_name,pix_fmt","-of","default=nw=1",str(target)],text=True)
            self.assertIn("codec_name=h264",info)
            self.assertIn("pix_fmt=yuv420p",info)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg not installed")
    async def test_fastpath_and_force(self):
        with tempfile.TemporaryDirectory() as directory:
            sample=Path(directory)/"h264.ts"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=320x240:rate=10","-t","1","-c:v","libx264","-pix_fmt","yuv420p","-f","mpegts",str(sample)],check=True)
            data,method=await c.prepare(sample.read_bytes(),"mpegts",1)
            self.assertEqual(method,"remux")
            self.assertEqual(data[4:8],b"ftyp")
            data,method=await c.prepare(sample.read_bytes(),"mpegts",1,True)
            self.assertEqual(method,"transcode")
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg not installed")
    async def test_automatic_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            sample=Path(directory)/"mpeg2.ts"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=320x240:rate=10","-t","1","-c:v","mpeg2video","-f","mpegts",str(sample)],check=True)
            data,method=await c.prepare(sample.read_bytes(),"mpegts",1)
            self.assertEqual(method,"transcode")
            self.assertEqual(data[4:8],b"ftyp")

    def test_minute_plus_fractional_playlist(self):
        lines=["#EXTM3U","#EXT-X-TARGETDURATION:3"]
        for i in range(29):
            lines.extend(["#EXTINF:2.071,",f"part{i}.ts"])
        lines.append("#EXT-X-ENDLIST")
        refs,duration=c.segments(("\n".join(lines)+"\n").encode(),"https://example.com/clip.m3u8")
        self.assertEqual(len(refs),29)
        self.assertGreater(duration,60)
        self.assertLess(duration,61)
