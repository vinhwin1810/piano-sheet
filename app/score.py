"""Puts everything together: from what the models heard to notes with a place and a length on the sheet."""
from __future__ import annotations

import bisect
from collections import defaultdict

import numpy as np

from . import harmony, rhythm
from .hands import LEFT, RIGHT, split_hands
from .words import say

DEFAULTS = {"time": "auto", "bpm": None, "bar_shift": 0, "split": None, "transpose": 0, "chords": True}


class ScoreError(Exception):
    """The reason can be shown to the user."""


def _clean(heard: list[dict]) -> list[dict]:
    notes = [dict(n) for n in heard if n["end"] - n["start"] > 0.025 and n["velocity"] >= 12]
    return sorted(notes, key=lambda n: (n["start"], n["pitch"]))


def _merge_rolls(notes: list[dict], groups: list[list[int]]) -> tuple[list[list[int]], set[int]]:
    """A rolled chord, or keys pressed slightly apart and held together, is written as one chord."""
    first = [min(notes[i]["start"] for i in g) for g in groups]
    out, rolled = [list(groups[0])], set()
    for k in range(1, len(groups)):
        g, last = groups[k], out[-1]
        start = first[k]
        gap = start - max(notes[i]["start"] for i in last)
        rising = min(notes[i]["pitch"] for i in g) > max(notes[i]["pitch"] for i in last)
        holding = all(notes[i]["end"] > start + 0.2 for i in last)
        begin = notes[last[0]]["start"]
        before = begin - max(notes[i]["start"] for i in out[-2]) if len(out) > 1 else 9
        after = first[k + 1] - start if k + 1 < len(groups) else 9
        lonely = before > 0.25 and (after > 0.25 or after < 0.12)  # not in the middle of a fast run
        fresh = not {notes[i]["pitch"] for i in g} & {notes[i]["pitch"] for i in last}
        if holding and fresh and start - begin < 0.35 and (gap < 0.075 and rising or gap < 0.12 and lonely):
            last.extend(g)
            if rising and len(last) > 2 and start - begin > 0.09:
                rolled.add(len(out) - 1)
        else:
            out.append(list(g))
    return out, rolled


def _find_graces(notes: list[dict], hands: list[int], groups: list[list[int]]) -> dict[int, int]:
    """Grace notes right before a main note. Returns {grace note: group of its main note}."""
    graces = {}
    for hand in (RIGHT, LEFT):
        mine = [(k, [i for i in g if hands[i] == hand]) for k, g in enumerate(groups)]
        mine = [(k, g) for k, g in mine if g]
        start = [notes[g[0]]["start"] for _, g in mine]
        for a in range(len(mine) - 1):
            g, (k2, h) = mine[a][1], mine[a + 1]
            if len(g) != 1:
                continue
            n = notes[g[0]]
            quick = start[a + 1] - start[a] < 0.085 and n["end"] - n["start"] < 0.16
            alone = (a == 0 or start[a] - start[a - 1] > 0.16) and \
                    (a + 2 >= len(mine) or start[a + 2] - start[a + 1] > 0.16)
            near = min(abs(notes[i]["pitch"] - n["pitch"]) for i in h) <= 3
            if quick and alone and near:
                graces[g[0]] = k2
    return graces


