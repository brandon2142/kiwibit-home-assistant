"""Private, signed-path relay for Kiwibit recordings, with bounded public HTTPS fetches."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import ipaddress
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import aiohttp
from aiohttp import web
from aiohttp.abc import AbstractResolver
from yarl import URL
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.http.auth import async_sign_path

KEY = "kiwibit_media_relay"
PREFIX = "/api/kiwibit/media/"
TTL = 600
MAX_ITEMS = 1000
MAX_BODY = 32 * 1024 * 1024
MAX_IMAGE = 5 * 1024 * 1024
MAX_PLAYLIST = 512 * 1024
HEADERS = {"Cache-Control":"private, no-store", "Referrer-Policy":"no-referrer",
           "X-Content-Type-Options":"nosniff", "Content-Security-Policy":"default-src 'none'; sandbox"}
URI = re.compile(r'(?<![\w-])URI="([^"\r\n]+)"')
RANGE = re.compile(r"bytes=(\d{0,12})-(\d{0,12})\Z")
DNS_NAME = re.compile(r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z",re.I)


class RelayError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def media_url(value):
    """Only HTTPS DNS names; actual resolved addresses are revalidated at connect."""
    if not isinstance(value,str) or not 0 < len(value) <= 16384 or any(ord(c)<33 for c in value):
        return None
    try:
        parts=urlsplit(value)
        host=parts.hostname or ""
        if (parts.scheme!="https" or parts.username is not None or parts.password is not None
            or parts.port not in (None,443) or not DNS_NAME.fullmatch(host)
            or parts.fragment or "\\" in value or host.endswith((".local",".internal",".localhost",".home",".lan"))):
            return None
        if URL(value,encoded=True).host != host:
            return None
        return value
    except (ValueError,UnicodeError):
        return None


class PublicResolver(AbstractResolver):
    async def resolve(self,host,port=0,family=socket.AF_INET):
        infos = await asyncio.get_running_loop().getaddrinfo(host,port,family=family,
                                                                       type=socket.SOCK_STREAM)
        result=[]
        for fam,typ,proto,_,addr in infos:
            ip=ipaddress.ip_address(addr[0])
            if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
                # Fail closed even for a mixed public/private answer.
                raise OSError("Non-public DNS answer")
            if isinstance(ip,ipaddress.IPv6Address) and (ip.ipv4_mapped or ip.sixtofour or ip.teredo):
                raise OSError("Unsupported transition address")
            result.append({"hostname":host,"host":str(ip),"port":port,"family":fam,
                           "proto":proto,"flags":socket.AI_NUMERICHOST})
        if not result:
            raise OSError("No public DNS answer")
        return result
    async def close(self):
        pass


def classify(data, content_type=""):
    if data.startswith(b"#EXTM3U") or data.startswith(b"\xef\xbb\xbf#EXTM3U"):
        return "application/vnd.apple.mpegurl"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"RIFF") and data[8:12]==b"WEBP":
        return "image/webp"
    if len(data)>8 and data[4:8] in (b"ftyp",b"styp",b"moof",b"sidx",b"mdat"):
        return "video/mp4"
    if data[:1]==b"G" and (len(data)<189 or data[188:189]==b"G"):
        return "video/mp2t"
    if data.startswith(b"ID3") or (len(data)>1 and data[0]==0xff and data[1]&0xf0==0xf0):
        return "audio/aac"
    if data.startswith(b"WEBVTT"):
        return "text/vtt"
    # Binary encrypted HLS segments/keys and byte ranges have no usable magic.
    if content_type in {"video/mp4","video/mp2t","video/mpeg","audio/mp4","audio/aac","application/octet-stream","binary/octet-stream"}:
        return content_type if content_type!="binary/octet-stream" else "application/octet-stream"
    if len(data)==16:
        return "application/octet-stream"
    return None


async def fetch(url, kind, byte_range=None):
    """GET bounded bytes; no account cookies, auth headers, system proxy or private targets."""
    if not media_url(url):
        raise RelayError("invalid_media_url")
    lim=MAX_IMAGE if kind=="image" else MAX_BODY
    headers={"Accept":"*/*","Accept-Encoding":"identity"}
    if byte_range:
        if not RANGE.fullmatch(byte_range) or byte_range=="bytes=-":
            raise RelayError("invalid_range")
        headers["Range"]=byte_range
    connector=aiohttp.TCPConnector(resolver=PublicResolver(),use_dns_cache=False,limit=2,family=socket.AF_INET)
    try:
        async with aiohttp.ClientSession(connector=connector,cookie_jar=aiohttp.DummyCookieJar(),
                trust_env=False,auto_decompress=False,timeout=aiohttp.ClientTimeout(total=25,connect=8)) as session:
            for _ in range(5):
                if not media_url(url):
                    raise RelayError("invalid_redirect")
                async with session.get(URL(url,encoded=True),headers=headers,allow_redirects=False) as resp:
                    if resp.status in (301,302,303,307,308):
                        location=resp.headers.get("Location")
                        if not location: raise RelayError("redirect_missing_location")
                        url=urljoin(url,location); continue
                    if resp.status not in (200,206):
                        raise RelayError("upstream_"+str(resp.status))
                    if resp.headers.get("Content-Encoding","identity").lower()!="identity":
                        raise RelayError("unsupported_encoding")
                    if resp.content_length is not None and resp.content_length>lim:
                        raise RelayError("media_too_large")
                    data=bytearray()
                    async for chunk in resp.content.iter_chunked(65536):
                        data.extend(chunk)
                        if len(data)>lim: raise RelayError("media_too_large")
                    typ=classify(bytes(data),resp.content_type)
                    if kind=="image" and typ not in ("image/jpeg","image/png","image/webp"):
                        raise RelayError("invalid_image")
                    if kind in ("video","child") and typ not in ("application/vnd.apple.mpegurl","video/mp4","video/mp2t","video/mpeg","audio/mp4","audio/aac","application/octet-stream","text/vtt"):
                        raise RelayError("invalid_video")
                    if typ=="application/vnd.apple.mpegurl" and len(data)>MAX_PLAYLIST:
                        raise RelayError("playlist_too_large")
                    return bytes(data),typ,url,resp.status,resp.headers.get("Content-Range")
            raise RelayError("redirect_limit")
    except RelayError:
        raise
    except (aiohttp.ClientError,asyncio.TimeoutError,OSError,ValueError):
        raise RelayError("media_connection_failed") from None


def rewrite_playlist(data, base, make_url):
    """Rewrite every media URI to a new authenticated path, never forward raw URLs."""
    try:
        text=data.decode("utf-8-sig")
    except UnicodeError:
        raise RelayError("invalid_playlist") from None
    if not text.startswith("#EXTM3U"):
        raise RelayError("invalid_playlist")
    if any(x in text for x in ("#EXT-X-DEFINE","#EXT-X-CONTENT-STEERING","{$")):
        raise RelayError("unsupported_playlist_features")
    count=0
    def convert(value):
        nonlocal count
        count+=1
        if count>300: raise RelayError("playlist_reference_limit")
        url=urljoin(base,value)
        if not media_url(url): raise RelayError("invalid_playlist_uri")
        return make_url(url)
    out=[]
    for line in text.splitlines():
        line=line.strip()
        if line.startswith("#"):
            # Avoid forwarding metadata containing arbitrary external URLs.
            if line.startswith(("#EXT-X-SESSION-DATA","#EXT-X-DATERANGE")): continue
            line=URI.sub(lambda m:'URI="'+convert(m.group(1))+'"',line)
            if re.search(r'(?<![\w-])URI=(?!")',line): raise RelayError("invalid_playlist_uri")
            out.append(line)
        elif line:
            out.append(convert(line))
    return ("\n".join(out)+"\n").encode()


@dataclass
class Item:
    upstream:str
    kind:str
    user_id:str
    entry_id:str
    expires:float
    cache_key:str|None=None
    force:bool=False


class Relay:
    def __init__(self,hass):
        self.hass=hass; self.items={}; self.reverse={}; self.gate=asyncio.Semaphore(3)
        self.last={}; self.compat_lock=asyncio.Lock(); self.compat_cache={}
        from .recording_cache import DiskCache
        self.disk=DiskCache(hass.config.path("kiwibit_recording_cache")) if hass is not None else None
    def prune(self):
        now=time.monotonic()
        for handle,item in list(self.items.items()):
            if item.expires<=now: self.items.pop(handle,None)
        self.reverse={k:v for k,v in self.reverse.items() if v in self.items}
        self.compat_cache={k:v for k,v in self.compat_cache.items() if k in self.items}
    def issue(self,url,kind,user_id,entry_id,refresh_token_id=None,expires=None,cache_key=None,force=False):
        if not media_url(url): return None
        self.prune()
        key=(url,kind,user_id,entry_id,cache_key,force)
        handle=self.reverse.get(key)
        if handle is None:
            if len(self.items)>=MAX_ITEMS: raise RelayError("relay_capacity")
            handle=uuid4().hex; self.reverse[key]=handle
            self.items[handle]=Item(url,kind,user_id,entry_id,expires or time.monotonic()+TTL,cache_key,force)
        item=self.items[handle]
        end=min(item.expires,expires) if expires is not None else item.expires
        if end-time.monotonic()<30:
            self.items.pop(handle,None);self.reverse.pop(key,None)
            return self.issue(url,kind,user_id,entry_id,refresh_token_id,expires,cache_key,force) if expires is None else None
        path=PREFIX+handle+("/media.mp4" if kind=="compat" else "/media.m3u8" if kind=="video" and urlsplit(url).path.lower().endswith(".m3u8") else "/media")
        return async_sign_path(self.hass,path,timedelta(seconds=max(1,int(end-time.monotonic()))),
                               refresh_token_id=refresh_token_id)
    def clear_entry(self,entry_id):
        self.items={k:v for k,v in self.items.items() if v.entry_id!=entry_id}
        self.prune()
    async def prepare(self,url,key,force=False):
        from .compat import convert
        started=time.monotonic()
        cached=await self.disk.get(key) if self.disk and key else None
        if cached is not None:
            self.last["compat"]={"ok":True,"type":"video/mp4","bytes":len(cached),"method":"disk_cache","seconds":round(time.monotonic()-started,2)}
            return cached
        async with self.compat_lock:
            cached=await self.disk.get(key) if self.disk and key else None
            if cached is not None:
                self.last["compat"]={"ok":True,"type":"video/mp4","bytes":len(cached),"method":"disk_cache","seconds":round(time.monotonic()-started,2)}
                return cached
            try:
                async with self.gate:
                    result,method=await asyncio.wait_for(convert(url,force),timeout=125)
            except asyncio.TimeoutError:
                raise RelayError("conversion_timeout") from None
            if self.disk and key: await self.disk.put(key,result)
            self.last["compat"]={"ok":True,"type":"video/mp4","bytes":len(result),"method":method,"seconds":round(time.monotonic()-started,2)}
            self.last["last_preparation"]=dict(self.last["compat"])
            return result

    async def compatible(self,handle,item):
        if handle in self.compat_cache:
            data=self.compat_cache[handle]
            self.last["compat"]={"ok":True,"type":"video/mp4","bytes":len(data),"method":"memory_cache"}
        else:
            data=await self.prepare(item.upstream,item.cache_key,item.force)
            if handle not in self.items: raise RelayError("expired_recording")
            self.compat_cache.clear()
            self.compat_cache[handle]=data
        return data,"video/mp4",item.upstream,200,None

    async def read(self,item,range_header):
        async with self.gate:
            try:
                data,typ,base,status,content_range=await fetch(item.upstream,item.kind,range_header)
                self.last[item.kind]={"ok":True,"type":typ,"bytes":len(data)}
                return data,typ,base,status,content_range
            except RelayError as e:
                self.last[item.kind]={"ok":False,"error":e.code}
                raise


class MediaView(HomeAssistantView):
    url=PREFIX+"{handle}/{name}"
    name="api:kiwibit:recording_media"
    requires_auth=True
    def __init__(self,relay): self.relay=relay
    async def get(self,request,handle,name):
        user=request.get("hass_user")
        if not user or not user.is_admin:
            raise web.HTTPForbidden()
        item=self.relay.items.get(handle)
        if not item or item.user_id!=user.id or item.expires<=time.monotonic():
            raise web.HTTPNotFound()
        if name not in ("media","media.m3u8","media.mp4") or (name=="media.mp4")!=(item.kind=="compat"):
            raise web.HTTPNotFound()
        byte_range=request.headers.get("Range")
        try:
            data,typ,base,status,content_range=await (self.relay.compatible(handle,item) if item.kind=="compat" else self.relay.read(item,byte_range))
            headers=dict(HEADERS)
            if item.kind=="compat": headers["Accept-Ranges"]="bytes"
            if typ=="application/vnd.apple.mpegurl":
                if status!=200: raise RelayError("partial_playlist")
                def child(url):
                    result=self.relay.issue(url,"child",user.id,item.entry_id,
                                            request.get("hass_refresh_token_id"),item.expires)
                    if not result: raise RelayError("expired_playlist")
                    return result
                data=rewrite_playlist(data,base,child)
            elif status==206:
                if not content_range or not re.fullmatch(r"bytes \d+-\d+/(?:\d+|\*)",content_range):
                    raise RelayError("invalid_content_range")
                headers["Content-Range"]=content_range
                headers["Accept-Ranges"]="bytes"
            elif byte_range:
                # Some cloud hosts ignore Range; fulfill a valid range locally.
                m=RANGE.fullmatch(byte_range)
                if not m: raise RelayError("invalid_range")
                a,b=m.groups(); total=len(data)
                start=int(a) if a else max(0,total-int(b)); end=min(total-1,int(b)) if a and b else total-1
                if start>end or start>=total: raise web.HTTPRequestRangeNotSatisfiable()
                data=data[start:end+1];status=206
                headers["Content-Range"]=f"bytes {start}-{end}/{total}"
                headers["Accept-Ranges"]="bytes"
            return web.Response(body=data,status=status,content_type=typ,headers=headers)
        except RelayError as e:
            self.relay.last[item.kind]={"ok":False,"error":e.code}
            return web.Response(status=502,text=e.code,headers=HEADERS)
    async def head(self,request,handle,name):
        return await self.get(request,handle,name)


def register(hass):
    if KEY not in hass.data:
        relay=hass.data[KEY]=Relay(hass)
        hass.http.register_view(MediaView(relay))
