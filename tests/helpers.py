import random

import numpy as np
from cryptography.hazmat.primitives.asymmetric import rsa

ME, FRIEND, STRANGER = "me@example.com", "friend@example.com", "stranger@example.com"
BOT, OTHER_BOT = "123456789:AAHfakefakefakefakefakefakefakefake_-x", "987654321:AAHotherotherotherotherotherother_-x"
SIGNER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def fake(seed: int, beats: int = 64, bpm: float = 100, three: bool = False) -> dict:
    """A made-up piece with every kind of rhythm, chords, long notes and grace notes."""
    rng = random.Random(seed)
    period, notes = 60 / bpm, []
    for b in range(beats):
        t = 0.5 + b * period
        parts = 3 if three else rng.choice([1, 2, 2, 4, 3, 6])
        for k in range(parts):
            if rng.random() < 0.85:
                at = t + k * period / parts + rng.uniform(-0.01, 0.01)
                for p in rng.sample(range(62, 86), rng.choice([1, 1, 1, 2, 3])):
                    notes.append((at, at + rng.choice([0.4, 0.9, 1.5, 3]) * period / parts, p))
        if rng.random() < 0.8:
            notes.append((t, t + rng.choice([0.9, 2, 3.5]) * period, rng.randrange(33, 58)))
        if rng.random() < 0.1:
            notes.append((t - 0.05, t + 0.02, rng.randrange(62, 86)))
    notes = sorted((max(a, 0.01), e, p) for a, e, p in notes)
    beat, down = np.zeros(int((beats * period + 3) * 50)), np.zeros(int((beats * period + 3) * 50))
    for b in range(beats):
        beat[round((0.5 + b * period) * 50)] = 0.9
        if b % 4 == 0:
            down[round((0.5 + b * period) * 50)] = 0.9
    return {"notes": [{"start": a, "end": e, "pitch": p, "velocity": 70} for a, e, p in notes], "pedal": [],
            "pulse": {"rate": 50, "beat": beat.tolist(), "down": down.tolist()}}


def free_playing() -> tuple[dict, list[float]]:
    """A chord in each bar, by a player who takes between 1.5 and 2.8 seconds for it. Beats 1 and 3 are heard clearly."""
    lengths = [2.2, 2.3, 2.1, 2.4, 1.8, 1.7, 1.9, 2.7, 2.8, 2.6, 2.1, 1.6, 1.5, 1.6, 1.8, 2.5] * 2
    downs = (0.5 + np.concatenate([[0], np.cumsum(lengths)])).tolist()
    notes, beat, down = [], np.zeros(int((downs[-1] + 3) * 50)), np.zeros(int((downs[-1] + 3) * 50))
    for m, (a, size) in enumerate(zip(downs, lengths)):
        root = [48, 41, 46, 39, 45, 38, 43, 43][m % 8]
        for k in range(8):
            at = a + size * k / 8
            notes.append({"start": at, "end": at + size / 8, "pitch": root + [24, 28, 31, 28][k % 4], "velocity": 70})
        notes.append({"start": a, "end": a + size * 0.9, "pitch": root, "velocity": 70})
        for k in (0, 2):
            beat[round((a + size * k / 4) * 50)] = 0.95
        down[round(a * 50)] = 0.95
    return {"notes": notes, "pedal": [], "pulse": {"rate": 50, "beat": beat.tolist(), "down": down.tolist()}}, downs[:-1]
