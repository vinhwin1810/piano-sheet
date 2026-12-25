"""Sends the PDF through a Telegram bot. The bot code is pasted once and stays on the server, encrypted, never in the browser.
One bot serves the whole app, and every signed-in account remembers its own recipient."""
import hashlib
import json
import os
import re
import secrets
import threading

from urllib3.filepost import encode_multipart_formdata

from . import store
from .net import Trouble, web
from .words import say

API = "https://api.telegram.org"
EMPTY = {"code": "", "bot": None, "mark": "", "links": {}, "starts": {}, "people": []}
# code: of the bot. links: account -> person. starts: account -> what they must send to the bot. people: who pressed Start.
listening = threading.Lock()


class TelegramError(Exception):
    """The reason can be shown to the user."""


class BadCode(TelegramError):
    pass


class Busy(TelegramError):
    """Another server is already listening to this bot."""


def _open(note: dict) -> dict:
    return EMPTY | json.loads(note and store.unseal(note["sealed"]) or "{}")


def state() -> dict:
    return _open(store.db.note("telegram"))


def save(change) -> dict:
    """change takes the state and returns what is new in it."""
    def again(note):
        old = _open(note)
        return {"sealed": store.seal(json.dumps(old | change(old), ensure_ascii=False))}
    return _open(store.db.edit("telegram", again))


def code_of(now: dict) -> str:
    return now["code"] or os.environ.get("TELEGRAM_BOT_TOKEN", "")


def fingerprint(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()[:12]


def meet(code: str, keep: str = "") -> dict:
    """Asks the bot for its name. The same bot as before keeps its recipients, with another one everybody presses Start again."""
    name = call(code, "getMe")["username"]
    new = {"code": keep, "bot": name, "mark": fingerprint(code)}
    return save(lambda old: new if old["bot"] == name else EMPTY | new)


def status(account: str) -> dict:
    now = state()
    code = code_of(now)
    if code and now["mark"] != fingerprint(code):  # a code that was set on the host, or was withdrawn
        try:
            now = meet(code, now["code"])
        except BadCode:
            code = ""
    if not code:
        return {"name": None, "linked": False, "to": None, "code": None, "people": []}
    to = now["links"].get(account)
    if not to and account not in now["starts"]:
        fresh = secrets.token_hex(4)
        now = save(lambda old: {"starts": {account: fresh} | old["starts"]})
    return {"name": now["bot"], "linked": bool(to), "to": to and to["name"], "code": None if to else now["starts"][account],
            "people": [] if to else now["people"]}


def call(code: str, method: str, fields: dict | None = None, pdf: tuple[str, bytes] | None = None, timeout: float = 20):
    if pdf:
        body, kind = encode_multipart_formdata({k: str(v) for k, v in fields.items()} | {"document": (*pdf, "application/pdf")})
    else:
        body, kind = json.dumps(fields or {}).encode(), "application/json"
    try:
        answer = web.request("POST", f"{API}/bot{code}/{method}", body=body, timeout=timeout, headers={"Content-Type": kind, "Connection": "close"})
        result = json.loads(answer.data)
    except (Trouble, ValueError):
        raise TelegramError(say("Telegram could not be reached. Check the connection and try again.")) from None
    if answer.status in (401, 404):
        raise BadCode(say("Telegram rejected this code. Copy the latest one from BotFather."))
    if answer.status == 403:
        raise TelegramError(say("The bot is blocked. Open it in Telegram, press Start, then send again."))
    if answer.status >= 400:
        raise (Busy if answer.status == 409 else TelegramError)(say("Telegram returned error {code}. Try again later.", code=answer.status))
    return result["result"]


def connect(text: str) -> None:
    """Takes the code, even when the whole message from BotFather was pasted."""
    found = re.search(r"\d{5,}:[A-Za-z0-9_-]{30,}", text)
    if not found:
        raise TelegramError(say("No code found in what you pasted. It looks like 123456789:AAH…"))
    meet(found[0], found[0])


def link(account: str, person: dict) -> None:
    save(lambda now: {"links": now["links"] | {account: person}, "starts": {k: v for k, v in now["starts"].items() if k != account}})


def unlink(account: str) -> None:
    save(lambda now: {"links": {k: v for k, v in now["links"].items() if k != account}})


def look_for_start(account: str) -> None:
    """Anybody can write to a bot, so only the sender of the code that is on screen for this account gets linked to it.
    Those who pressed Start earlier are remembered by name, to be picked by hand."""
    bot = status(account)
    if bot["linked"] or not bot["name"]:
        return
    code = code_of(state())
    with listening:  # Telegram lets one listener in at a time
        try:
            news = call(code, "getUpdates", {"timeout": 8}, timeout=30)
        except Busy:
            return
        if not news:
            return
        met, said = {}, {}
        for message in (item.get("message", {}) for item in news):
            chat = message.get("chat", {})
            if chat.get("type") == "private":
                name = " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")])) or str(chat["id"])
                met[chat["id"]] = {"id": chat["id"], "name": name + (f" (@{chat['username']})" if chat.get("username") else "")}
                said[message.get("text")] = chat["id"]

        def add(now):
            linked = {who: met[said[f"/start {start}"]] for who, start in now["starts"].items() if f"/start {start}" in said}
            people = {p["id"]: p for p in now["people"]} | met
            return {"links": now["links"] | linked, "starts": {k: v for k, v in now["starts"].items() if k not in linked},
                    "people": list(people.values())[-6:]}
        save(add)
        call(code, "getUpdates", {"offset": news[-1]["update_id"] + 1})  # marks them as read


def choose(account: str, chat: int) -> None:
    person = next((p for p in state()["people"] if p["id"] == chat), None)
    if not person:
        raise TelegramError(say("The bot has not heard from this person. Press Start in the bot and try again."))
    link(account, person)


def send(account: str, caption: str, filename: str, pdf: bytes) -> None:
    now = state()
    to, code = now["links"].get(account), code_of(now)
    if not to or not code:
        raise TelegramError(say("No Telegram bot is connected yet."))
    try:
        call(code, "sendDocument", {"chat_id": to["id"], "caption": caption[:1000]}, (filename, pdf), timeout=60)
    except BadCode:
        save(lambda _: {"code": "", "mark": ""})  # withdrawn in BotFather: the next press asks for a new one
        raise TelegramError(say("This bot no longer works. Press again to connect another one.")) from None
