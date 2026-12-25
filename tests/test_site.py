"""The website from the outside: the queue, the sheet, the downloads."""
import urllib.parse

import pytest
from helpers import fake

from app import audio, score, server, store


@pytest.fixture
def key(site):
    return site.cookie()


@pytest.fixture
def song():
    store.db.add(id="a" * 12, title="Em Ơi / Phố", artist="Somebody", url="https://youtu.be/abc", status="ready", duration=60)
    store.db.change("a" * 12, heard=score.prepare(fake(2)))
    return "/api/songs/" + "a" * 12


def test_a_link_waits_in_the_queue(site, key, monkeypatch):
    monkeypatch.setattr(audio, "facts", lambda url: {"title": "A song", "artist": "Somebody"})
    status, new, _ = site.ask("/api/songs", {"url": "youtu.be/abc"}, key)
    assert status == 200 and [new[k] for k in ("title", "status", "lang", "url")] == ["A song", "waiting", "en", "https://youtu.be/abc"]
    shelf = site.ask("/api/songs", cookie=key)[1]
    assert [s["id"] for s in shelf["songs"]] == [new["id"]] and not shelf["awake"]
    assert store.db.take()["id"] == new["id"] and site.ask("/api/songs", cookie=key)[1]["awake"]
    monkeypatch.setattr(audio, "facts", lambda url: {})  # YouTube did not answer
    assert site.ask("/api/songs", {"url": "youtu.be/abc"}, f"{key}; lang=vi")[1]["title"] == "Video YouTube"
    assert site.ask("/api/songs", {"url": "https://example.com/x"}, key)[1]["detail"].startswith("Only YouTube links")
    assert site.ask("/api/songs", {"url": "https://example.com/x"}, f"{key}; lang=vi")[1]["detail"].startswith("Chỉ nhận link YouTube")


def test_a_file_waits_until_it_has_arrived(site, key):
    new = site.ask("/api/songs", {"name": "My recital.mov"}, key)[1]
    assert (new["title"], new["status"]) == ("My recital", "sending") and store.db.take() is None
    sound = bytes(range(256)) * 3000
    assert site.ask(new["put"], sound, key, "PUT")[0] == 200
    assert site.ask(f"/api/songs/{new['id']}/sent", {}, key)[1]["status"] == "waiting"
    assert site.ask(new["put"], b"something else", key, "PUT")[0] == 404
    assert (store.db.link(new["id"]).parent / "upload").read_bytes() == sound


def test_a_failed_song_can_be_tried_again(site, key, song):
    store.db.change("a" * 12, status="error", error=store.INTERRUPTED, tries=3)
    assert site.ask("/api/songs", cookie=f"{key}; lang=vi")[1]["songs"][0]["error"] == "Bị ngắt giữa chừng, hãy chép lại."
    again = site.ask(f"{song}/sent", {}, key)[1]
    assert (again["status"], again["error"], again["tries"]) == ("waiting", None, 0)


def test_a_song_can_be_deleted(site, key, song):
    assert site.ask(song, cookie=key, method="DELETE")[0] == 200
    assert site.ask(song, cookie=key)[0] == 404 and site.ask("/api/songs", cookie=key)[1]["songs"] == []


def test_the_sheet_remembers_its_settings(site, key, song):
    first = site.ask(f"{song}/sheet?width=390", {}, key)[1]
    assert first["title"] == "Em Ơi / Phố" and first["pages"][0].startswith("<svg") and first["notes"] and store.db.song("a" * 12)["settings"] == {}
    other = site.ask(f"{song}/sheet?width=390", {"transpose": 2, "title": "Mine"}, key)[1]
    assert other["title"] == "Mine" and other["key"] != first["key"] and store.db.song("a" * 12)["settings"]["transpose"] == 2
    assert site.ask(f"{song}/sheet", {"transpose": 99}, key)[0] == 422
    assert len(site.ask(f"{song}/roll", cookie=key)[1]["notes"]) == len(store.db.heard("a" * 12)["notes"])


@pytest.mark.parametrize("kind,start", {"pdf": b"%PDF", "mid": b"MThd", "musicxml": b"<?xml"}.items())
def test_downloads(site, key, song, kind, start):
    status, data, headers = site.ask(f"{song}/export/{kind}", cookie=key)
    assert status == 200 and data.startswith(start)
    assert headers["Content-Disposition"].endswith(urllib.parse.quote("Em Ơi   Phố") + f".{kind}")


def test_a_song_that_is_not_ready_has_no_sheet(site, key):
    store.db.add(id="b" * 12, title="x", status="working")
    assert site.ask(f"/api/songs/{'b' * 12}/sheet", {}, key)[0] == 409
    for wrong in ("c" * 12, "nonsense", "..%2f..%2f.env"):
        assert site.ask(f"/api/songs/{wrong}", cookie=key)[0] == 404


def test_the_pdf_goes_to_telegram(site, key, song, bot):
    from helpers import BOT, ME

    from app import telegram
    assert site.ask("/api/telegram", {"token": BOT}, key)[1]["name"] == "sheet_bot"
    assert "No Telegram bot" in site.ask(f"{song}/telegram", {}, key)[1]["detail"]
    telegram.link(ME, {"id": 42, "name": "Person 42"})
    assert site.ask(f"{song}/telegram", {}, key)[1]["to"] == "Person 42"
    name, pdf = bot.seen[-1][1]["document"]
    assert name == "Em Ơi   Phố.pdf" and pdf.startswith(b"%PDF")
    assert bot.seen[-1][1]["caption"][1].decode().endswith("quarter notes per minute\nhttps://youtu.be/abc")


def test_the_phone_gets_an_address_not_a_key(site, key, monkeypatch):
    monkeypatch.setenv("APP_URL", "https://piano.example")
    phone = site.ask("/api/phone", cookie=key)[1]
    assert phone["url"] == "https://piano.example" and phone["qr"].startswith("<svg")
    assert site.ask("/api/me", cookie=key)[1]["site"] == "https://piano.example"


def test_when_the_database_is_away(site, key, monkeypatch):
    def away(*_):
        raise store.StoreError("The database is asleep.")
    monkeypatch.setattr(store.db, "songs", away)
    assert site.ask("/api/songs", cookie=key)[:2] == (503, {"detail": "The database is asleep."})
    server.door.recent.clear()
    monkeypatch.setattr(store.db, "session", away)
    assert site.ask("/api/songs", cookie=key)[:2] == (503, {"detail": "The database is asleep."})


def test_alive(site):
    status, body, _ = site.ask("/api/alive")
    assert status == 200 and body["ok"] and body.keys() == {"ok", "database", "sheet", "pdf"}
