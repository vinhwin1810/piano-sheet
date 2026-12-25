"""Where everything is kept: the songs, who is signed in, and small notes such as the Telegram link.

Two keepers with the same functions. With SUPABASE_URL set it is the database and private file storage that the website and
the listening computer share. Without it, it is plain files in data/, which is enough to run the whole app on one computer.
"""
import base64
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from urllib3.util import Retry, Timeout

from .net import Trouble, web
from .words import say

DAY = 86400
QUIET = 60  # seconds without a word from the listening computer before it counts as switched off
STUCK = 120  # seconds without a word about a song before it goes back in the queue
TRIES = 3
INTERRUPTED = "This was interrupted. Please transcribe it again."
BLANK = {"artist": "", "url": None, "step": "", "step_start": None, "step_seconds": 0, "error": None, "duration": None,
         "settings": {}, "lang": "en"}
log = logging.getLogger("piano-sheet")


class StoreError(Exception):
    """The songs could not be reached. The reason can be shown to the user."""


class Files:
    """data/songs/<id>/ holds song.json, heard.json, audio.mp3, and the uploaded file until it has been listened to."""

    def __init__(self, root: Path):
        self.root = root

    @contextlib.contextmanager
    def _alone(self):
        """One change at a time, also between the website and the worker, which are separate programs."""
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "lock").open("w") as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            yield

    def _read(self, path: Path):
        return json.loads(path.read_text()) if path.exists() else None

    def _write(self, path: Path, value) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False) as temp:  # only this user can read it
            json.dump(value, temp, ensure_ascii=False)
        Path(temp.name).replace(path)

    def _folder(self, song: str) -> Path:
        return self.root / "songs" / song

    def songs(self) -> list[dict]:
        found = [self._read(p) for p in self.root.glob("songs/*/song.json")]
        return sorted(filter(None, found), key=lambda s: -s["created"])

    def song(self, song: str) -> dict | None:
        return self._read(self._folder(song) / "song.json")

    def add(self, **song) -> dict:
        new = {**BLANK, "created": time.time(), "tries": 0, "claimed": 0, **song}
        self._write(self._folder(song["id"]) / "song.json", new)
        return new

    def change(self, song: str, heard: dict | None = None, **changes) -> dict | None:
        with self._alone():
            old = self.song(song)
            if not old:
                return None
            if heard:
                self._write(self._folder(song) / "heard.json", heard)
            self._write(self._folder(song) / "song.json", old | changes)
            return old | changes

    def remove(self, song: str) -> None:
        shutil.rmtree(self._folder(song), ignore_errors=True)

    def heard(self, song: str) -> dict | None:
        return self._read(self._folder(song) / "heard.json")

    def take(self) -> dict | None:
        now = time.time()
        self.edit("worker", lambda _: {"seen": now})
        for s in reversed(self.songs()):
            silent = s["status"] == "working" and s["claimed"] < now - STUCK
            if silent and s["tries"] >= TRIES:
                self.change(s["id"], status="error", step="", error=INTERRUPTED)
            elif silent or s["status"] == "waiting":
                return self.change(s["id"], status="working", step="wait", step_start=now, step_seconds=0, claimed=now, tries=s["tries"] + 1)
        return None

    def wanted(self, song: str) -> bool:
        now = time.time()
        self.edit("worker", lambda _: {"seen": now})
        return (self.song(song) or {}).get("status") == "working" and bool(self.change(song, claimed=now))

    def upload(self, song: str) -> str:
        return f"/api/songs/{song}/upload"

    def link(self, song: str) -> str | Path:
        return self._folder(song) / "audio.mp3"

    def put(self, song: str, name: str, source: Path, kind: str) -> None:
        shutil.copyfile(source, self._folder(song) / name)

    def fetch(self, song: str, name: str, target: Path) -> None:
        shutil.copyfile(self._folder(song) / name, target)

    def drop(self, song: str, *names: str) -> None:
        for name in names:
            (self._folder(song) / name).unlink(missing_ok=True)

    def note(self, name: str) -> dict:
        return (self._read(self.root / "notes.json") or {}).get(name, {})

    def edit(self, name: str, change) -> dict:
        with self._alone():
            notes = self._read(self.root / "notes.json") or {}
            notes[name] = change(notes.get(name, {}))
            self._write(self.root / "notes.json", notes)
        return notes[name]

    def _sessions(self, change) -> None:
        with self._alone():
            now = change(self._read(self.root / "sessions.json") or {})
            self._write(self.root / "sessions.json", {k: v for k, v in now.items() if v["until"] > time.time()})

    def session(self, mark: str) -> dict | None:
        return (self._read(self.root / "sessions.json") or {}).get(mark)

    def remember(self, mark: str, email: str, until: float) -> None:
        self._sessions(lambda all_: all_ | {mark: {"email": email, "until": until}})

    def forget(self, mark: str) -> None:
        self._sessions(lambda all_: {k: v for k, v in all_.items() if k != mark})

    def tidy(self) -> None:
        self._sessions(lambda all_: all_)
        for s in self.songs():
            if s["status"] == "sending" and s["created"] < time.time() - DAY:
                self.remove(s["id"])


