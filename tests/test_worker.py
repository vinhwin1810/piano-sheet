import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from helpers import fake

import app
from app import audio, store, worker

SONG = "a" * 12


@pytest.fixture
def ears(monkeypatch):
    """Stands in for the models, which are large and slow."""
    heard = fake(3)
    pretend = SimpleNamespace(notes=heard["notes"], hear_notes=lambda wav: (pretend.notes, []), hear_beats=lambda wav: heard["pulse"])
    hands = SimpleNamespace(left_chance=lambda notes: [float(n["pitch"] < 60) for n in notes])
    for name, module in {"transcribe": pretend, "handnet": hands}.items():
        monkeypatch.setattr(app, name, module, raising=False)
        monkeypatch.setitem(sys.modules, f"app.{name}", module)
    return pretend


@pytest.fixture
def recording(tmp_path):
    store.db.add(id=SONG, title="Tone", status="waiting", lang="vi")
    tone = tmp_path / "tone.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2", "-f", "lavfi", "-i", "color=duration=2", tone], check=True)
    store.db.put(SONG, "upload", tone, "")
    store.db.take()
    (tmp_path / "work").mkdir()
    return tmp_path / "work"


def test_a_file_becomes_a_song(ears, recording):
    worker.transcribe(SONG, recording)
    song = store.db.song(SONG)
    assert song["status"] == "ready" and 1.9 < song["duration"] < 2.2
    assert {"notes", "pulse", "tracks", "hands"} <= store.db.heard(SONG).keys()
    assert store.db.link(SONG).stat().st_size > 1000
    assert not (store.db.link(SONG).parent / "upload").exists()


def test_a_link_becomes_a_song(ears, recording, monkeypatch):
    store.db.change(SONG, url="https://youtu.be/abc", title="YouTube video")
    upload = store.db.link(SONG).parent / "upload"
    monkeypatch.setattr(audio, "download", lambda url, folder: (upload, {"title": "A song", "artist": "Somebody", "url": url}))
    worker.transcribe(SONG, recording)
    assert [store.db.song(SONG)[k] for k in ("status", "title", "artist")] == ["ready", "A song", "Somebody"]


def test_no_piano_is_explained_in_the_language_of_whoever_asked(ears, recording):
    ears.notes = []
    worker.transcribe(SONG, recording)
    song = store.db.song(SONG)
    assert (song["status"], song["error"]) == ("error", "Không nghe thấy tiếng piano trong bản thu này.")


def test_not_a_recording(ears, recording):
    (store.db.link(SONG).parent / "upload").write_text("nothing to hear")
    worker.transcribe(SONG, recording)
    assert store.db.song(SONG)["status"] == "error" and "không có tiếng" in store.db.song(SONG)["error"]


def test_a_song_deleted_in_the_meantime_leaves_nothing(ears, recording, monkeypatch):
    monkeypatch.setattr(store.db, "heard", None)
    beats = ears.hear_beats
    ears.hear_beats = lambda wav: store.db.remove(SONG) or beats(wav)
    worker.transcribe(SONG, recording)
    assert store.db.songs() == [] and not store.db.link(SONG).parent.exists()


def test_the_work_stops_when_nobody_wants_it_any_more(monkeypatch):
    store.db.add(id=SONG, title="x", status="waiting")
    store.db.take()
    jobs, start = [], subprocess.Popen

    def sleep(command, **options):
        jobs.append(start(["sleep", "60"], **options))
        return jobs[-1]
    monkeypatch.setattr(worker.subprocess, "Popen", sleep)
    monkeypatch.setattr(worker.shutil, "which", lambda name: None)
    monkeypatch.setattr(worker, "SIGN", 0.1)
    store.db.remove(SONG)
    began = time.time()
    worker.watch(SONG)
    assert time.time() - began < 5 and jobs[0].returncode < 0


def test_youtube_is_asked_over_ipv4_and_only_once(monkeypatch, tmp_path):
    import yt_dlp
    calls = []

    class Stand:
        def __init__(self, options): calls.append(options["source_address"])
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def extract_info(self, url, download): calls.append("read"); return {"title": "A song", "duration": 60}
        def process_ie_result(self, info, download): (tmp_path / "download.webm").write_bytes(b"x"); return info

    monkeypatch.setattr(yt_dlp, "YoutubeDL", Stand)
    file, facts = audio.download("https://youtu.be/abc", tmp_path)
    assert calls == ["0.0.0.0", "read"] and file.name == "download.webm" and facts["title"] == "A song"


def test_only_youtube_links():
    assert audio.check_url("youtu.be/abc") == "https://youtu.be/abc"
    for bad in ["https://example.com/x", "file:///etc/passwd", "https://youtube.com.evil.example/x", "--exec rm", ""]:
        with pytest.raises(audio.AudioError):
            audio.check_url(bad)
