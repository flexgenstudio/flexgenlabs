import os, glob, shutil, tempfile, threading
from urllib.parse import urlparse
import yt_dlp
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

# Set ALLOWED_ORIGIN to your blog, e.g. https://myblog.blogspot.com
ORIGINS = [o.strip().rstrip("/") for o in os.getenv("ALLOWED_ORIGIN", "*").split(",")]
HOSTS = ("youtube.com", "youtu.be", "tiktok.com", "facebook.com", "fb.watch",
         "instagram.com", "x.com", "twitter.com", "pinterest.com", "pin.it")
MAX_BYTES = 200 * 1024 * 1024
MAX_SECONDS = 15 * 60
slots = threading.Semaphore(2)

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET"])

def allowed(url: str) -> bool:
    p = urlparse(url)
    h = (p.hostname or "").lower()
    return p.scheme in ("http", "https") and any(h == d or h.endswith("." + d) for d in HOSTS)

@app.get("/")
def health():
    return {"ok": True}

@app.get("/download")
def download(url: str = Query(..., max_length=2000), q: int = Query(1080, ge=144, le=2160)):
    if not allowed(url):
        raise HTTPException(400, "This link is not supported.")
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Server is busy. Try again in a minute.")
    tmp = tempfile.mkdtemp()
    ok = False
    try:
        opts = {
            "outtmpl": os.path.join(tmp, "video.%(ext)s"),
            "format": "bv*+ba/b",
            "format_sort": [f"res:{q}", "vcodec:h264", "acodec:aac"],
            "merge_output_format": "mp4",
            "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
            "noplaylist": True,
            "playlist_items": "1",
            "max_filesize": MAX_BYTES,
            "match_filter": yt_dlp.utils.match_filter_func(f"!is_live & duration<=?{MAX_SECONDS}"),
            "allowed_extractors": ["default", "-generic"],
            "socket_timeout": 30,
            "quiet": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
        files = glob.glob(os.path.join(tmp, "video.mp4"))
        if not files or os.path.getsize(files[0]) > MAX_BYTES:
            raise HTTPException(422, "Video is too long or too large, or has no MP4.")
        ok = True
        return FileResponse(files[0], media_type="video/mp4", filename="video.mp4",
                            background=BackgroundTask(shutil.rmtree, tmp, True))
    except yt_dlp.utils.DownloadError as e:
        print(e)
        raise HTTPException(422, "Could not download. The post may be private, or the site blocked the server.")
    finally:
        slots.release()
        if not ok:
            shutil.rmtree(tmp, ignore_errors=True)
