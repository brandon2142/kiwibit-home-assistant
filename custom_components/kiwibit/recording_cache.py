"""Private, time- and size-limited cache for prepared recordings."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

TTL=86400
MAX_FILE=48*1024*1024
MAX_TOTAL=256*1024*1024
MAX_FILES=64
NAME=re.compile(r"(\d{10})-[a-f0-9]{64}-(auto|force)\.mp4\Z")

def cache_key(entry,serial,trace,timestamp,force=False):
    digest=hashlib.sha256(json.dumps([entry,serial,trace],separators=(",",":")).encode()).hexdigest()
    return f"{int(timestamp)}-{digest}-{'force' if force else 'auto'}.mp4"

class DiskCache:
    def __init__(self,root):
        self.root=Path(root)
        self.lock=asyncio.Lock()

    def _valid(self,name):
        m=NAME.fullmatch(name or "")
        return bool(m and time.time()-TTL < int(m[1]) <= time.time()+60)

    def _prune(self):
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        files=[]
        for path in self.root.iterdir():
            if path.is_symlink() or not path.is_file(): continue
            if NAME.fullmatch(path.name):
                info=path.stat()
                if not self._valid(path.name) or not 0<info.st_size<MAX_FILE:
                    path.unlink(missing_ok=True)
                else: files.append((int(path.name[:10]),info.st_mtime,info.st_size,path))
            elif path.name.startswith(".kiwibit-") and time.time()-path.stat().st_mtime>3600:
                path.unlink(missing_ok=True)
        total=0; count=0
        for _,_,size,path in sorted(files,reverse=True):
            total+=size; count+=1
            if total>MAX_TOTAL or count>MAX_FILES: path.unlink(missing_ok=True)

    async def prune(self):
        async with self.lock:
            try: await asyncio.to_thread(self._prune)
            except OSError: pass

    def _get(self,key,read):
        if not self._valid(key): return None
        p=self.root/key
        if p.is_symlink() or not p.is_file(): return None
        if not 0<p.stat().st_size<MAX_FILE: return None
        if not read: return True
        with p.open("rb") as f: data=f.read(MAX_FILE+1)
        return data if 0<len(data)<MAX_FILE and data[4:8]==b"ftyp" else None

    async def get(self,key,read=True):
        async with self.lock:
            try: return await asyncio.to_thread(self._get,key,read)
            except OSError: return None

    def _put(self,key,data):
        if not self._valid(key) or not 0<len(data)<MAX_FILE or data[4:8]!=b"ftyp": return
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(prefix=".kiwibit-",dir=self.root)
        try:
            with os.fdopen(fd,"wb") as f: f.write(data)
            os.replace(tmp,self.root/key)
            self._prune()
        finally:
            if os.path.exists(tmp): os.unlink(tmp)

    async def put(self,key,data):
        async with self.lock:
            try: await asyncio.to_thread(self._put,key,data)
            except OSError: pass