class Supabase:
    """Tables and rules are in supabase/migrations. APP_KEY is what opens them, so it never goes to the browser."""
    FIELDS = "id,title,artist,url,status,step,step_start,step_seconds,error,duration,settings,lang,created"
    AGAIN = Retry(total=2, backoff_factor=0.3, allowed_methods=None, respect_retry_after_header=False)  # an idle connection may have been cut

    def __init__(self, url: str, key: str, app_key: str):
        self.url, self.keys = url.rstrip("/"), {"apikey": key, "x-app-key": app_key}

    def _ask(self, method: str, path: str, body=None, again: bool = True, **headers):
        headers = self.keys | {name.replace("_", "-"): value for name, value in headers.items()}
        if isinstance(body, (dict, list)):
            body, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        try:
            answer = web.request(method, self.url + path, body=body, headers=headers, timeout=Timeout(connect=6, read=60),
                                 retries=self.AGAIN if again else False)
        except Trouble as e:
            raise StoreError(say("Your songs could not be reached. Check the connection and try again.")) from e
        if answer.status == 540:
            raise StoreError(say("The database is asleep. Open supabase.com, choose this project and press Restore."))
        if answer.status >= 400:
            log.error("Supabase said %s to %s %s: %s", answer.status, method, path.split("?")[0], answer.data[:300])
            raise StoreError(say("Your songs could not be reached. Check the connection and try again."))
        return answer.data

    def _rows(self, method: str, path: str, body=None, prefer: str = "", again: bool = True) -> list[dict]:
        """Rows of a table. Times are seconds since 1970 in the app and real timestamps in the database."""
        if body:
            body = {k: datetime.fromtimestamp(v, UTC).isoformat() if k in ("created", "step_start", "until") and v else v for k, v in body.items()}
        rows = json.loads(self._ask(method, f"/rest/v1/{path}", body, again, Prefer=f"return=representation{prefer}") or "[]")
        for row in rows:
            for k in ("created", "step_start", "until"):
                if row.get(k):
                    row[k] = datetime.fromisoformat(row[k]).timestamp()
        return rows

    def songs(self) -> list[dict]:
        return self._rows("GET", f"songs?select={self.FIELDS}&order=created.desc")

    def song(self, song: str) -> dict | None:
        return next(iter(self._rows("GET", f"songs?select={self.FIELDS}&id=eq.{song}")), None)

    def add(self, **song) -> dict:
        return self._rows("POST", f"songs?select={self.FIELDS}&on_conflict=id", song, ",resolution=merge-duplicates")[0]

    def change(self, song: str, **changes) -> dict | None:
        return next(iter(self._rows("PATCH", f"songs?select={self.FIELDS}&id=eq.{song}", changes)), None)

    def remove(self, song: str) -> None:
        self.drop(song, "audio.mp3", "upload")
        self._rows("DELETE", f"songs?select=id&id=eq.{song}")

    def heard(self, song: str) -> dict | None:
        return next((row["heard"] for row in self._rows("GET", f"songs?select=heard&id=eq.{song}")), None)

    def take(self) -> dict | None:
        return next(iter(self._rows("POST", "rpc/take_song", {}, again=False)), None)

    def wanted(self, song: str) -> bool:
        return json.loads(self._ask("POST", "/rest/v1/rpc/still_wanted", {"song": song}))

    def upload(self, song: str) -> str:
        """An address where the browser may put one file, without passing through the website, which takes 4.5 MB at most."""
        return self.url + "/storage/v1" + json.loads(self._ask("POST", f"/storage/v1/object/upload/sign/songs/{song}/upload", {}, x_upsert="true"))["url"]

    def link(self, song: str) -> str | Path:
        return self.url + "/storage/v1" + json.loads(self._ask("POST", f"/storage/v1/object/sign/songs/{song}/audio.mp3", {"expiresIn": 6 * 3600}))["signedURL"]

    def put(self, song: str, name: str, source: Path, kind: str) -> None:
        self._ask("POST", f"/storage/v1/object/songs/{song}/{name}", source.read_bytes(), Content_Type=kind, x_upsert="true")

    def fetch(self, song: str, name: str, target: Path) -> None:
        target.write_bytes(self._ask("GET", f"/storage/v1/object/authenticated/songs/{song}/{name}"))

    def drop(self, song: str, *names: str) -> None:
        self._ask("DELETE", "/storage/v1/object/songs", {"prefixes": [f"{song}/{name}" for name in names]})

    def note(self, name: str) -> dict:
        return self._note(name)[0]

    def _note(self, name: str) -> tuple[dict, int]:
        row = next(iter(self._rows("GET", f"notes?select=value,version&name=eq.{name}")), None)
        return (row["value"], row["version"]) if row else ({}, 0)

    def edit(self, name: str, change) -> dict:
        """Two servers may change the same note at once. The one that finds a newer version starts over from that."""
        for _ in range(6):
            old, version = self._note(name)
            new = {"name": name, "value": change(old), "version": version + 1}
            saved = (self._rows("PATCH", f"notes?select=name&name=eq.{name}&version=eq.{version}", new) if version else
                     self._rows("POST", "notes?select=name&on_conflict=name", new, ",resolution=ignore-duplicates"))
            if saved:
                return new["value"]
        raise StoreError(say("Your songs could not be reached. Check the connection and try again."))

    def session(self, mark: str) -> dict | None:
        return next(iter(self._rows("GET", f"sessions?select=email,until&mark=eq.{mark}")), None)

    def remember(self, mark: str, email: str, until: float) -> None:
        self._rows("POST", "sessions?select=mark&on_conflict=mark", {"mark": mark, "email": email, "until": until}, ",resolution=merge-duplicates")

    def forget(self, mark: str) -> None:
        self._rows("DELETE", f"sessions?select=mark&mark=eq.{mark}")

    def tidy(self) -> None:
        self._rows("DELETE", f"sessions?select=mark&until=lt.{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}")
        for s in self.songs():
            if s["status"] == "sending" and s["created"] < time.time() - DAY:
                self.remove(s["id"])


def open_store() -> Files | Supabase:
    if os.environ.get("SUPABASE_URL"):
        return Supabase(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"], os.environ["APP_KEY"])
    return Files(Path(__file__).resolve().parent.parent / "data")


db = open_store()


def awake() -> bool:
    """Is the computer that listens to new songs switched on?"""
    return db.note("worker").get("seen", 0) > time.time() - QUIET


def _cipher() -> Fernet | None:
    key = os.environ.get("APP_KEY")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"seal " + key.encode()).digest())) if key else None


def seal(text: str) -> str:
    """Emails, names and the bot code are encrypted with APP_KEY before they are stored, so the database alone tells nothing.
    Without APP_KEY everything stays in data/ on this computer, and there is nobody to hide it from."""
    cipher = _cipher()
    return cipher.encrypt(text.encode()).decode() if cipher else text


def unseal(text: str) -> str | None:
    cipher = _cipher()
    try:
        return cipher.decrypt(text.encode()).decode() if cipher else text
    except InvalidToken:  # APP_KEY has changed since
        return None
