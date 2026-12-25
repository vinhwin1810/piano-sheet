"""Compares the sheets that the app writes with the real ones.

Make the recordings:   .venv/bin/python tests/bench_pieces.py
Measure:               .venv/bin/python tests/bench.py [names]     (listening the first time takes about 25 seconds a piece)
"""
import json
import sys
from collections import Counter
from pathlib import Path

import mir_eval
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import musicxml, score as scoring  # noqa: E402
from app.harmony import spell  # noqa: E402


def f1(hit, got, want):
    return 2 * hit / max(got + want, 1)


def check(folder: Path, settings=None) -> dict:
    truth = json.loads((folder / "truth.json").read_text())
    heard = json.loads((folder / "heard.json").read_text())
    ref, est = truth["notes"], heard["notes"]
    hz = mir_eval.util.midi_to_hz
    pairs = mir_eval.transcription.match_notes(
        np.array([[n["start"], n["end"]] for n in ref]), hz(np.array([n["pitch"] for n in ref])),
        np.array([[n["start"], n["end"]] for n in est]), hz(np.array([n["pitch"] for n in est])),
        offset_ratio=None)
    s = scoring.build(heard, settings)
    xml, notes = musicxml.write(s, folder.name)
    (folder / "sheet.musicxml").write_text(xml)
    # Find each note of the sheet in the real one: from ticks back to seconds, then the nearest note of the same pitch.
    ticks, secs = zip(*s["clock"])
    used, hands, spelled, on_sheet, spots = set(), 0, 0, 0, []
    for n in notes:
        t = np.interp(n["on"], ticks, secs)
        near = [(abs(r["start"] - t), k) for k, r in enumerate(ref)
                if r["pitch"] == n["pitch"] and k not in used and abs(r["start"] - t) < 0.2]
        if not near:
            continue
        k = min(near)[1]
        used.add(k)
        r = ref[k]
        on_sheet += 1
        hands += r["hand"] == n["hand"]
        step, alter, _ = spell(n["pitch"], s["fifths"])
        spelled += r["step"] == step + {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}[alter]
        spots.append((n["on"] / 24, r["on"], n["len"] / 24, r["dur"]))
    shift = Counter(round(a - b, 3) for a, b, *_ in spots).most_common(1)[0]
    # The rhythm is right when the distance to the note before is right.
    order = sorted(spots, key=lambda x: x[1])
    steps = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(order, order[1:]) if b[1] > a[1]]
    # The barlines are lined up by what the whole piece is shifted by, because the first note may belong to a pickup.
    bars_ref = {round(b + shift[0], 2) for b in truth["bars"]}
    span = max(x[0] for x in spots)
    inside = [b / 24 for b in s["bars"] if 0 < b / 24 <= span]
    return {
        "notes heard": f1(len(pairs), len(est), len(ref)), "notes on the sheet": f1(on_sheet, len(notes), len(ref)),
        "right hand or left": hands / on_sheet, "note names": spelled / on_sheet,
        "rhythm between notes": np.mean([abs(a - b) < 0.02 for a, b in steps]),
        "right place on the sheet": shift[1] / len(spots),
        "lengths": np.mean([abs(l - d) < 0.02 for _, _, l, d in spots]),
        "barlines": np.mean([round(b, 2) in bars_ref for b in inside]),
        "time": f"{s['meter']} (really {truth['time']})", "sharps": f"{s['fifths']} (really {truth['fifths']})",
        "bpm": s["bpm"], "key": s["key_name"],
    }


def listen(folder: Path) -> None:
    from app import handnet, transcribe
    notes, pedal = transcribe.hear_notes(folder / "audio.wav")
    for note, chance in zip(notes, handnet.left_chance(notes)):
        note["left"] = chance
    heard = {"notes": notes, "pedal": pedal, "pulse": transcribe.hear_beats(folder / "audio.wav")}
    (folder / "heard.json").write_text(json.dumps(heard))


if __name__ == "__main__":
    names = sys.argv[1:] or sorted(p.name for p in (ROOT / "data/bench").iterdir() if p.is_dir())
    results = {}
    for name in names:
        if not (ROOT / "data/bench" / name / "heard.json").exists():
            listen(ROOT / "data/bench" / name)
        results[name] = r = check(ROOT / "data/bench" / name)
        print(f"{name:13}", " | ".join(f"{k} {v:.1%}" if isinstance(v, float) else f"{k} {v}" for k, v in r.items()))
    print(f"\nAverage of {len(results)}:")
    for k in [k for k, v in r.items() if isinstance(v, float) and k != "bpm"]:
        print(f"  {k:26} {np.mean([v[k] for v in results.values()]):6.1%}")
