"""Writes the score as MusicXML and MIDI."""
from __future__ import annotations

import io
from collections import defaultdict
from xml.sax.saxutils import escape

from .harmony import CHORDS, spell
from .hands import LEFT, RIGHT

SIMPLE = {3: ("32nd", 0), 6: ("16th", 0), 9: ("16th", 1), 12: ("eighth", 0), 18: ("eighth", 1),
          24: ("quarter", 0), 36: ("quarter", 1), 48: ("half", 0), 72: ("half", 1),
          96: ("whole", 0), 144: ("whole", 1)}
TUPLET = {4: ("16th", 0), 8: ("eighth", 0), 12: ("eighth", 1), 16: ("quarter", 0)}
FLAGS = {"eighth": 1, "16th": 2, "32nd": 3}
ACCIDENTAL = {-2: "flat-flat", -1: "flat", 0: "natural", 1: "sharp", 2: "double-sharp"}


def _level(x: int, bar: int, unit: int) -> int:
    """How strong a place in the bar is: start of the bar, middle, start of a beat, half a beat..."""
    if x % bar == 0:
        return 4
    if bar == 4 * unit and x == 2 * unit:
        return 3
    if x % unit == 0:
        return 2
    if x % 12 == 0:
        return 1
    return 0 if x % 6 == 0 else -1


def cut(a: int, b: int, bar: int, unit: int, rest: bool = False) -> list[tuple[int, int]]:
    """Cuts a length into notes that can be written down and still show the beats."""
    size = b - a
    inner = [x for x in range(a + 1, b) if x % 3 == 0]
    if not inner:
        return [(a, b)]
    top = max(_level(x, bar, unit) for x in inner)
    la, lb = _level(a, bar, unit), _level(b, bar, unit)
    compound = unit == 36
    if compound:
        written = size in (3, 6, 12, 18, 24, 36, 72, 144)
        if top >= 2:
            fits = la >= 2 and lb >= 2 and size in (72, 144) and (top < 3 or la == 4)
        elif rest:
            fits = la >= top and size != 18
        else:
            fits = max(la, lb) >= top or size == 12
    else:
        written = size in SIMPLE and not (rest and SIMPLE[size][1])
        fits = la >= top if rest else (
            max(la, lb) >= top
            or (size == 24 and la == 1 and top == 2)      # eighth, quarter, eighth
            or (size == 12 and la == 0 and top == 1)      # sixteenth, eighth, sixteenth
            or (size == 48 and la == 2 and top == 3))     # quarter, half, quarter
    if written and fits:
        return [(a, b)]
    spots = [x for x in inner if _level(x, bar, unit) == top]
    x = spots[-1] if la >= lb else spots[0]
    return cut(a, x, bar, unit, rest) + cut(x, b, bar, unit, rest)


