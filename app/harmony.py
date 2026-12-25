"""Finds the key, spells the notes (F sharp or G flat) and names the chords."""
from __future__ import annotations

import numpy as np

from .words import say

# Weight of each degree in a major and a minor key (Temperley, 1999).
MAJOR = np.array([5, 2, 3.5, 2, 4.5, 4, 2, 4.5, 2, 3.5, 1.5, 4])
MINOR = np.array([5, 2, 3.5, 4.5, 2, 4, 2, 4.5, 3.5, 2, 1.5, 4])
FIFTHS_MAJOR = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1}
STEPS = "FCGDAEB"

CHORDS = {  # name: (notes above the root, kind in MusicXML, bonus for common chords)
    "": ((0, 4, 7), "major", 0.06),
    "m": ((0, 3, 7), "minor", 0.06),
    "7": ((0, 4, 7, 10), "dominant", 0.0),
    "maj7": ((0, 4, 7, 11), "major-seventh", -0.03),
    "m7": ((0, 3, 7, 10), "minor-seventh", -0.02),
    "dim": ((0, 3, 6), "diminished", -0.05),
    "dim7": ((0, 3, 6, 9), "diminished-seventh", -0.05),
    "m7b5": ((0, 3, 6, 10), "half-diminished", -0.05),
    "sus4": ((0, 5, 7), "suspended-fourth", -0.07),
}


def find_key(notes: list[dict]) -> dict:
    """The {"tonic": 0-11, "minor": bool} that fits the whole piece best."""
    weight = np.zeros(12)
    for n in notes:
        weight[n["pitch"] % 12] += min(n["end"] - n["start"], 1.5) ** 0.5
    weight /= weight.sum() or 1
    # The first and last bass notes are usually the tonic, which tells a major key from its relative minor.
    order = sorted(notes, key=lambda n: n["start"])
    closing = [n for n in order if n["start"] > order[-1]["start"] - 0.3]
    bass_end = min(n["pitch"] for n in closing) % 12
    opening = [n for n in order if n["start"] < order[0]["start"] + 2.5]
    bass_start = min(n["pitch"] for n in opening) % 12
    best = None
    for tonic in range(12):
        for minor, profile in ((False, MAJOR), (True, MINOR)):
            shape = np.roll(profile, tonic)
            score = float(np.corrcoef(weight, shape)[0, 1])
            score += 0.05 * (bass_end == tonic) + 0.03 * (bass_start == tonic)
            if best is None or score > best[0]:
                best = (score, tonic, minor)
    return {"tonic": best[1], "minor": best[2]}


def fifths_of(tonic: int, minor: bool) -> int:
    """Number of accidentals in the key: positive for sharps, negative for flats."""
    return FIFTHS_MAJOR[(tonic + 3) % 12 if minor else tonic % 12]


def spell(pitch: int, fifths: int) -> tuple[str, int, int]:
    """(step, accidental, octave) that suits the key signature."""
    # On the circle of fifths, take the spelling closest to the key: from 3 steps left to 8 steps right.
    place = (pitch % 12) * 7 % 12  # C = 0, G = 1, D = 2...
    while place > fifths + 8:
        place -= 12
    while place < fifths - 3:
        place += 12
    step = STEPS[(place + 1) % 7]
    alter = (place + 1) // 7
    natural = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[step]
    return step, alter, (pitch - alter - natural) // 12 - 1


def pitch_name(pitch_class: int, fifths: int) -> str:
    step, alter, _ = spell(60 + pitch_class % 12, fifths)
    return step + {-2: "bb", -1: "b", 0: "", 1: "#", 2: "x"}[alter]


def key_name(key: dict) -> str:
    note = pitch_name(key["tonic"], fifths_of(key["tonic"], key["minor"]))
    return say("{note} minor" if key["minor"] else "{note} major", note=note)


def find_chords(notes: list[dict], bar: int, beat: int, offset: int, total: int) -> list[dict]:
    """A chord for every beat. Changing costs something, so it only changes when that is clearly heard.

    notes use "on", "off" (ticks, already held by the pedal), "pitch", "velocity".
    offset is the tick of the first barline.
    """
    first = offset - bar if offset > 0 else offset
    slots = list(range(first, total, beat))
    if not slots:
        return []
    names = [(root, kind) for root in range(12) for kind in CHORDS]
    masks = np.zeros((len(names), 12))
    for i, (root, kind) in enumerate(names):
        for tone in CHORDS[kind][0]:
            masks[i, (root + tone) % 12] = 1
    bonus = np.array([CHORDS[k][2] for _, k in names])
    size = masks.sum(1)
    table, basses = [], []
    for s in slots:
        chroma, lowest = np.zeros(12), None
        for n in notes:
            overlap = min(n["off"], s + beat) - max(n["on"], s)
            if overlap <= 0:
                continue
            chroma[n["pitch"] % 12] += (overlap / beat) ** 0.5 * (n["velocity"] / 80) * (1.5 if n["pitch"] < 55 else 1)
            if lowest is None or n["pitch"] < lowest:
                lowest = n["pitch"]
        basses.append(lowest)
        if chroma.sum() == 0:
            table.append(np.zeros(len(names)))
            continue
        chroma /= chroma.sum()
        inside = masks @ chroma
        covered = (masks * (chroma > 0.05)).sum(1) / size
        row = inside + 0.45 * covered + bonus
        for i, (root, _) in enumerate(names):
            if lowest % 12 == root:
                row[i] += 0.16
        table.append(row)
    best, trail = table[0].copy(), []
    for k in range(1, len(slots)):
        place = (slots[k] - offset) % bar
        change = 0.18 if place == 0 else 0.32 if bar == 4 * beat and place == 2 * beat else 0.55
        top = int(np.argmax(best))
        stay = best >= best[top] - change
        trail.append(np.where(stay, np.arange(len(names)), top))
        best = np.where(stay, best, best[top] - change) + table[k]
    i = int(np.argmax(best))
    path = [i]
    for step in reversed(trail):
        i = int(step[i])
        path.append(i)
    path.reverse()
    out: list[dict] = []
    for k, i in enumerate(path):
        if basses[k] is None and not out:
            continue
        root, kind = names[i]
        if out and (out[-1]["root"], out[-1]["kind"]) == (root, kind):
            continue
        tones = {(root + t) % 12 for t in CHORDS[kind][0]}
        bass = basses[k] % 12 if basses[k] is not None else root
        out.append({"at": max(slots[k], 0), "root": root, "kind": kind,
                    "bass": bass if bass in tones and bass != root else None})
    return out
