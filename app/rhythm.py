"""From real time in seconds to places on the sheet: beats, bars, rounding the rhythm.

Places on the sheet are counted in ticks, 24 to a quarter note.
"""
from __future__ import annotations

import numpy as np

QUARTER = 24
METERS = {  # time signature: (beats in a bar, ticks in a beat)
    "2/4": (2, 24), "3/4": (3, 24), "4/4": (4, 24),
    "6/8": (2, 36), "9/8": (3, 36), "12/8": (4, 36),
}
# Ways to divide a beat: (parts, penalty). A high penalty means only when it is really needed.
SIMPLE_GRIDS = [(1, 0.0), (2, 0.12), (4, 0.42), (3, 0.75), (6, 1.5), (8, 1.7)]
COMPOUND_GRIDS = [(1, 0.0), (3, 0.1), (6, 0.5), (12, 1.8)]


def group_onsets(notes: list[dict], window: float = 0.035) -> list[list[int]]:
    """Groups notes pressed at almost the same moment into chords."""
    order = sorted(range(len(notes)), key=lambda i: notes[i]["start"])
    groups: list[list[int]] = []
    for i in order:
        if groups:
            last = groups[-1]
            close = notes[i]["start"] - notes[last[-1]]["start"] < window
            whole = notes[i]["start"] - notes[last[0]]["start"] < window * 1.8
            repeat = any(notes[j]["pitch"] == notes[i]["pitch"] for j in last)
            if close and whole and not repeat:
                last.append(i)
                continue
        groups.append([i])
    return groups


REPEAT = 2.0  # how much a repeating pattern counts when guessing the beats in a bar
RATE = 50  # frames per second while looking for beats