def _snap_end(tick: float, start: int, division: dict[int, int], unit: int) -> int:
    beat = int(tick // unit)
    step = unit // max(division.get(beat, 2 if unit == 24 else 3), 1)
    return max(int(round(tick / step)) * step, start)


def _assign_voices(items: list[dict], bar_of, unit: int) -> None:
    """One voice whenever one is enough. A second one only when a long note is held while others keep moving."""
    by_bar = defaultdict(list)
    for it in items:
        it["voice"] = 1
        by_bar[bar_of(it["on"])].append(it)
    for bar in by_bar.values():
        starts = sorted({it["on"] for it in bar})
        weight = {"top": 0, "bottom": 0}
        for it in bar:
            it["held"] = None
            later = [s for s in starts if s > it["on"]]
            if not later or it["off"] - later[0] < 0.75 * unit:
                continue
            under = [o["pitch"] for o in bar if it["on"] < o["on"] < it["off"] - unit // 4]
            same = [o["pitch"] for o in bar if o["on"] == it["on"] and o is not it]
            if under and it["pitch"] > max(under) and it["pitch"] > max(same, default=0):
                it["held"] = "top"
            elif under and it["pitch"] < min(under) and it["pitch"] < min(same, default=200):
                it["held"] = "bottom"
            if it["held"]:
                weight[it["held"]] += it["off"] - later[0]
        side = max(weight, key=weight.get)
        if weight[side] < unit:
            continue
        keep, move = (1, 2) if side == "top" else (2, 1)
        active = None  # the note being held
        for s in starts:
            group = [it for it in bar if it["on"] == s]
            if active and active["off"] <= s:
                active = None
            holder = next((it for it in group if it["held"] == side), None)
            for it in group:
                beyond = active and (it["pitch"] > active["pitch"]) == (side == "top")
                if holder:
                    it["voice"] = keep if it is holder else move
                elif active:
                    it["voice"] = keep if beyond else move
                else:
                    it["voice"] = 1
            if holder or (active and any(it["voice"] == keep for it in group)):
                active = holder or max((it for it in group if it["voice"] == keep), key=lambda i: i["off"])


def _set_lengths(items: list[dict], pedal_off, bar_end, unit: int) -> list[dict]:
    """Joins notes of the same voice and moment into chords and picks lengths that are easy to read."""
    chords = []
    for voice in (1, 2):
        mine = defaultdict(list)
        for it in items:
            if it["voice"] == voice:
                mine[it["on"]].append(it)
        starts = sorted(mine)
        for k, s in enumerate(starts):
            group = mine[s]
            played = max(it["off"] for it in group) - s
            limit = starts[k + 1] if k + 1 < len(starts) else bar_end(s)
            if voice == 2:
                limit = min(limit, bar_end(s))
            room = limit - s
            ringing = min(max(pedal_off(it) for it in group), limit) - s
            if played >= 0.5 * room or room <= unit or ringing >= 0.8 * room:
                length = room
            else:  # a real rest: hold the note to the end of the beat, then write the rest
                length = min(room, -(-max(played, 1) // unit) * unit - s % unit)
                if length <= 0:
                    length = min(room, unit)
            chords.append({"on": s, "len": int(length), "voice": voice, "notes": group,
                           "roll": any(it.get("roll") for it in group)})
    return sorted(chords, key=lambda c: (c["on"], c["voice"]))


def _clefs(chords: list[dict], hand: int, bars: list[int], bar_of) -> list[str]:
    pitches = defaultdict(list)
    for c in chords:
        pitches[bar_of(c["on"])] += [it["pitch"] for it in c["notes"]]
    home, other = ("G", "F") if hand == RIGHT else ("F", "G")
    out = [home] * len(bars)
    away = []
    for b in range(len(bars)):
        p = pitches.get(b)
        far = bool(p) and ((np.mean(p) < 53 and max(p) < 62) if hand == RIGHT else (np.mean(p) > 66 and min(p) > 58))
        away.append(far or (not p and bool(away) and away[-1]))
    b = 0
    while b < len(bars):  # change the clef only when it lasts two bars or more
        e = b
        while e < len(bars) and away[e]:
            e += 1
        if e - b >= 2:
            out[b:e] = [other] * (e - b)
        b = max(e, b + 1)
    return out


def prepare(heard: dict) -> dict:
    """Adds the two parts that take long and do not depend on most settings: the beats and the hands."""
    notes = _clean(heard["notes"])
    if len(notes) < 4:
        raise ScoreError(say("No piano was heard in this recording."))
    return heard | {"tracks": rhythm.follow(notes, heard["pulse"]), "hands": split_hands(notes, None)}


def build(heard: dict, settings: dict | None = None) -> dict:
    s = {**DEFAULTS, **(settings or {})}
    tracks = heard.get("tracks")
    notes = _clean(heard["notes"])
    if len(notes) < 4:
        raise ScoreError(say("No piano was heard in this recording."))

    # 1. Beats and time signature
    meter = s["time"] if s["time"] in rhythm.METERS else None
    if meter:
        per_bar, unit = rhythm.METERS[meter]
        frame = rhythm.lay_beats(notes, heard["pulse"], s["bpm"] and s["bpm"] * 24 / unit, per_bar, tracks)
    else:
        frame = rhythm.lay_beats(notes, heard["pulse"], s["bpm"], None, tracks)
        spots = np.sort(rhythm.to_beats([n["start"] for n in notes], frame["grid"]))
        unit = 36 if rhythm.looks_compound(spots, len(frame["grid"])) else 24
        if unit == 36 and s["bpm"]:
            frame = rhythm.lay_beats(notes, heard["pulse"], s["bpm"] / 1.5)
        per_bar = frame["per_bar"]
        meter = next(k for k, v in rhythm.METERS.items() if v == (per_bar, unit))
    compound = unit == 36
    grid = frame["grid"]
    bar = per_bar * unit

    # 2. Hands, rolled chords, grace notes
    hands = heard["hands"] if "hands" in heard and s["split"] is None else split_hands(notes, s["split"])
    groups, rolled = _merge_rolls(notes, rhythm.group_onsets(notes))
    graces = _find_graces(notes, hands, groups)
    group_of = {i: k for k, g in enumerate(groups) for i in g}
    when = []
    for g in groups:
        real = [i for i in g if i not in graces] or g
        when.append(float(np.average([notes[i]["start"] for i in real],
                                     weights=[notes[i]["velocity"] for i in real])))
    spots = rhythm.to_beats(when, grid)
    drift = spots - np.round(spots)
    near = drift[np.abs(drift) < 0.15]
    if len(near) > 8:  # the beat finder is often off from the piano by a steady bit
        spots = spots - float(np.median(near))

    # 3. Round the rhythm, one hand at a time
    ticks, division = {}, {}
    for hand in (RIGHT, LEFT):
        mine = sorted({group_of[i] for i in range(len(notes)) if hands[i] == hand and i not in graces})
        # Hands that play together must land together: the left hand follows where the right hand was placed.
        there = np.maximum.accumulate([ticks[RIGHT][k] / unit if k in ticks.get(RIGHT, {}) else spots[k] for k in mine])
        t, division[hand] = rhythm.quantize(there, compound)
        ticks[hand] = dict(zip(mine, t.tolist()))

    # 4. Barlines, with a pickup bar when the piece does not start on beat one
    begin = min(min(t.values()) for t in ticks.values() if t)
    phase = (frame["phase"] + s["bar_shift"]) % per_bar
    first_beat = begin // unit
    lead = (first_beat - phase) % per_bar  # beats missing from the first bar
    origin = first_beat * unit
    pickup = (per_bar - lead) * unit if lead else 0

    pedals = heard.get("pedal") or []
    pedal_starts = [p[0] for p in pedals]

    def ring(end: float) -> float:
        k = bisect.bisect_right(pedal_starts, end) - 1
        return pedals[k][1] if k >= 0 and pedals[k][1] > end else end

    def beat_tick(sec: float) -> float:
        return float(rhythm.to_beats([sec], grid)[0]) * unit

    items: dict[int, list[dict]] = {RIGHT: [], LEFT: []}
    taken = {}
    ornament = defaultdict(list)
    for i, n in enumerate(notes):
        hand = hands[i]
        if i in graces:
            ornament[(hand, ticks[hand].get(graces[i]))].append(n["pitch"])
            continue
        on = ticks[hand][group_of[i]]
        off = _snap_end(beat_tick(n["end"]), on, division[hand], unit)
        key = (on, n["pitch"])
        if key in taken:  # two presses landed on one spot: keep the longer note
            taken[key]["off"] = max(taken[key]["off"], off - origin)
            continue
        item = {"on": on - origin, "off": off - origin, "ring": beat_tick(ring(n["end"])) - origin,
                "pitch": n["pitch"], "velocity": n["velocity"], "hand": hand,
                "roll": group_of[i] in rolled}
        taken[key] = item
        items[hand].append(item)

    last = max(it["on"] for h in items.values() for it in h)
    bars = [0]
    if pickup:
        bars.append(pickup)
    while bars[-1] + (pickup if len(bars) == 1 and pickup else bar) <= last:
        bars.append(bars[-1] + bar)
    end = bars[-1] + (pickup if len(bars) == 1 and pickup else bar)

    def bar_of(t: int) -> int:
        return bisect.bisect_right(bars, t) - 1

    def bar_end(t: int) -> int:
        k = bar_of(t)
        return bars[k + 1] if k + 1 < len(bars) else end

    # 5. Transpose, voices, lengths
    shift = int(s["transpose"])
    key = harmony.find_key(notes)
    key = {"tonic": (key["tonic"] + shift) % 12, "minor": key["minor"]}
    fifths = harmony.fifths_of(key["tonic"], key["minor"])
    for hand in items:
        for it in items[hand]:
            it["pitch"] += shift
            if it["pitch"] < 21:
                it["pitch"] += 12
            elif it["pitch"] > 108:
                it["pitch"] -= 12
    staves = {}
    for hand in (RIGHT, LEFT):
        _assign_voices(items[hand], bar_of, unit)
        staves[hand] = _set_lengths(items[hand], lambda it: it["ring"], bar_end, unit)
        for c in staves[hand]:
            c["graces"] = [p + shift for p in ornament.get((hand, c["on"] + origin), [])] if c["voice"] == 1 else []

    chords = []
    if s["chords"]:
        ringing = [{"on": it["on"], "off": max(it["off"], min(it["ring"], it["on"] + bar)),
                    "pitch": it["pitch"], "velocity": it["velocity"]} for h in items.values() for it in h]
        for c in harmony.find_chords(ringing, bar, unit, pickup, end):
            name = harmony.pitch_name(c["root"], fifths) + c["kind"]
            if c["bass"] is not None:
                name += "/" + harmony.pitch_name(c["bass"], fifths)
            chords.append({**c, "name": name})

    quarter = frame["bpm"] * unit / rhythm.QUARTER
    first = int(first_beat)
    clock = [[(b - first) * unit, round(float(grid[b]), 3)] for b in range(max(first, 0), len(grid))]
    return {
        "meter": meter, "unit": unit, "bar": bar, "bars": bars, "end": end, "pickup": bool(pickup),
        "bpm": round(quarter), "key": key, "fifths": fifths, "key_name": harmony.key_name(key),
        "staves": staves, "clefs": {h: _clefs(staves[h], h, bars, bar_of) for h in staves},
        "chords": chords, "clock": clock, "per_bar": per_bar,
    }
