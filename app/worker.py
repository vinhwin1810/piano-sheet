"""The listening half. It runs on a computer with enough memory (a Mac does well), takes songs from the queue one at a time and
writes down what it hears. It is apart from the website because YouTube turns cloud servers away, and because the models need
more memory and time than a free web server gives.

    python -m app.worker                    wait for songs and transcribe them
    python -m app.worker <song> <folder>    transcribe one song that was taken from the queue, which the line above does by itself
"""
import fcntl
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

from . import store, words
from .words import say

ROOT = Path(__file__).resolve().parent.parent
PAUSE = 5  # seconds between two looks at the queue
SIGN = 20  # seconds between two signs of life while listening
log = logging.getLogger("worker")


def transcribe(song: str, folder: Path) -> None:
    warnings.filterwarnings("ignore", category=UserWarning, module="torch")
    from . import audio, handnet, score, transcribe as listen
    info = store.db.song(song)
    words.LANG.set(info["lang"])  # a problem is explained in the language of whoever asked

    def step(name: str, seconds: float) -> None:
        store.db.change(song, step=name, step_start=time.time(), step_seconds=seconds)

    try:
        if info["url"]:
            step("download", 8)
            source, facts = audio.download(info["url"], folder)
            store.db.change(song, **facts)
        else:
            source = folder / "upload"
            store.db.fetch(song, "upload", source)
        wav, mp3 = audio.normalise(source, folder)
        length = audio.duration(wav)
        store.db.change(song, duration=length)
        step("listen", 8 + length * 0.26)
        notes, pedal = listen.hear_notes(wav)
        for note, chance in zip(notes, handnet.left_chance(notes)):
            note["left"] = chance
        step("beat", 4 + length * 0.05)
        heard = score.prepare({"notes": notes, "pedal": pedal, "pulse": listen.hear_beats(wav)})
        score.build(heard)  # if this cannot become a sheet, say so now
        step("write", 4)
        store.db.put(song, "audio.mp3", mp3, "audio/mpeg")
        if not store.db.change(song, status="ready", step="", error=None, heard=heard):
            return store.db.remove(song)  # deleted in the meantime
        store.db.drop(song, "upload")
    except (audio.AudioError, score.ScoreError) as e:
        log.info("Not possible: %s", e)
        store.db.change(song, status="error", step="", error=str(e))
    except store.StoreError:
        raise  # the network went away: the song goes back in the queue by itself
    except Exception:
        log.exception("Failed")
        store.db.change(song, status="error", step="", error=say("Something went wrong with this piece. Please try again."))


def watch(song: str) -> None:
    """Each song gets its own process, so that it can be stopped, and gives all of its memory back when it is done."""
    started = time.time()
    with tempfile.TemporaryDirectory(prefix="piano-sheet-") as folder:
        job = subprocess.Popen([sys.executable, "-m", "app.worker", song, folder], cwd=ROOT, start_new_session=True)
        if shutil.which("caffeinate"):
            subprocess.Popen(["caffeinate", "-i", "-w", str(job.pid)])  # keeps the Mac from falling asleep in the middle of a song
        try:
            while job.poll() is None:
                try:
                    job.wait(SIGN)
                except subprocess.TimeoutExpired:
                    try:
                        if not store.db.wanted(song):
                            log.info("Not wanted any more")
                            return
                    except store.StoreError:
                        pass  # listening does not need the network, so carry on
        finally:
            if job.poll() is None:
                os.killpg(job.pid, signal.SIGKILL)
                job.wait()
    log.info("Done with %s in %.0f s", song, time.time() - started)


def main() -> None:
    (ROOT / "data").mkdir(exist_ok=True)
    with (ROOT / "data" / "worker.lock").open("w") as gate:
        try:
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("The worker is already running on this computer.")
        signal.signal(signal.SIGTERM, lambda *_: sys.exit())
        log.info("Waiting for songs")
        away = False
        while True:
            try:
                song = store.db.take()
                away = False
            except store.StoreError:
                if not away:
                    log.info("The songs cannot be reached, trying again until they can")
                away = True
                time.sleep(20)
                continue
            if song:
                log.info("Transcribing %s", song["id"])
                watch(song["id"])
            else:
                time.sleep(PAUSE)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%d %b %H:%M")
    try:
        transcribe(sys.argv[1], Path(sys.argv[2])) if len(sys.argv) == 3 else main()
    except KeyboardInterrupt:
        pass
