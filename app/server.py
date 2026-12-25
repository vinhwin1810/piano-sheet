"""The website: the list of songs, the sheet of each one, playback, PDF and Telegram. It never listens to a recording itself:
new songs wait in a queue until worker.py, on a computer with enough memory, writes down what it hears."""
import functools
import logging
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, urlparse

import segno
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware

from . import audio, door, engrave, musicxml, score, store, telegram, words
from .words import say

PUBLIC = Path(__file__).resolve().parent.parent / "public"
FREE = {"/api/me", "/api/session", "/api/leave", "/api/alive"}  # open to everybody
log = logging.getLogger("piano-sheet")
app = FastAPI(title="piano-sheet", docs_url=None, redoc_url=None, openapi_url=None)


class Squeeze(GZipMiddleware):
    """A sheet is a very long SVG, so it is compressed for the phone. Sound, pictures and PDFs already are."""
    async def __call__(self, scope, receive, send):
        packed = scope["type"] != "http" or scope["path"].endswith((".mp3", ".png", "/pdf"))
        await (self.app if packed else super().__call__)(scope, receive, send)


app.add_middleware(Squeeze, minimum_size=1500)


@app.middleware("http")
async def gate(request: Request, call_next):
    """Everybody may see the front page with its piano. Everything in /api, so the songs and Telegram, asks who you are."""
    words.LANG.set("vi" if request.cookies.get("lang") == "vi" else "en")
    path, origin = request.url.path, request.headers.get("origin")
    # Another website open in the same browser may not press any button here.
    if request.method != "GET" and origin and urlparse(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": say("Not allowed.")}, status_code=403)
    word = request.cookies.get(door.COOKIE, "") if path.startswith("/api/") else ""
    try:
        request.state.person = person = await run_in_threadpool(door.who, word) if word else None
        renew = person and path == "/api/me" and await run_in_threadpool(door.stay, word, person)
    except store.StoreError as e:
        return trouble(request, e)
    if path.startswith("/api/") and path not in FREE and not person:
        return JSONResponse({"detail": say("Please sign in first.")}, status_code=401)
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "private, max-age=604800" if path.startswith(("/samples/", "/vendor/")) else "no-cache")
    if renew:
        remember(response, word, request)
    return response


def remember(response: Response, word: str, request: Request) -> None:
    safe = (request.headers.get("origin") or os.environ.get("APP_URL") or "").startswith("https://")
    response.set_cookie(door.COOKIE, word, max_age=door.KEEP, httponly=True, samesite="lax", secure=safe)


@app.exception_handler(store.StoreError)
@app.exception_handler(telegram.TelegramError)
@app.exception_handler(engrave.DrawError)
@app.exception_handler(score.ScoreError)
def trouble(_: Request, e: Exception):
    status = {store.StoreError: 503, engrave.DrawError: 500, score.ScoreError: 422}.get(type(e), 502)
    return JSONResponse({"detail": str(e) or say("This sheet could not be drawn.")}, status_code=status)


class Paper(BaseModel):
    token: str = Field(max_length=6000)


def about(email: str | None) -> dict:
    return {"email": email, "clerk": door.clerk_key(), "site": os.environ.get("APP_URL") or None}


@app.get("/api/me")
def me(request: Request):
    return about(request.state.person and request.state.person["email"])


@app.post("/api/session")
def sign_in(paper: Paper, request: Request, response: Response):
    try:
        word = door.enter(paper.token, (request.scope.get("server") or (None, None))[1])
    except door.Refused as e:
        raise HTTPException(403, str(e)) from e
    remember(response, word, request)
    return about(door.who(word)["email"])


@app.post("/api/leave")
def sign_out(request: Request, response: Response):
    door.leave(request.cookies.get(door.COOKIE, ""))
    response.delete_cookie(door.COOKIE)
    return about(None)


class Settings(BaseModel):
    title: str | None = Field(None, max_length=200)
    time: str = Field("auto", pattern=r"^(auto|2/4|3/4|4/4|6/8|9/8|12/8)$")
    bpm: float | None = Field(None, ge=25, le=320)
    bar_shift: int = Field(0, ge=-12, le=12)
    split: int | None = Field(None, ge=36, le=84)
    transpose: int = Field(0, ge=-6, le=6)
    chords: bool = True