def _tuplet_beats(events: list[tuple[int, int, dict | None]], length: int, unit: int) -> set[int]:
    if unit == 36:
        return set()
    return {x // unit for a, b, _ in events for x in (a, b) if 0 < x < length and x % 3}


def _pieces(events, length: int, bar: int, unit: int, lead: int) -> list[dict]:
    """Cuts the events of one voice in one bar into the notes that go on paper."""
    tuplets = _tuplet_beats(events, length, unit)
    out = []
    for a, b, chord in events:
        edges = sorted({a, b} | {x for t in tuplets for x in (t * unit, (t + 1) * unit) if a < x < b})
        parts = []
        for x, y in zip(edges, edges[1:]):
            if x // unit in tuplets:
                size = y - x
                if size == unit:
                    parts.append((x, y, False))
                elif size == 20:
                    mid = x + 16 if x % unit == 0 else x + 4
                    parts += [(x, mid, True), (mid, y, True)]
                else:
                    parts.append((x, y, True))
            else:
                parts += [(p + 0, q + 0, False) for p, q in
                          ((p - lead, q - lead) for p, q in cut(x + lead, y + lead, bar, unit, chord is None))]
        for k, (x, y, tup) in enumerate(parts):
            kind, dots = (TUPLET if tup else SIMPLE)[y - x]
            out.append({"a": x, "b": y, "chord": chord, "tuplet": tup, "type": kind, "dots": dots,
                        "first": k == 0, "last": k == len(parts) - 1, "beams": []})
    for t in tuplets:
        inside = [p for p in out if p["tuplet"] and p["a"] // unit == t]
        if inside:
            six = any((p["a"] % 8) or (p["b"] % 8) for p in inside)
            for p in inside:
                p["ratio"] = (6, 4) if six else (3, 2)
            inside[0]["tuplet_start"] = inside[-1]["tuplet_stop"] = True
    return out


def _beam(pieces: list[dict], length: int, bar: int, unit: int, lead: int) -> None:
    def plain(a: int, b: int) -> bool:
        inside = [p for p in pieces if p["b"] > a and p["a"] < b]
        return bool(inside) and all(p["chord"] and p["type"] == "eighth" and not p["dots"] and not p["tuplet"]
                                    and p["a"] >= a and p["b"] <= b for p in inside)

    wide = 2 * unit if bar == 4 * unit else 3 * unit if bar == 3 * unit else 0
    groups = defaultdict(list)
    for k, p in enumerate(pieces):
        at = p["a"] + lead
        spot = ("beat", at // unit)
        if unit == 24 and wide and plain(at // wide * wide - lead, at // wide * wide + wide - lead):
            spot = ("wide", at // wide)
        groups[spot].append(k)
    for members in groups.values():
        run: list[int] = []
        for k in members + [None]:
            p = pieces[k] if k is not None else None
            if p and p["chord"] and p["type"] in FLAGS:
                run.append(k)
                continue
            if len(run) > 1:
                depth = [FLAGS[pieces[i]["type"]] for i in run]
                for j, i in enumerate(run):
                    for level in range(1, depth[j] + 1):
                        before = j > 0 and depth[j - 1] >= level
                        after = j + 1 < len(run) and depth[j + 1] >= level
                        pieces[i]["beams"].append(
                            "continue" if before and after else "end" if before else "begin" if after
                            else "backward hook" if j else "forward hook")
            run = []


def write(score: dict, title: str, credit: str = "") -> tuple[str, list[dict]]:
    """Returns (MusicXML, notes for playback). Each playback note knows the ids of its noteheads."""
    bar, unit, bars, fifths = score["bar"], score["unit"], score["bars"], score["fifths"]
    ends = bars[1:] + [score["end"]]
    in_key = {s: 0 for s in "ABCDEFG"}
    for k in range(abs(fifths)):
        in_key["FCGDAEB"[k] if fifths > 0 else "BEADGCF"[k]] = 1 if fifths > 0 else -1

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" '
           '"http://www.musicxml.org/dtds/partwise.dtd">',
           '<score-partwise version="4.0">',
           f"<work><work-title>{escape(title)}</work-title></work>",
           "<identification>"
           + (f'<creator type="composer">{escape(credit)}</creator>' if credit else "")
           + "<encoding><software>piano-sheet</software></encoding></identification>",
           '<part-list><score-part id="P1"><part-name print-object="no">Piano</part-name>'
           '<score-instrument id="P1-I1"><instrument-name>Piano</instrument-name></score-instrument>'
           '<midi-instrument id="P1-I1"><midi-channel>1</midi-channel><midi-program>1</midi-program></midi-instrument>'
           "</score-part></part-list>", '<part id="P1">']
    sound: dict[int, dict] = {}
    order: list[dict] = []
    count = 0
    clef_now = {RIGHT: None, LEFT: None}

    for m, (a, b) in enumerate(zip(bars, ends)):
        pickup = m == 0 and score["pickup"]
        lead = bar - (b - a) if pickup else 0
        number = m if score["pickup"] else m + 1
        out.append(f'<measure number="{number}"' + (' implicit="yes"' if pickup else "") + ">")

        head = ""
        if m == 0:
            beats, kind = score["meter"].split("/")
            head += (f"<divisions>24</divisions><key><fifths>{fifths}</fifths>"
                     f"<mode>{'minor' if score['key']['minor'] else 'major'}</mode></key>"
                     f"<time><beats>{beats}</beats><beat-type>{kind}</beat-type></time><staves>2</staves>")
        for hand in (RIGHT, LEFT):
            clef = score["clefs"][hand][m]
            if clef != clef_now[hand]:
                clef_now[hand] = clef
                head += (f'<clef number="{hand + 1}"><sign>{clef}</sign>'
                         f'<line>{2 if clef == "G" else 4}</line></clef>')
        if head:
            out.append(f"<attributes>{head}</attributes>")
        if m == 0:
            dotted = unit == 36
            shown = round(score["bpm"] / 1.5) if dotted else score["bpm"]
            out.append('<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit>'
                       + ("<beat-unit-dot/>" if dotted else "")
                       + f"<per-minute>{shown}</per-minute></metronome></direction-type><staff>1</staff>"
                       f'<sound tempo="{score["bpm"]}"/></direction>')

        for c in score["chords"]:
            if a <= c["at"] < b:
                root, alter, _ = spell(60 + c["root"], fifths)
                kind = CHORDS[c["kind"]][1]
                bass = ""
                if c["bass"] is not None:
                    bs, ba, _ = spell(60 + c["bass"], fifths)
                    bass = f"<bass><bass-step>{bs}</bass-step>" + (f"<bass-alter>{ba}</bass-alter>" if ba else "") + "</bass>"
                out.append(f"<harmony><root><root-step>{root}</root-step>"
                           + (f"<root-alter>{alter}</root-alter>" if alter else "")
                           + f'</root><kind text="{c["kind"]}">{kind}</kind>{bass}'
                           + (f"<offset>{c['at'] - a}</offset>" if c["at"] > a else "") + "<staff>1</staff></harmony>")

        started = False
        for hand in (RIGHT, LEFT):
            lines = {}
            for voice in (1, 2):
                events, at = [], a
                for c in score["staves"][hand]:
                    if c["voice"] != voice or c["on"] >= b or c["on"] + c["len"] <= a:
                        continue
                    x, y = max(c["on"], a), min(c["on"] + c["len"], b)
                    if x > at:
                        events.append((at - a, x - a, None))
                    events.append((x - a, y - a, c))
                    at = y
                if voice == 2 and not events:
                    continue
                if at < b:
                    events.append((at - a, b - a, None))
                pieces = _pieces(events, b - a, bar, unit, lead)
                _beam(pieces, b - a, bar, unit, lead)
                lines[voice] = pieces

            # Accidentals have to be worked out in order of time, across both voices.
            shown_now: dict[tuple, int] = {}
            marks: dict[tuple, str] = {}
            for p, voice in sorted(((p, v) for v, ps in lines.items() for p in ps), key=lambda pv: (pv[0]["a"], pv[1])):
                c = p["chord"]
                if not c:
                    continue
                tied_in = not p["first"] or c["on"] < a
                names = [(it["pitch"], False) for it in c["notes"]]
                if not tied_in:
                    names = [(g, True) for g in c["graces"]] + names
                for pitch, grace in names:
                    step, alter, octave = spell(pitch, fifths)
                    if tied_in:
                        continue
                    if shown_now.get((step, octave), in_key[step]) != alter:
                        marks[(id(p), pitch, grace)] = ACCIDENTAL[alter]
                    shown_now[(step, octave)] = alter

            for voice, pieces in lines.items():
                if started:
                    out.append(f"<backup><duration>{b - a}</duration></backup>")
                started = True
                label = voice + (4 if hand == LEFT else 0)
                tail = f"<voice>{label}</voice>"
                stem = "" if len(lines) == 1 else f"<stem>{'up' if voice == 1 else 'down'}</stem>"
                for p in pieces:
                    c, size = p["chord"], p["b"] - p["a"]
                    look = f"<type>{p['type']}</type>" + "<dot/>" * p["dots"]
                    ratio = ""
                    if p["tuplet"]:
                        n, d = p["ratio"]
                        ratio = (f"<time-modification><actual-notes>{n}</actual-notes>"
                                 f"<normal-notes>{d}</normal-notes></time-modification>")
                    bracket = ('<tuplet type="start" bracket="yes"/>' if p.get("tuplet_start") else "") + \
                              ('<tuplet type="stop"/>' if p.get("tuplet_stop") else "")
                    if c is None:
                        if voice == 2 and not p["tuplet"]:
                            out.append(f"<forward><duration>{size}</duration>{tail}<staff>{hand + 1}</staff></forward>")
                            continue
                        whole = voice == 1 and len(pieces) == 1
                        out.append(f"<note><rest{' measure=' + chr(34) + 'yes' + chr(34) if whole else ''}/>"
                                   f"<duration>{size}</duration>{tail}" + ("" if whole else look) + ratio
                                   + f"<staff>{hand + 1}</staff>"
                                   + (f"<notations>{bracket}</notations>" if bracket else "") + "</note>")
                        continue
                    tied_in = not p["first"] or c["on"] < a
                    tied_out = not p["last"] or c["on"] + c["len"] > b
                    if not tied_in:
                        for g in c["graces"]:
                            step, alter, octave = spell(g, fifths)
                            mark = marks.get((id(p), g, True))
                            out.append('<note><grace slash="yes"/><pitch>' + f"<step>{step}</step>"
                                       + (f"<alter>{alter}</alter>" if alter else "")
                                       + f"<octave>{octave}</octave></pitch>{tail}<type>eighth</type>"
                                       + (f"<accidental>{mark}</accidental>" if mark else "")
                                       + f"<staff>{hand + 1}</staff></note>")
                    for k, it in enumerate(sorted(c["notes"], key=lambda it: it["pitch"])):
                        count += 1
                        name = f"n{count}"
                        if id(it) not in sound:
                            sound[id(it)] = {"on": c["on"], "len": c["len"], "pitch": it["pitch"],
                                             "velocity": it["velocity"], "hand": hand, "ids": []}
                            order.append(sound[id(it)])
                        sound[id(it)]["ids"].append(name)
                        step, alter, octave = spell(it["pitch"], fifths)
                        mark = marks.get((id(p), it["pitch"], False))
                        notations = ('<tied type="stop"/>' if tied_in else "") + ('<tied type="start"/>' if tied_out else "")
                        if k == 0:
                            notations += bracket
                        if c["roll"] and not tied_in:
                            notations += "<arpeggiate/>"
                        out.append(f'<note id="{name}">' + ("<chord/>" if k else "")
                                   + f"<pitch><step>{step}</step>" + (f"<alter>{alter}</alter>" if alter else "")
                                   + f"<octave>{octave}</octave></pitch><duration>{size}</duration>"
                                   + ('<tie type="stop"/>' if tied_in else "") + ('<tie type="start"/>' if tied_out else "")
                                   + tail + look + (f"<accidental>{mark}</accidental>" if mark else "") + ratio + stem
                                   + f"<staff>{hand + 1}</staff>"
                                   + ("".join(f'<beam number="{i + 1}">{v}</beam>' for i, v in enumerate(p["beams"])) if k == 0 else "")
                                   + (f"<notations>{notations}</notations>" if notations else "") + "</note>")
        if m == len(bars) - 1:
            out.append('<barline location="right"><bar-style>light-heavy</bar-style></barline>')
        out.append("</measure>")
    out.append("</part></score-partwise>")
    order.sort(key=lambda n: (n["on"], n["pitch"]))
    return "\n".join(out), order


def midi(score: dict, notes: list[dict], title: str) -> bytes:
    import mido

    song = mido.MidiFile(ticks_per_beat=480)
    scale = 480 // 24
    head = mido.MidiTrack()
    beats, kind = map(int, score["meter"].split("/"))
    head.append(mido.MetaMessage("track_name", name=title.encode("latin-1", "replace").decode("latin-1")))
    head.append(mido.MetaMessage("time_signature", numerator=beats, denominator=kind))
    # Pickup bar: move the whole piece so that the barlines in the MIDI file fall in the right place.
    lead = score["bar"] - score["bars"][1] if score["pickup"] and len(score["bars"]) > 1 else 0
    # The player's tempo beat by beat, so that the MIDI file breathes like the original.
    now = 0
    for (tick, second), (after, later) in zip(score["clock"], score["clock"][1:]):
        at = (tick + lead) * scale if tick > 0 else 0
        head.append(mido.MetaMessage("set_tempo", time=at - now,
                                     tempo=min(max(round((later - second) * 1e6 * 24 / (after - tick)), 60000), 6000000)))
        now = at
    song.tracks.append(head)
    for hand, name in ((RIGHT, "Right hand"), (LEFT, "Left hand")):
        track = mido.MidiTrack()
        track.append(mido.MetaMessage("track_name", name=name))
        track.append(mido.Message("program_change", program=0, channel=hand))
        events = []
        for n in notes:
            if n["hand"] == hand:
                events.append(((n["on"] + lead) * scale, 1, n["pitch"], n["velocity"]))
                events.append(((n["on"] + lead + n["len"]) * scale - 10, 0, n["pitch"], 0))
        now = 0
        for at, press, pitch, velocity in sorted(events):
            track.append(mido.Message("note_on" if press else "note_off", note=pitch, velocity=velocity,
                                      time=at - now, channel=hand))
            now = at
        song.tracks.append(track)
    data = io.BytesIO()
    song.save(file=data)
    return data.getvalue()
