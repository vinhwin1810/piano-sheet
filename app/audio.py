"""Gets the audio from a YouTube link or from a file."""
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import quote, urlparse

from .net import Trouble, web
from .words import say

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
MAX_SECONDS = 20 * 60


class AudioError(Exception):
    """The reason can be shown to the user."""


def check_url(url: str) -> str:
    url = url.strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    if (urlparse(url).hostname or "").lower() not in YOUTUBE_HOSTS:
        raise AudioError(say("Only YouTube links work here. For anything else, download it and choose the file."))
    return url


def facts(url: str) -> dict:
    """Title and channel, to have something to show at once. The video itself is fetched later, by the computer that listens."""
    try:
        answer = web.request("GET", "https://www.youtube.com/oembed?format=json&url=" + quote(url, safe=""), timeout=4)
        found = json.loads(answer.data)
        return {"title": found["title"][:200], "artist": found["author_name"][:200]}
    except (Trouble, ValueError, KeyError, TypeError):
        return {}


def download(url: str, folder: Path) -> tuple[Path, dict]:
    import yt_dlp

    url = check_url(url)

    def too_long(info, *, incomplete=False):
        if info.get("is_live"):
            return say("This video is live, so it cannot be transcribed yet.")
        if (info.get("duration") or 0) > MAX_SECONDS:
            return say("This video is longer than {minutes} minutes.", minutes=MAX_SECONDS // 60)
        return None

    options = {
        "format": "bestaudio/best",
        "outtmpl": str(folder / "download.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "match_filter": too_long,
        "js_runtimes": {"node": {}, "deno": {}},
        "source_address": "0.0.0.0",  # IPv4 only, see net.py
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
            reason = too_long(info)
            if reason:
                raise AudioError(reason)
            info = ydl.process_ie_result(info, download=True)
    except yt_dlp.utils.DownloadError as e:
        message = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
        raise AudioError(say("YouTube refused this video: {why}", why=message[:300])) from e
    files = [f for f in folder.glob("download.*") if f.suffix != ".part"]
    if not files:
        raise AudioError(say("The audio of this video could not be downloaded."))
    return files[0], {
        "title": info.get("title") or say("Untitled"),
        "artist": info.get("uploader") or "",
        "url": info.get("webpage_url") or url,
    }


def duration(path: Path) -> float:
    run = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True)
    data = json.loads(run.stdout or "{}")
    if not data.get("streams"):
        raise AudioError(say("This file has no sound, or is not video or audio."))
    return float(data.get("format", {}).get("duration") or 0)


def normalise(source: Path, folder: Path) -> tuple[Path, Path]:
    """Returns (wav for the models, mp3 for the browser)."""
    if duration(source) > MAX_SECONDS:
        raise AudioError(say("This file is longer than {minutes} minutes.", minutes=MAX_SECONDS // 60))
    wav, mp3 = folder / "audio.wav", folder / "audio.mp3"
    run = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(source),
         "-map", "0:a:0", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(wav),
         "-map", "0:a:0", "-ar", "44100", "-ac", "2", "-b:a", "128k", str(mp3)],
        capture_output=True, text=True)
    if run.returncode or not wav.exists():
        raise AudioError(say("This file could not be read: {why}", why=run.stderr[-300:]))
    return wav, mp3