def _evidence(notes: list[dict], pulse: dict, frames: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """How believable each frame is as a beat, and what is added if it opens a bar or sits inside one."""
    def fit(x):
        x = np.interp(np.arange(frames) / RATE, np.arange(len(x)) / pulse["rate"], x, right=0)
        return wide(x)

    def wide(x):  # allow one frame of error
        side = np.pad(x, 1)
        return np.maximum(x, 0.85 * np.maximum(side[2:], side[:-2]))

    beat, down = fit(np.array(pulse["beat"])), fit(np.array(pulse["down"]))
    start = np.array([n["start"] for n in notes])
    pitch = np.array([n["pitch"] for n in notes])
    frame = np.minimum(np.round(start * RATE).astype(int), frames - 1)

    hits = np.zeros(frames)
    np.add.at(hits, frame, [n["velocity"] / 64 for n in notes])
    hits = np.sqrt(hits)
    hits = np.clip(hits / (np.percentile(hits[hits > 0.1], 90) + 1e-9), 0, 1)

    bass, chroma = np.zeros(frames), np.zeros((frames + 1, 12))
    for n, s, p, t in zip(notes, start, pitch, frame):
        if p < 57 and p <= pitch[(start > s - 1.2) & (start < s + 1.2)].min() + 1:
            bass[t] = 1
        stop = min(int(min(n["end"], s + 1.2) * RATE) + 1, frames)
        chroma[t:stop, p % 12] += n["velocity"] / 64 * (1.6 if p < 55 else 1)
    # The harmony changes: compare the notes ringing in the next 0.9 seconds with the last 0.9.
    total, span, at = np.cumsum(np.vstack([np.zeros(12), chroma]), 0), int(0.9 * RATE), np.arange(frames)
    after = total[np.minimum(at + span, frames)] - total[at]
    before = total[at] - total[np.maximum(at - span, 0)]
    moved = 1 - (after * before).sum(1) / (np.linalg.norm(after, axis=1) * np.linalg.norm(before, axis=1) + 1e-6)
    moved[:span] = 0

    p = np.clip(0.85 * beat + 0.12 * wide(hits), 0.02, 0.95)
    d = np.clip(down, 0.05, 0.95)
    first = 0.8 * np.log(d / 0.25) + 3 * (moved - 0.35) + 1.5 * (wide(bass) - 0.25)
    other = 0.8 * np.log((1 - d) / 0.75)
    return np.log(13 * p / (1 - p)), first, other


def _track(notes: list[dict], pulse: dict, tempo: float, meters: list[int]) -> dict[int, tuple[float, np.ndarray, int]]:
    """Finds beats and bars at the same time (dynamic programming over time, place in the bar, and tempo).

    Solo players stretch time a lot, so the tempo may change on every beat at a moderate price. If the price is too
    high, it would rather skip a beat, and more than a bar of notes gets squeezed into one.
    Returns {beats in a bar: (average score of a beat, the beats, the first beat that opens a bar)}.
    """
    begin = min(n["start"] for n in notes)
    frames = int((max(n["start"] for n in notes) + 1.2) * RATE)
    beat, first, other = _evidence(notes, pulse, frames)
    base = 60 / tempo * RATE
    periods = np.unique(np.round(base * np.exp(np.arange(-0.47, 0.471, 0.035))).astype(int))
    count = len(periods)
    change = np.minimum(8 * np.abs(np.log(periods[:, None] / periods[None, :])), 8)
    unlike = 3 * np.log2(periods / base) ** 2
    states = [(k, j) for k in meters for j in range(k)]
    prior = np.array([states.index((k, (j - 1) % k)) for k, j in states])
    gain = np.where([j == 0 for _, j in states], (beat + first)[:, None], (beat + other)[:, None])
    pad = int(periods.max())
    value = np.full((pad + frames, len(states), count), -1e9)
    source = np.full((frames, len(states), count), -1, np.int16)
    for t in range(frames):
        options = value[pad + t - periods] - change[:, None, :]  # (new tempo, place, old tempo)
        pick = options.argmax(-1)
        best = np.take_along_axis(options, pick[..., None], -1)[..., 0] - unlike[:, None]
        best, pick = best[:, prior], pick[:, prior]
        fresh = -1.5 * max(0.0, t / RATE - begin) - (5 if t < begin * RATE - 3 else 0)  # start counting here
        source[t] = np.where(best < fresh, -1, pick).T
        value[pad + t] = np.maximum(best, fresh).T + gain[t][:, None]
    found, tail = {}, max(frames - int(1.3 * RATE), 0)
    for k in meters:
        mine = [i for i, state in enumerate(states) if state[0] == k]
        end = value[pad + tail:, mine]
        t, s, i = np.unravel_index(int(end.argmax()), end.shape)
        total, t, s = float(end[t, s, i]), t + tail, mine[s]
        path = []
        while True:
            path.append((t / RATE, states[s][1]))
            step = source[t, s, i]
            if step < 0:
                break
            t, s, i = t - periods[i], prior[s], step
        path.reverse()
        found[k] = (total / len(path), np.array([x for x, _ in path]), -path[0][1] % k)
    return found


def _raw_tempo(beat: np.ndarray, rate: float) -> float:
    """The tempo the beat finder heard. When it hesitates between two that are double each other, take the moderate one."""
    peaks = [t for t in range(1, len(beat) - 1)
             if beat[t] > 0.3 and beat[t] >= beat[t - 1] and beat[t] > beat[t + 1]]
    gaps = np.diff(peaks) / rate
    gaps = gaps[(gaps > 0.22) & (gaps < 2.0)]
    if len(gaps) < 4:
        return 90.0
    best = None
    for g in gaps:
        for k in (0.5, 1, 2):
            c = g * k
            share = gaps[np.abs(gaps / c - 1) < 0.12].sum() / gaps.sum()
            score = 1.5 * share - abs(np.log2(60 / c / 105))
            if best is None or score > best[0]:
                best = (score, c)
    near = gaps[np.abs(gaps / best[1] - 1) < 0.12]
    return 60 / float(np.median(near) if len(near) else best[1])


def _snap(beats: np.ndarray, times: np.ndarray, power: np.ndarray) -> np.ndarray:
    """Moves a beat to the moment a key was pressed, if there is one very close."""
    out = beats.copy()
    period = float(np.median(np.diff(beats)))
    for k, b in enumerate(beats):
        near = np.where(np.abs(times - b) < min(0.07, 0.13 * period))[0]
        if len(near):
            out[k] = times[near[np.argmax(power[near] * np.exp(-((times[near] - b) / 0.05) ** 2))]]
    return np.maximum.accumulate(out + np.arange(len(out)) * 1e-6)


def _repeats(notes: list[dict], grid: np.ndarray) -> dict[int, float]:
    """Does the pattern repeat after 2, 3 or 4 beats? A waltz gives itself away here."""
    count = len(grid)
    shape = np.zeros((count, 12))
    for n in notes:
        slot = int(round(float(np.interp(n["start"], grid, np.arange(count))) * 4))
        if slot // 4 < count:
            shape[slot // 4, slot % 4 * 3 + (n["pitch"] >= 52) + (n["pitch"] >= 67)] += 1
    shape = np.sqrt(np.minimum(shape, 3))
    shape -= shape.mean(0)
    shape /= np.linalg.norm(shape, axis=1, keepdims=True) + 1e-6
    lags = range(1, min(13, max(count - 4, 1)))
    alike = {k: float((shape[k:] * shape[:-k]).sum(1).mean()) for k in lags}
    out = {}
    for k in (2, 3, 4):
        same = [v for lag, v in alike.items() if lag % k == 0]
        other = [v for lag, v in alike.items() if lag % k]
        out[k] = float(np.mean(same) - np.mean(other)) if same and other else 0.0
    return out


def _choose_meter(notes: list[dict], found: dict[int, tuple[float, np.ndarray, int]]) -> int:
    """2, 3 or 4 beats in a bar: whichever fits the bar starts that were heard and the repeating pattern best."""
    def rate(k):
        return found[k][0] + REPEAT * _repeats(notes, found[k][1])[k]

    even = 4 if rate(4) > rate(2) - 0.5 else 2  # when in doubt take 4/4, as most popular music is
    return 3 if rate(3) > max(rate(2), rate(4)) else even


def follow(notes: list[dict], pulse: dict) -> dict:
    """The slow part of lay_beats, for every meter at the tempo that was heard. Worked out once, where the song is transcribed,
    so that the website can draw a sheet at once."""
    found = _track(notes, pulse, _raw_tempo(np.array(pulse["beat"]), pulse["rate"]), [2, 3, 4])
    return {str(k): [total, beats.tolist(), phase] for k, (total, beats, phase) in found.items()}


def lay_beats(notes: list[dict], pulse: dict, bpm: float | None = None, per_bar: int | None = None, tracks: dict | None = None) -> dict:
    """The beats of the whole piece. bpm counts beats here, not quarter notes. tracks is what follow() found."""
    first, last = min(n["start"] for n in notes), max(n["start"] for n in notes)
    tempo = bpm or _raw_tempo(np.array(pulse["beat"]), pulse["rate"])
    if tracks and not bpm:
        found = {int(k): (total, np.array(beats), phase) for k, (total, beats, phase) in tracks.items()}
    else:
        found = _track(notes, pulse, tempo, [per_bar] if per_bar else [2, 3, 4])
    count = per_bar or _choose_meter(notes, found)
    _, grid, phase = found[count]
    if len(grid) < 4:
        grid, phase = np.arange(first, last + 2, 60 / tempo), 0
    times = np.array([n["start"] for n in notes])
    grid = _snap(grid, times, np.array([float(n["velocity"]) for n in notes]))
    head, tail = np.median(np.diff(grid[:6])), np.median(np.diff(grid[-6:]))
    front = np.arange(grid[0] - head, first - 0.06 - head, -head)[::-1]
    back = np.arange(grid[-1] + tail, last + 2.5 * tail, tail)
    grid = np.concatenate([front, grid, back])
    return {"grid": grid, "per_bar": count, "phase": (phase + len(front)) % count,
            "bpm": 60 / float(np.median(np.diff(grid)))}


def to_beats(times, grid: np.ndarray) -> np.ndarray:
    return np.interp(times, grid, np.arange(len(grid)))


def looks_compound(positions: np.ndarray, count: int) -> bool:
    """If most beats divide in three, this is 6/8, 9/8 or 12/8."""
    three = two = 0
    for b in range(count):
        frac = positions[(positions >= b - 0.1) & (positions < b + 0.9)] - b
        inner = frac[(frac > 0.14) & (frac < 0.86)]
        if not len(inner):
            continue
        err3 = np.mean(np.min(np.abs(inner[:, None] - np.array([1 / 3, 2 / 3])), axis=1))
        err2 = np.mean(np.min(np.abs(inner[:, None] - np.array([0.25, 0.5, 0.75])), axis=1))
        three, two = three + (err3 < err2), two + (err3 >= err2)
    return three >= 8 and three > 2.2 * two


def quantize(positions: np.ndarray, compound: bool) -> tuple[np.ndarray, dict[int, int]]:
    """Rounds the places of one hand, given in beats, in rising order.

    Returns the tick of each place and how each beat is divided. The division is chosen for the whole row of beats
    at once, so that two neighbours do not switch for no reason.
    """
    grids = COMPOUND_GRIDS if compound else SIMPLE_GRIDS
    unit = 36 if compound else 24
    if not len(positions):
        return np.zeros(0, int), {}
    first, last = int(np.floor(positions[0] + 0.12)), int(np.floor(positions[-1] + 0.12))
    beats = range(first, last + 1)
    # Where a beat ends depends on its division, so a note right before the next beat belongs to the next beat.
    options = {}
    for b in beats:
        inside = np.where((positions >= b - 0.12) & (positions < b + 0.88))[0]
        frac = positions[inside] - b
        row = []
        for parts, penalty in grids:
            slot = np.round(np.clip(frac, 0, 1) * parts).astype(int)
            slot = np.minimum(slot, parts - 1) if parts > 1 else np.zeros(len(frac), int)
            miss = np.abs(frac - slot / parts)
            clash = len(slot) - len(set(slot.tolist()))
            needed = parts == 1 or (len(slot) and np.any(slot > 0))
            row.append((float(np.sum((miss / 0.09) ** 2) + 9 * clash + penalty
                              + (0 if needed else 1.0)), slot))
        options[b] = (inside, row)
    ternary = {3, 6} if not compound else set()
    best = [options[first][1][g][0] for g in range(len(grids))]
    trail = []
    for b in list(beats)[1:]:
        step, now = [], []
        for g, (parts, _) in enumerate(grids):
            change = [best[h] + (0.5 if (parts in ternary) != (grids[h][0] in ternary)
                                 and grids[h][0] != 1 and parts != 1 else 0) for h in range(len(grids))]
            h = int(np.argmin(change))
            step.append(h)
            now.append(change[h] + options[b][1][g][0])
        trail.append(step)
        best = now
    g = int(np.argmin(best))
    chosen = {last: g}
    for b, step in zip(reversed(list(beats)[1:]), reversed(trail)):
        g = step[g]
        chosen[b - 1] = g
    ticks, division = np.zeros(len(positions), int), {}
    for b in beats:
        inside, row = options[b]
        parts = grids[chosen[b]][0]
        division[b] = parts
        ticks[inside] = b * unit + row[chosen[b]][1] * (unit // parts)
    return ticks, division
