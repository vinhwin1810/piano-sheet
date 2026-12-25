"""Makes recordings whose sheet is known: takes real sheets of old music from music21, plays them with the app's piano sound
and a tempo that breathes like a person's, and keeps the recording next to the right answer."""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "bench"
RATE = 44100
PIECES = {  # name: (path in music21, quarter notes per minute, how much the tempo moves)
    "maple": ("joplin/maple_leaf_rag", 84, 0.02),
    "k545": ("mozart/k545/movement1_exposition", 126, 0.03),
    "mazurka": ("chopin/mazurka06-2", 126, 0.07),
    "clara1": ("schumann_clara/polonaise_op1n1", 92, 0.05),
    "clara3": ("schumann_clara/polonaise_op1n3", 92, 0.05),
    # These three only check the result. No setting was chosen by looking at them.
    "clara2": ("schumann_clara/polonaise_op1n2", 96, 0.05),
    "clara4": ("schumann_clara/polonaise_op1n4", 88, 0.06),
    "cpebach": ("cpebach/h186", 100, 0.04),
}
# The same pieces played freely: every bar has its own tempo, phrases slow down at the end, and now and then a note is held.
FREE = {"k545": 112, "mazurka": 120, "clara1": 88, "maple": 80, "clara2": 92, "cpebach": 96}  # the last two only check
PIECES |= {f"{name}-free": (PIECES[name][0], bpm, "free") for name, bpm in FREE.items()}
SECONDS = 60


def read_score(path: str) -> dict:
    from music21 import corpus, key, meter, stream
    score = corpus.parse(path)
    parts = list(score.parts)[:2]
    notes = []
    for hand, part in enumerate(parts):
        part = part.stripTies()
        for n in part.flatten().notes:
            if n.duration.isGrace or n.quarterLength == 0:
                continue
            for p in getattr(n, "pitches", []):
                notes.append({"on": float(n.offset), "dur": float(n.quarterLength),
                              "pitch": p.midi, "step": p.name.replace("-", "b"), "hand": hand})
    first = parts[0].getElementsByClass(stream.Measure)
    ts = next(iter(parts[0].flatten().getElementsByClass(meter.TimeSignature)))
    ks = next(iter(parts[0].flatten().getElementsByClass(key.KeySignature)), None)
    best = {}
    for n in notes:  # a note that both voices share counts once
        k = (round(n["on"], 3), n["pitch"])
        if k not in best or best[k]["dur"] < n["dur"]:
            best[k] = n
    return {"notes": sorted(best.values(), key=lambda n: (n["on"], n["pitch"])),
            "time": ts.ratioString, "beat": float(ts.beatDuration.quarterLength),
            "fifths": ks.sharps if ks else 0, "bars": [float(m.offset) for m in first]}


def free_tempo(ref: dict, grid: np.ndarray, rng) -> tuple[np.ndarray, np.ndarray]:
    """How fast each spot is played, and how long it is held on top, like a soloist who takes their time."""
    speed, hold = np.ones(len(grid)), np.zeros(len(grid))
    bars = ref["bars"] + [grid[-1] + 1]
    pace = 1.0
    for k, (a, z) in enumerate(zip(bars, bars[1:])):
        inside = (grid >= a) & (grid < z)
        pace = float(np.clip(1 + 0.6 * (pace - 1) + rng.normal(0, 0.09), 0.75, 1.3))
        speed[inside] = pace
        if k % 4 == 3:  # the end of a phrase slows down
            speed[inside] *= np.linspace(1, rng.uniform(0.62, 0.85), inside.sum())
            if rng.random() < 0.4 and inside.any():
                hold[np.where(inside)[0][-1]] = rng.uniform(0.2, 0.5)
    return np.convolve(np.pad(speed, 2, "edge"), np.ones(5) / 5, "valid"), hold


