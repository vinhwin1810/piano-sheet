"""Who gets in, and that nothing else does."""
import hashlib
import json
import re
import stat
import time

from cryptography.hazmat.primitives.asymmetric import rsa
from helpers import FRIEND, ME, STRANGER

from app import door, server, store


def sessions():
    return json.loads((store.db.root / "sessions.json").read_text())


def test_only_the_owner_gets_in(site):
    assert site.ask("/api/me")[1]["email"] is None and site.ask("/api/songs")[0] == 401
    status, body, headers = site.enter()
    assert (status, body["email"]) == (200, ME) and "HttpOnly" in headers["Set-Cookie"] and "SameSite=lax" in headers["Set-Cookie"]
    key = headers["Set-Cookie"].split(";")[0]
    assert site.ask("/api/songs", cookie=key)[1]["songs"] == [] and site.ask("/api/me", cookie=key)[1]["email"] == ME
    kept = store.db.root / "sessions.json"  # neither the key nor the email can be read from what is stored
    assert key.split("=")[1] not in kept.read_text() and ME not in kept.read_text() and stat.S_IMODE(kept.stat().st_mode) == 0o600
    for who, why in {"user_stranger": f"{STRANGER} is not allowed", "user_unchecked": "no verified email", "user_empty": "no verified email",
                     "user_other_way": "no verified email", "user_gone": "Clerk could not be reached"}.items():
        status, body, headers = site.enter(who)
        assert status == 403 and why in body["detail"] and "Set-Cookie" not in headers, who


def test_an_account_can_be_allowed_without_writing_its_email(monkeypatch):
    monkeypatch.setenv("ALLOWED_ACCOUNTS", hashlib.sha256(ME.encode()).hexdigest())
    assert door.allowed(ME) and not door.allowed(FRIEND)


def test_fake_papers_are_refused(site):
    other, now = rsa.generate_private_key(public_exponent=65537, key_size=2048), int(time.time())
    bad = [site.paper("user_me", key=other), site.paper("user_me", kid="k2"), site.paper("user_me", azp="https://evil.example"),
           site.paper("user_me", azp=None), site.paper("user_me", iss="https://evil.example"), site.paper("user_me", exp=now - 60),
           site.paper("user_me", exp=None), site.paper("user_me", sts="pending"), site.paper("user_me", key=None, algorithm="none"),
           site.paper("user_me", key="k" * 32, algorithm="HS256"), "", "a.b.c", "nonsense"]
    for paper in bad:
        status, body, headers = site.ask("/api/session", {"token": paper})
        assert status == 403 and "Sign-in did not go through" in body["detail"] and "Set-Cookie" not in headers, paper
    assert not (store.db.root / "sessions.json").exists()


def test_online_only_its_own_address_counts(monkeypatch):
    monkeypatch.setenv("APP_URL", "https://piano.example/")
    assert door.addresses(5198) == {"http://localhost:5198", "http://127.0.0.1:5198", "https://piano.example"}
    monkeypatch.setenv("VERCEL", "1")
    assert door.addresses(None) == {"https://piano.example"}


def test_out_means_out(site, monkeypatch):
    first, second = site.cookie(), site.cookie()
    assert site.ask("/api/leave", {}, first)[0] == 200
    assert site.ask("/api/songs", cookie=first)[0] == 401 and site.ask("/api/songs", cookie=second)[0] == 200
    monkeypatch.setenv("ALLOWED_ACCOUNTS", FRIEND)  # taken off the list means out at once, not when the cookie ends
    assert site.ask("/api/songs", cookie=second)[0] == 401
    monkeypatch.setenv("ALLOWED_ACCOUNTS", "")
    assert site.enter()[0] == 403


def test_nothing_is_open_by_mistake(site):
    """Fails when somebody adds an address under /api and forgets to lock it."""
    paths = {}
    for r in server.app.routes:
        if getattr(r, "path", "").startswith("/api/"):
            paths.setdefault(r.path, set()).update(r.methods - {"HEAD"})
    assert len(paths) > 10
    for path, methods in paths.items():
        for method in methods if path not in server.FREE else ():
            assert site.ask(re.sub(r"{\w+}", "0" * 12, path), {} if method != "GET" else None, "piano=nonsense", method)[0] == 401, path
    for path in ["/.env", "/../.env", "/%2e%2e/%2e%2e/.env", "/data/sessions.json", "/app/server.py", "/openapi.json", "/docs"]:
        assert site.ask(path)[0] == 404, path
    assert "very-secret" not in json.dumps(site.ask("/api/me")[1])


def test_other_websites_cannot_press_buttons(site):
    key = site.cookie()
    assert site.ask("/api/telegram/unlink", {}, key, Origin="https://evil.example")[0] == 403
    assert site.ask("/api/telegram/unlink", {}, key, Origin=site.home)[0] == 200


def test_the_cookie_lasts_while_it_is_used(site):
    key = site.cookie()
    assert "Set-Cookie" not in site.ask("/api/me", cookie=key)[2]
    [(mark, person)] = sessions().items()
    store.db.remember(mark, person["email"], time.time() + 5 * store.DAY)
    door.recent.clear()
    assert key in site.ask("/api/me", cookie=key)[2]["Set-Cookie"] and sessions()[mark]["until"] > time.time() + 80 * store.DAY
    store.db.remember(mark, person["email"], time.time() - 1)
    door.recent.clear()
    assert site.ask("/api/songs", cookie=key)[0] == 401


def test_a_new_app_key_signs_everybody_out(site, monkeypatch):
    key = site.cookie()
    monkeypatch.setenv("APP_KEY", "another key")
    door.recent.clear()
    assert site.ask("/api/songs", cookie=key)[0] == 401