class Wish(BaseModel):
    """A song to transcribe: a YouTube link, or the name of a file that is about to be sent."""
    url: str = Field("", max_length=2000)
    name: str = Field("", max_length=400)


def song_of(song: str) -> dict:
    found = store.db.song(song) if re.fullmatch(r"[0-9a-f]{12}", song) else None
    if not found:
        raise HTTPException(404, say("This piece was not found."))
    return found


@functools.lru_cache(maxsize=6)
def heard_of(song: str) -> dict:
    """What the models heard. It never changes, so it stays at hand for the next change of key or tempo."""
    heard = store.db.heard(song)
    if not heard:
        raise HTTPException(409, say("This piece is still being transcribed."))
    return heard


@app.get("/api/songs")
def songs():
    found = store.db.songs()
    for s in found:
        s["error"] = say(s["error"]) if s.get("error") else None
    return {"songs": found, "awake": store.awake(), "now": time.time()}


@app.post("/api/songs")
def add_song(wish: Wish):
    new = {"id": secrets.token_hex(6), "lang": words.LANG.get()}
    if wish.name:
        row = store.db.add(**new, title=Path(wish.name).stem[:200] or say("Untitled"), status="sending")
        return row | {"put": store.db.upload(row["id"])}
    try:
        url = audio.check_url(wish.url)
    except audio.AudioError as e:
        raise HTTPException(400, str(e)) from e
    return store.db.add(**new, **{"title": say("YouTube video")} | audio.facts(url), url=url, status="waiting")


@app.put("/api/songs/{song}/upload")
async def receive_file(song: str, request: Request):
    """Only when the songs are plain files on this computer. Otherwise the browser sends the file straight to Supabase."""
    if not isinstance(store.db, store.Files) or song_of(song)["status"] != "sending":
        raise HTTPException(404, say("This piece was not found."))
    with tempfile.NamedTemporaryFile() as temp:
        async for piece in request.stream():
            temp.write(piece)
        temp.flush()
        store.db.put(song, "upload", Path(temp.name), "")
    return {}


@app.post("/api/songs/{song}/sent")
def queue_song(song: str):
    """The file has arrived, or a song that went wrong is to be tried once more."""
    info = song_of(song)
    return store.db.change(song, status="waiting", error=None, tries=0) if info["status"] in ("sending", "error") else info


@app.get("/api/songs/{song}")
def one_song(song: str):
    return song_of(song)


@app.delete("/api/songs/{song}")
def remove_song(song: str):
    store.db.remove(song_of(song)["id"])
    return {}


def compose(info: dict, settings: dict) -> tuple[dict, str, list[dict], str, str]:
    title = (settings.get("title") or info["title"]).strip() or info["title"]
    credit = say("As played by {artist}", artist=info["artist"]) if info["artist"] else ""
    built = score.build(heard_of(info["id"]), {k: v for k, v in settings.items() if k != "title"})
    xml, notes = musicxml.write(built, title, credit)
    return built, xml, notes, title, credit


@app.post("/api/songs/{song}/sheet")
def sheet(song: str, settings: Settings, width: int = 1000):
    info, chosen = song_of(song), settings.model_dump()
    built, xml, notes, title, _ = compose(info, chosen)
    if chosen != Settings().model_dump() | info["settings"]:
        store.db.change(song, settings=chosen)
    return {
        "title": title, "pages": engrave.screen(xml, min(max(width, 320), 1600)),
        "notes": notes, "clock": built["clock"], "bpm": built["bpm"], "meter": built["meter"],
        "per_bar": built["per_bar"], "key": built["key_name"], "end": built["end"],
    }


