import socket

import pytest
from helpers import BOT, FRIEND, ME, OTHER_BOT

from app import store, telegram


def says(number, text, chat, kind="private"):
    return {"update_id": number, "message": {"text": text, "chat": {"id": chat, "type": kind, "first_name": f"Person {chat}"}}}


def test_only_the_owner_gets_linked(bot):
    telegram.connect(f"Use this token to access the HTTP API:\n{BOT}\nKeep your token secure")
    code = telegram.status(ME)["code"]
    bot.news = [says(1, "/start", 666), says(2, "/start 00000000", 667), says(3, f"/start {code}", 668, "group")]
    telegram.look_for_start(ME)
    assert not telegram.status(ME)["linked"] and not bot.news
    bot.news = [says(4, f"/start {code}", 42), says(5, "hello", 42)]
    telegram.look_for_start(ME)
    assert telegram.status(ME) == {"name": "sheet_bot", "code": None, "linked": True, "to": "Person 42", "people": []}


def test_nothing_readable_is_stored(bot):
    telegram.connect(BOT)
    telegram.link(ME, {"id": 42, "name": "Person 42"})
    kept = (store.db.root / "notes.json").read_text()
    assert not any(word in kept for word in (BOT, BOT[:9], ME, "Person 42", "sheet_bot"))


def test_the_code_is_pasted_once(bot):
    telegram.connect(BOT)
    telegram.link(ME, {"id": 42, "name": "Person 42"})
    assert telegram.status(FRIEND)["name"] == "sheet_bot" and not telegram.status(FRIEND)["linked"]
    with pytest.raises(telegram.TelegramError, match="No Telegram bot"):  # one bot for all, but nobody writes to somebody else's phone
        telegram.send(FRIEND, "a", "a.pdf", b"")
    telegram.connect(BOT)
    assert telegram.status(ME)["to"] == "Person 42"  # the same bot again still knows who gets it
    telegram.connect(OTHER_BOT)
    assert telegram.status(ME)["name"] == "other_bot" and not telegram.status(ME)["linked"]


def test_a_code_set_on_the_host_works_too(bot, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT)
    assert telegram.status(ME)["name"] == "sheet_bot" and not telegram.state()["code"]
    telegram.connect(OTHER_BOT)  # what was pasted in the app counts for more
    assert telegram.status(ME)["name"] == "other_bot"


def test_pick_who_pressed_start_before(bot):
    telegram.connect(BOT)
    bot.news = [says(1, "/start", 42), says(2, "hello", 43), says(3, "/start", 44, "group")]
    telegram.look_for_start(ME)
    assert not telegram.status(ME)["linked"] and [p["id"] for p in telegram.status(ME)["people"]] == [42, 43]
    with pytest.raises(telegram.TelegramError, match="has not heard from this person"):
        telegram.choose(ME, 44)
    telegram.choose(ME, 42)
    assert telegram.status(ME)["to"] == "Person 42"
    telegram.unlink(ME)
    assert not telegram.status(ME)["linked"] and telegram.status(ME)["name"] == "sheet_bot"


def test_the_pdf_arrives_whole(bot):
    telegram.connect(BOT)
    telegram.link(ME, {"id": 42, "name": "Person 42"})
    pdf = b"%PDF-1.4 \r\n--" + bytes(range(256)) * 50
    telegram.send(ME, "Em Ơi Hà Nội Phố\nD minor", "Em Ơi Hà Nội Phố.pdf", pdf)
    method, fields = bot.seen[-1]
    assert method == "sendDocument" and fields["chat_id"][1] == b"42"
    assert fields["caption"][1].decode() == "Em Ơi Hà Nội Phố\nD minor" and fields["document"][1] == pdf


def test_everybody_gets_their_own(bot):
    telegram.connect(BOT)
    telegram.link(FRIEND, {"id": 43, "name": "Person 43"})
    telegram.link(ME, {"id": 42, "name": "Person 42"})
    for account, chat in ((ME, b"42"), (FRIEND, b"43")):
        telegram.send(account, "a", "a.pdf", b"%PDF")
        assert bot.seen[-1][1]["chat_id"][1] == chat


def test_trouble_is_explained(bot, monkeypatch):
    for bad in ["", "abc", BOT[:20]]:
        with pytest.raises(telegram.TelegramError, match="No code found"):
            telegram.connect(bad)
    with pytest.raises(telegram.BadCode):
        telegram.connect(BOT + "wrong")
    assert not telegram.state()["code"]  # a wrong code is not kept
    telegram.look_for_start(ME)
    assert not any(method == "getUpdates" for method, _ in bot.seen)  # nobody to ask without a bot
    telegram.connect(BOT)
    telegram.link(ME, {"id": 42, "name": "Person 42"})
    bot.refuse = 409  # another server is listening already
    telegram.look_for_start(FRIEND)
    bot.refuse = 403
    with pytest.raises(telegram.TelegramError, match="blocked"):
        telegram.send(ME, "a", "a.pdf", b"")
    bot.refuse = 401  # withdrawn in BotFather
    with pytest.raises(telegram.TelegramError, match="no longer works"):
        telegram.send(ME, "a", "a.pdf", b"")
    assert telegram.status(ME)["name"] is None
    bot.refuse = None
    telegram.connect(BOT)
    assert telegram.status(ME)["to"] == "Person 42"  # a fresh code for the same bot, the same person
    monkeypatch.setattr(telegram, "API", "http://127.0.0.1:1")
    with pytest.raises(telegram.TelegramError, match="could not be reached"):
        telegram.connect(BOT)


def test_broken_ipv6_is_never_tried(monkeypatch):
    tried = []

    def connect(address, timeout=None, source_address=None, **_):
        tried.append((address, source_address))
        raise OSError

    monkeypatch.setattr("urllib3.util.connection.create_connection", connect)
    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(telegram.TelegramError, match="could not be reached"):
        telegram.call(BOT, "getMe")
    assert tried == [(("api.telegram.org", 443), ("0.0.0.0", 0))]

