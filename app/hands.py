"""Splits the notes between the left and the right hand.

Every time keys are pressed, it tries each way to cut the group (low notes left, high notes right), then finds the row of
cuts where the hands stretch and jump the least, listening to the opinion of the PM2S network ("left" on every note).
"""
from __future__ import annotations

from math import log

from .rhythm import group_onsets

LEFT, RIGHT = 1, 0
WIDTH = 60  # options kept at every step
TRUST = 0.3  # how much the PM2S network is trusted


def _reach(low: int, high: int) -> float:
    span = high - low
    if span <= 12:
        return 0.0
    return (span - 12) * 0.9 if span <= 16 else 3.6 + (span - 16) * 3.0


def _place(pitches: list[int], state: tuple, hand: int, now: float) -> tuple[float, tuple]:
    """What it costs this hand to play these notes, and where the hand is afterwards."""
    center, seen, held = state
    held = tuple(h for h in held if h[0] > now + 0.06)
    if not pitches:
        return 0.0, (center, seen, held)
    low, high = pitches[0], pitches[-1]
    middle = (low + high) / 2
    cost = _reach(low, high)
    if len(pitches) > 5:
        cost += 6.0 * (len(pitches) - 5)
    if held:  # notes still held must be within reach too
        cost += 0.5  # a hand that is busy holding gives way to the other
        cost += 0.35 * _reach(min(low, min(h[1] for h in held)), max(high, max(h[1] for h in held)))
    pause = max(now - seen, 0.05)
    cost += abs(middle - center) * 0.075 / (0.6 + min(pause, 2.0))
    home = 50 if hand == LEFT else 71
    cost += max(0.0, (middle - home) if hand == LEFT else (home - middle)) * 0.012
    cost += 1.5 * sum(p > 67 for p in pitches) if hand == LEFT else 1.5 * sum(p < 52 for p in pitches)
    return cost, (middle * 0.65 + center * 0.35, now, held)


def split_hands(notes: list[dict], split: int | None = None) -> list[int]:
    if split is not None:
        return [LEFT if n["pitch"] < split else RIGHT for n in notes]
    groups = group_onsets(notes)
    beam = [(0.0, (50.0, -60.0, ()), (70.0, -60.0, ()), None)]  # at the start the hands may be anywhere
    for group in groups:
        order = sorted(group, key=lambda i: notes[i]["pitch"])
        pitches = [notes[i]["pitch"] for i in order]
        now = notes[group[0]]["start"]
        chance = [min(max(notes[i].get("left", 0.5), 0.02), 0.98) for i in order]
        grown = []
        advice = [-TRUST * (sum(log(p) for p in chance[:k]) + sum(log(1 - p) for p in chance[k:]))
                  for k in range(len(order) + 1)]
        for total, left, right, trail in beam:
            for k in range(len(order) + 1):
                cl, nl = _place(pitches[:k], left, LEFT, now)
                cr, nr = _place(pitches[k:], right, RIGHT, now)
                cost = total + cl + cr + advice[k]
                if nl[0] > nr[0] - 3:  # the hands overlap or cross
                    cost += 1.2 + 0.15 * (nl[0] - nr[0] + 3)
                nl = (nl[0], nl[1], nl[2] + tuple((notes[i]["end"], notes[i]["pitch"]) for i in order[:k]))
                nr = (nr[0], nr[1], nr[2] + tuple((notes[i]["end"], notes[i]["pitch"]) for i in order[k:]))
                grown.append((cost, nl, nr, (trail, order, k)))
        grown.sort(key=lambda s: s[0])
        kept, seen = [], set()
        for s in grown:
            mark = (round(s[1][0]), round(s[2][0]), s[3][2])
            if mark not in seen:
                seen.add(mark)
                kept.append(s)
            if len(kept) == WIDTH:
                break
        beam = kept
    hands = [RIGHT] * len(notes)
    trail = beam[0][3]
    while trail:
        trail, order, k = trail
        for i in order[:k]:
            hands[i] = LEFT
    return hands