@app.get("/api/songs/{song}/roll")
def roll(song: str):
    """The notes that were heard, in a short form, to draw the picture of a song. A device asks for them only once."""
    notes = [[round(n["start"], 2), round(n["end"] - n["start"], 2), n["pitch"], n["velocity"], int(n.get("left", 0) > 0.5)]
             for n in heard_of(song_of(song)["id"])["notes"]]
    return JSONResponse({"notes": notes}, headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.get("/api/songs/{song}/audio.mp3")
def original(song: str):
    link = store.db.link(song_of(song)["id"])
    return FileResponse(link, media_type="audio/mpeg") if isinstance(link, Path) else RedirectResponse(link)


@app.get("/api/songs/{song}/export/{kind}")
def export(song: str, kind: str):
    info = song_of(song)
    built, xml, notes, title, credit = compose(info, info["settings"])
    if kind == "musicxml":
        data, media = xml.encode(), "application/vnd.recordare.musicxml+xml"
    elif kind == "mid":
        data, media = musicxml.midi(built, notes, title), "audio/midi"
    elif kind == "pdf":
        data, media = engrave.paper(xml, title, credit), "application/pdf"
    else:
        raise HTTPException(404, say("That format is not available."))
    return Response(data, media_type=media, headers={
        "Content-Disposition": f"attachment; filename=\"sheet.{kind}\"; filename*=UTF-8''{quote(file_name(title))}.{kind}"})


class Code(BaseModel):
    token: str = Field(max_length=2000)


class Person(BaseModel):
    id: int | None = None


@app.get("/api/telegram")
def telegram_status(request: Request):
    return telegram.status(request.state.person["email"])


@app.post("/api/telegram")
def telegram_connect(given: Code, request: Request):
    telegram.connect(given.token)
    return telegram.status(request.state.person["email"])


@app.post("/api/telegram/link")
def telegram_link(person: Person, request: Request):
    account = request.state.person["email"]
    telegram.choose(account, person.id) if person.id else telegram.look_for_start(account)
    return telegram.status(account)


@app.post("/api/telegram/unlink")
def telegram_unlink(request: Request):
    telegram.unlink(request.state.person["email"])
    return telegram.status(request.state.person["email"])


@app.post("/api/songs/{song}/telegram")
def telegram_send(song: str, request: Request):
    info, account = song_of(song), request.state.person["email"]
    built, xml, _, title, credit = compose(info, info["settings"])
    facts = say("{key}, {meter}, {bpm} quarter notes per minute", key=built["key_name"], meter=built["meter"], bpm=built["bpm"])
    telegram.send(account, "\n".join(filter(None, [title, facts, info["url"]])), f"{file_name(title)}.pdf", engrave.paper(xml, title, credit))
    return telegram.status(account)


@app.get("/api/phone")
def phone(request: Request):
    """The address of the website as a QR code, to go on with on the phone."""
    site = os.environ.get("APP_URL") or str(request.base_url).rstrip("/")
    return {"url": site, "qr": segno.make(site, error="m").svg_inline(border=0, omitsize=True, svgclass=None, lineclass=None)}


def file_name(title: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title).strip()[:120] or "sheet"


@app.get("/api/alive")
def alive():
    """Called once a day (vercel.json), because a free Supabase project falls asleep after a week without a visit."""
    return check(int(time.time() // 60))


@functools.lru_cache(maxsize=1)
def check(minute: int) -> dict:
    """Milliseconds for one visit to the database and for one short sheet. Everybody may ask, so at most once a minute."""
    marks = [time.perf_counter()]
    store.db.tidy()
    store.db.edit("site", lambda _: {"seen": minute * 60})
    marks.append(time.perf_counter())
    pulse = [0.9 if t % 25 == 0 else 0.01 for t in range(300)]
    scale = [{"start": 0.5 + k / 2, "end": 1 + k / 2, "pitch": p, "velocity": 70} for k, p in enumerate([60, 62, 64, 65, 67, 69, 71, 72])]
    xml, _ = musicxml.write(score.build({"notes": scale, "pulse": {"rate": 50, "beat": pulse, "down": pulse}}), "C")
    pages = engrave.screen(xml, 1000)
    marks.append(time.perf_counter())
    paper = engrave.paper(xml, "C", "")
    marks.append(time.perf_counter())
    took = [round(1000 * (b - a)) for a, b in zip(marks, marks[1:])]
    return {"ok": bool(pages) and paper.startswith(b"%PDF"), **dict(zip(("database", "sheet", "pdf"), took))}


if PUBLIC.is_dir():  # not on Vercel, which serves public/ by itself, before a request gets here
    @app.get("/sso-callback")
    def back_from_google():
        return FileResponse(PUBLIC / "index.html")

    app.mount("/", StaticFiles(directory=PUBLIC, html=True))
