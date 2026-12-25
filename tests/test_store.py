"""The queue, on the files of one computer. The database does the same in supabase/migrations."""
import re
import threading
import time
from pathlib import Path

from app import store


def add(id_, **more):
    return store.db.add(**{"id": id_ * 12, "title": id_, "status": "waiting", "created": ord(id_)} | more)


def test_first_come_first_served():
    add("b"), add("a"), add("c", status="sending"), add("d", status="ready")
    assert [s["title"] for s in store.db.songs()] == ["d", "c", "b", "a"]
    assert not store.awake()
    assert [store.db.take()["title"] for _ in range(2)] == ["a", "b"] and store.db.take() is None
    assert store.awake()
    assert store.db.song("a" * 12)["status"] == "working"


def test_a_song_comes_back_when_its_computer_goes_quiet(monkeypatch):
    add("a")
    for _ in range(store.TRIES):
        assert store.db.take()["title"] == "a" and store.db.take() is None
        store.db.change("a" * 12, claimed=time.time() - store.STUCK - 1)
    assert store.db.take() is None
    assert store.db.song("a" * 12)["error"] == store.INTERRUPTED and store.db.song("a" * 12)["status"] == "error"


def test_a_deleted_song_is_no_longer_wanted():
    add("a")
    store.db.take()
    assert store.db.wanted("a" * 12)
    store.db.remove("a" * 12)
    assert not store.db.wanted("a" * 12) and store.db.change("a" * 12, status="ready") is None and store.db.songs() == []


def test_changes_at_the_same_moment_all_count():
    def work(n):
        store.db.edit("x", lambda old: old | {str(n): n})
    threads = [threading.Thread(target=work, args=(n,)) for n in range(24)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert len(store.db.note("x")) == 24


def test_tidy_forgets_what_is_over():
    add("a", status="sending", created=time.time() - 2 * store.DAY), add("b", status="sending", created=time.time())
    store.db.remember("old", "x", time.time() - 1), store.db.remember("new", "x", time.time() + 99)
    store.db.tidy()
    assert [s["title"] for s in store.db.songs()] == ["b"] and not store.db.session("old") and store.db.session("new")


def test_seal(monkeypatch):
    sealed = store.seal("me@example.com")
    assert "example" not in sealed and store.unseal(sealed) == "me@example.com" and store.unseal("me@example.com") is None
    monkeypatch.setenv("APP_KEY", "another key")
    assert store.unseal(sealed) is None
    monkeypatch.setenv("APP_KEY", "")  # everything on one computer, nothing to hide
    assert store.unseal(store.seal("me@example.com")) == "me@example.com"


def test_the_database_agrees_with_the_code():
    [sql] = [p.read_text() for p in (Path(__file__).parent.parent / "supabase" / "migrations").glob("*.sql")]
    table = sql[sql.index("create table public.songs"):sql.index("create index songs_queue")]
    assert store.INTERRUPTED in sql and f"tries >= {store.TRIES}" in sql and sql.count(f"interval '{store.STUCK // 60} minutes'") == 2
    for field in store.Supabase.FIELDS.split(","):
        assert re.search(rf"^  {field} ", table, re.M), field
    assert set(store.BLANK) <= set(store.Supabase.FIELDS.split(","))