def perform(ref: dict, bpm: float, rubato, seed: int) -> None:
    """Gives every note its moment: the tempo drifts, and the two hands are a few milliseconds apart."""
    rng = np.random.default_rng(seed)
    grid = np.arange(0, max(n["on"] + n["dur"] for n in ref["notes"]) + 8, 0.25)
    if rubato == "free":
        speed, hold = free_tempo(ref, grid, rng)
        seconds = 0.25 * 60 / (bpm * speed) + hold * 60 / bpm
    else:
        wobble = np.convolve(rng.normal(0, 1, len(grid) + 32), np.hanning(33) / 4, "same")[16:16 + len(grid)]
        seconds = 0.25 * 60 / (bpm * (1 + rubato * np.clip(wobble, -2, 2)))
    clock = np.concatenate([[0], np.cumsum(seconds)[:-1]]) + 0.5
    for n in ref["notes"]:
        n["start"] = float(np.interp(n["on"], grid, clock) + np.clip(rng.normal(0, 0.009), -.025, .025))
        end = float(np.interp(n["on"] + n["dur"] * rng.uniform(0.75, 0.98), grid, clock))
        n["end"] = max(end, n["start"] + 0.05)
        n["velocity"] = int(np.clip(rng.normal(74 if n["hand"] == 0 else 60, 6), 30, 110))
    ref["bars_sec"] = [float(np.interp(b, grid, clock)) for b in ref["bars"]]


def render(notes: list[dict]) -> np.ndarray:
    bank = {}
    out = np.zeros((int((max(n["end"] for n in notes) + 2) * RATE), 2), dtype=np.float32)
    for n in notes:
        root = 21 + 3 * round((min(n["pitch"], 108) - 21) / 3)
        if (n["pitch"],) not in bank:
            wave = soundfile.read(ROOT / f"public/samples/{root}.mp3", always_2d=True)[0].T
            step = 2 ** ((n["pitch"] - root) / 12)
            x = np.arange(0, wave.shape[1] - 1, step)
            bank[(n["pitch"],)] = np.stack([np.interp(x, np.arange(wave.shape[1]), c) for c in wave], 1)
        wave = bank[(n["pitch"],)]
        length = min(int((n["end"] - n["start"] + 0.18) * RATE), len(wave))
        tail = min(int(0.16 * RATE), length)
        piece = wave[:length] * (n["velocity"] / 100) ** 1.6
        piece[-tail:] *= np.linspace(1, 0, tail)[:, None] ** 2
        a = int(n["start"] * RATE)
        out[a:a + length] += piece[:len(out) - a]
    echo = np.random.default_rng(1).normal(0, 1, (int(1.1 * RATE), 2)) * np.exp(-np.linspace(0, 7, int(1.1 * RATE)))[:, None]
    from scipy.signal import fftconvolve
    wet = np.stack([fftconvolve(out[:, c], echo[:, c])[:len(out)] for c in (0, 1)], 1)
    out = out + 0.12 * wet / (np.abs(wet).max() + 1e-9) * np.abs(out).max()
    out += np.random.default_rng(2).normal(0, 0.0008, out.shape)
    return (0.8 * out / np.abs(out).max()).astype(np.float32)


def build(name: str) -> None:
    path, bpm, rubato = PIECES[name]
    ref = read_score(path)
    perform(ref, bpm, rubato, seed=len(name) + bpm)
    ref["notes"] = [n for n in ref["notes"] if n["start"] < SECONDS]
    for n in ref["notes"]:
        n["end"] = min(n["end"], SECONDS + 1)
    folder = OUT / name
    folder.mkdir(parents=True, exist_ok=True)
    soundfile.write(folder / "audio.wav", render(ref["notes"]), RATE)
    (folder / "truth.json").write_text(json.dumps(ref))
    print(name, len(ref["notes"]), "notes,", ref["time"] + ",", ref["fifths"], "sharps")


if __name__ == "__main__":
    for piece in sys.argv[1:] or PIECES:
        build(piece)
