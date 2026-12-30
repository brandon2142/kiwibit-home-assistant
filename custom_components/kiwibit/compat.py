"""Bounded, on-demand H.264 MP4 conversion of ordinary MPEG-TS recordings."""
import asyncio
import os
import json
import shutil
import tempfile
from urllib.parse import urljoin
from .media_relay import RelayError, fetch, media_url

MAX_INPUT = 48*1024*1024
MAX_OUTPUT = 48*1024*1024
MAX_SEGMENTS = 45
MAX_SECONDS = 75

def segments(data, base):
    try:
        lines = data.decode("utf-8-sig").splitlines()
        lines = [l.strip() for l in lines if l.strip()]
        if not lines or lines[0] != "#EXTM3U" or "#EXT-X-ENDLIST" not in lines:
            raise ValueError()
        out=[]; duration=0; pending=False
        for line in lines[1:]:
            if line.startswith("#EXTINF:"):
                seconds=float(line.split(":",1)[1].split(",",1)[0])
                if not 0 < seconds <= MAX_SECONDS or pending: raise ValueError()
                duration+=seconds; pending=True
            elif line.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:")):
                if line != "#EXT-X-KEY:METHOD=NONE": raise ValueError()
            elif line.startswith(("#EXT-X-BYTERANGE", "#EXT-X-MAP", "#EXT-X-STREAM-INF",
                                  "#EXT-X-I-FRAME-STREAM-INF", "#EXT-X-DISCONTINUITY",
                                  "#EXT-X-DEFINE", "#EXT-X-GAP", "#EXT-X-PART")):
                # A discontinuity sequence header by itself is harmless.
                if not line.startswith("#EXT-X-DISCONTINUITY-SEQUENCE:"): raise ValueError()
            elif not line.startswith("#"):
                url=urljoin(base,line)
                if not pending or not media_url(url): raise ValueError()
                out.append(url); pending=False
        if pending or not 0 < len(out) <= MAX_SEGMENTS or duration > MAX_SECONDS:
            raise ValueError()
        return out, duration
    except (ValueError,UnicodeError):
        raise RelayError("unsupported_compat_playlist") from None

async def run_process(command, timeout, capture=False):
    proc=await asyncio.create_subprocess_exec(*command,
        stdout=asyncio.subprocess.PIPE if capture else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL)
    try:
        out,_=await asyncio.wait_for(proc.communicate(),timeout)
        return proc.returncode,out
    except (asyncio.TimeoutError,asyncio.CancelledError):
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise

async def can_remux(source,fmt):
    probe=await asyncio.to_thread(shutil.which,"ffprobe")
    if not probe: return False
    try:
        code,out=await run_process([probe,"-v","error","-protocol_whitelist","file,pipe",
            "-f",fmt,"-select_streams","v:0","-show_entries",
            "stream=codec_name,pix_fmt,profile,level,width,height","-of","json",source],8,True)
        if code or len(out)>16384: return False
        v=json.loads(out)["streams"][0]
        return (v.get("codec_name")=="h264" and v.get("pix_fmt")=="yuv420p"
            and v.get("profile") in ("Baseline","Constrained Baseline","Main","High")
            and 0 < v.get("level",0) <= 42 and 0 < v.get("width",0) <= 1920
            and 0 < v.get("height",0) <= 1080)
    except (OSError,asyncio.TimeoutError,ValueError,IndexError,KeyError,TypeError):
        return False

async def prepare(data,fmt,seconds,force=False):
    binary=await asyncio.to_thread(shutil.which,"ffmpeg")
    if not binary: raise RelayError("ffmpeg_unavailable")
    # Only bounded local inputs; FFmpeg never receives a remote URL.
    with tempfile.TemporaryDirectory(prefix="kiwibit-") as folder:
        source=os.path.join(folder,"input")
        dest=os.path.join(folder,"output.mp4")
        def save():
            with open(source,"wb") as f: f.write(data)
        await asyncio.to_thread(save)
        base=[binary,"-nostdin","-hide_banner","-loglevel","error","-y",
             "-protocol_whitelist","file,pipe","-threads","1","-f",fmt,"-i",source,
             "-map","0:v:0","-map","0:a:0?","-sn","-dn",
             "-t",str(min(MAX_SECONDS,max(1,seconds+1)))]
        tail=["-c:a","aac","-b:a","96k","-movflags","+faststart",
              "-fs",str(MAX_OUTPUT),dest]
        def read():
            with open(dest,"rb") as f: return f.read(MAX_OUTPUT+1)
        try:
            if not force and await can_remux(source,fmt):
                try:
                    code,_=await run_process(base+["-c:v","copy"]+tail,15)
                    if code==0:
                        result=await asyncio.to_thread(read)
                        if 0 < len(result) < MAX_OUTPUT and result[4:8]==b"ftyp":
                            return result,"remux"
                except (OSError,asyncio.TimeoutError):
                    pass
            code,_=await run_process(base+["-vf",r"scale=w=min(1280\,iw):h=-2,format=yuv420p",
                 "-c:v","libx264","-preset","ultrafast","-crf","23","-maxrate","4M","-bufsize","8M","-threads","2"]+tail,80)
            if code: raise RelayError("conversion_failed")
            result=await asyncio.to_thread(read)
        except asyncio.TimeoutError:
            raise RelayError("conversion_timeout") from None
        except OSError:
            raise RelayError("conversion_failed") from None
        if not 0 < len(result) < MAX_OUTPUT or result[4:8]!=b"ftyp":
            raise RelayError("conversion_failed")
        return result,"transcode"

async def transcode(data,fmt,seconds):
    return (await prepare(data,fmt,seconds,force=True))[0]

async def convert(url,force=False):
    data,typ,base,status,_=await fetch(url,"video")
    if status!=200: raise RelayError("partial_recording")
    if typ=="video/mp4" and len(data)<=MAX_INPUT:
        return await prepare(data,"mov",MAX_SECONDS,force)
    if typ!="application/vnd.apple.mpegurl": raise RelayError("unsupported_compat_media")
    refs,seconds=segments(data,base)
    chunks=[]; size=0
    for i in range(0,len(refs),2):
        batch=await asyncio.gather(*(fetch(ref,"child") for ref in refs[i:i+2]),return_exceptions=True)
        for response in batch:
            if isinstance(response,BaseException): raise response
            data,typ,_,status,_=response
            if typ!="video/mp2t" or status!=200: raise RelayError("unsupported_compat_segment")
            size+=len(data)
            if size>MAX_INPUT: raise RelayError("compat_recording_too_large")
            chunks.append(data)
    return await prepare(b"".join(chunks),"mpegts",seconds,force)
