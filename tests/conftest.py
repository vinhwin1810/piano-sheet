"""The tests never touch the real .env, songs, sessions, database or bot."""
import contextlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from email import message_from_bytes, policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SAFE = {"SUPABASE_URL": "", "SUPABASE_KEY": "", "APP_KEY": "a key for the tests", "APP_URL": "", "TELEGRAM_BOT_TOKEN": "", "VERCEL": "",
        "CLERK_PUBLISHABLE_KEY": "pk_test_Y2xlcmsuZXhhbXBsZSQ", "CLERK_SECRET_KEY": "very-secret"}  # the first one says clerk.example
os.environ |= SAFE  # before the app is loaded, because .env does not replace what is already set

import jwt  # noqa: E402
import pytest  # noqa: E402
import uvicorn  # noqa: E402
from helpers import BOT, FRIEND, ME, OTHER_BOT, SIGNER, STRANGER  # noqa: E402

from app import door, server, store, telegram, words  # noqa: E402


@pytest.fixture(autouse=True)
def nothing_real(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "db", store.Files(tmp_path / "data"))
    for name, value in (SAFE | {"ALLOWED_ACCOUNTS": f" {ME.title()}, {FRIEND}"}).items():
        monkeypatch.setenv(name, value)
    door.recent.clear()
    server.heard_of.cache_clear()
    server.check.cache_clear()
    before = words.LANG.set("en")
    yield
    words.LANG.reset(before)


@contextlib.contextmanager
def listen(handler):
    stand = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=stand.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{stand.server_port}"
    stand.shutdown()


@pytest.fixture
def bot(monkeypatch):
    """A pretend Telegram on this computer."""
    class Fake(BaseHTTPRequestHandler):
        news, seen, refuse = [], [], None

        def do_POST(self):
            _, word, method = self.path.split("/")
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers["Content-Type"].startswith("multipart"):
                parts = message_from_bytes(b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body,
                                           policy=policy.HTTP).iter_parts()
                fields = {p.get_param("name", header="content-disposition"): (p.get_filename(), p.get_payload(decode=True)) for p in parts}
            else:
                fields = json.loads(body)
            Fake.seen.append((method, fields))
            name = {f"bot{BOT}": "sheet_bot", f"bot{OTHER_BOT}": "other_bot"}.get(word)
            code = Fake.refuse or 200 if name else 401
            result = {"getMe": {"username": name}, "getUpdates": Fake.news}.get(method, {})
            if "offset" in fields:
                Fake.news = [n for n in Fake.news if n["update_id"] >= fields["offset"]]
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps({"ok": code == 200, "result": result}).encode())

        def log_message(self, *_):
            pass

    with listen(Fake) as address:
        monkeypatch.setattr(telegram, "API", address)
        yield Fake


@pytest.fixture
def site(monkeypatch):
    """The real website on a free port, next to a pretend Clerk that knows a few people."""
    def google(email, checked=True):
        return {"email_addresses": [], "external_accounts": [
            {"provider": "oauth_google", "email_address": email, "email_address_verified": checked}]}

    people = {"user_me": google(ME.upper()), "user_stranger": google(STRANGER), "user_unchecked": google(ME, False), "user_empty": google(None),
              "user_other_way": {"external_accounts": [{"provider": "oauth_github", "email_address": ME, "email_address_verified": True}],
                                 "email_addresses": [{"email_address": ME, "verification": None}]}}

    class Clerk(BaseHTTPRequestHandler):
        def do_GET(self):
            person = people.get(self.path.split("/")[-1])
            code = 401 if self.headers["Authorization"] != "Bearer very-secret" else 200 if person else 404
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(person).encode())

        def log_message(self, *_):
            pass

    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(SIGNER.public_key()))
    monkeypatch.setitem(door.signers, ("clerk.example", "k1"), jwt.PyJWK(public | {"alg": "RS256", "kid": "k1"}))
    monkeypatch.setitem(door.asked, "clerk.example", time.time())
    run = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="critical"))
    thread = threading.Thread(target=run.run, daemon=True)
    thread.start()
    while not run.started:
        time.sleep(0.01)
    port = run.servers[0].sockets[0].getsockname()[1]

    class Site:
        home = f"http://127.0.0.1:{port}"

        def ask(self, path, body=None, cookie="", method=None, **headers):
            """Returns the status, the answer, and its headers. A body of bytes is sent as it is."""
            raw = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
            question = urllib.request.Request(self.home + path, raw, method=method, headers={
                "Content-Type": "application/json", "Cookie": cookie, **headers})
            try:
                answer = urllib.request.urlopen(question)
            except urllib.error.HTTPError as e:
                answer = e
            text = answer.read()
            return answer.status, json.loads(text) if "json" in answer.headers.get("Content-Type", "") else text, answer.headers

        def paper(self, who, key=SIGNER, algorithm="RS256", kid="k1", **changes):
            """What Clerk hands to the browser after Google has said yes."""
            now = int(time.time())
            claims = {"iss": "https://clerk.example", "sub": who, "iat": now, "exp": now + 60, "azp": self.home} | changes
            return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm, headers={"kid": kid})

        def enter(self, who="user_me", **changes):
            return self.ask("/api/session", {"token": self.paper(who, **changes)})

        def cookie(self):
            return self.enter()[2]["Set-Cookie"].split(";")[0]

    with listen(Clerk) as address:
        monkeypatch.setattr(door, "CLERK", address)
        yield Site()
    run.should_exit = True
    thread.join()
