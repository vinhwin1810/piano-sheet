"""From heard notes to a sheet."""
import io
import xml.etree.ElementTree as ET

import mido
import numpy as np
import pytest
from helpers import fake, free_playing

from app import engrave, harmony, musicxml, score

CASES = [(seed, {}) for seed in range(12)] + [
    (3, {"time": t, "bar_shift": k}) for k, t in enumerate(["2/4", "3/4", "4/4", "6/8", "9/8", "12/8"])] + [
    (5, {"bpm": 50}), (5, {"bpm": 200}), (5, {"bpm": 137}), (6, {"split": 60}), (7, {"transpose": 6}), (7, {"transpose": -6})]


@pytest.mark.parametrize("seed,settings", CASES)
def test_every_bar_is_full(seed, settings):
    built = score.build(fake(seed), settings)
    xml, notes = musicxml.write(built, "A <&> \"title\"")
    root = ET.fromstring(xml.split("\n", 2)[2])
    bars = root.findall(".//measure")
    assert len(bars) == len(built["bars"])
    for m, bar in enumerate(bars):
        full = (built["bars"] + [built["end"]])[m + 1] - built["bars"][m]
        totals, beams = {}, {}
        for el in bar:
            if el.tag not in ("note", "forward") or el.find("grace") is not None or el.find("chord") is not None:
                continue
            voice = el.findtext("voice")
            totals[voice] = totals.get(voice, 0) + int(el.findtext("duration"))
            for beam in el.findall("beam"):
                step = {"begin": 1, "end": -1}.get(beam.text, 0)
                beams[voice, beam.get("number")] = beams.get((voice, beam.get("number")), 0) + step
        assert set(totals.values()) == {full}, f"bar {m + 1}: {totals}"
        assert not any(beams.values())
    ids = [n.get("id") for n in root.iter("note") if n.get("id")]
    assert sorted(ids) == sorted(i for n in notes for i in n["ids"])
    ties = [t.get("type") for t in root.iter("tie")]
    assert ties.count("start") == ties.count("stop")


@pytest.mark.parametrize("seed,settings", CASES)
def test_work_done_ahead_changes_nothing(seed, settings):
    heard = fake(seed)
    assert musicxml.write(score.build(score.prepare(heard), settings), "x") == musicxml.write(score.build(heard, settings), "x")


def test_transpose_moves_every_note():
    a = musicxml.write(score.build(fake(1)), "a")[1]
    b = musicxml.write(score.build(fake(1), {"transpose": 3}), "b")[1]
    assert sorted((n["on"], n["pitch"] + 3) for n in a) == sorted((n["on"], n["pitch"]) for n in b)


def test_triplets_become_compound_meter():
    assert score.build(fake(2, three=True))["meter"] == "12/8"


def test_midi_has_every_note():
    built = score.build(fake(4))
    _, notes = musicxml.write(built, "x")
    song = mido.MidiFile(file=io.BytesIO(musicxml.midi(built, notes, "Tên có dấu")))
    assert sum(m.type == "note_on" for t in song.tracks for m in t) == len(notes)


def test_free_tempo_keeps_the_barlines():
    heard, downs = free_playing()
    built = score.build(heard)
    ticks, seconds = zip(*built["clock"])
    bars = np.interp(built["bars"], ticks, seconds)
    assert built["meter"] == "4/4"
    assert all(min(abs(bars - d)) < 0.09 for d in downs)


def test_midi_follows_the_player():
    heard, _ = free_playing()
    built = score.build(heard)
    _, notes = musicxml.write(built, "x")
    pressed, now = [], 0
    for message in mido.MidiFile(file=io.BytesIO(musicxml.midi(built, notes, "x"))):
        now += message.time
        if message.type == "note_on":
            pressed.append(now)
    real = sorted(n["start"] for n in heard["notes"])
    assert len(pressed) == len(real)
    assert np.abs((np.array(pressed) - pressed[0]) - (np.array(real) - real[0])).max() < 0.12


@pytest.mark.parametrize("pitch", range(21, 109))
@pytest.mark.parametrize("fifths", range(-6, 7))
def test_spelling_keeps_pitch(pitch, fifths):
    step, alter, octave = harmony.spell(pitch, fifths)
    assert (octave + 1) * 12 + {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[step] + alter == pitch


def test_too_few_notes():
    for work in (score.build, score.prepare):
        with pytest.raises(score.ScoreError, match="No piano"):
            work({"notes": [], "pedal": [], "pulse": {"rate": 50, "beat": [0], "down": [0]}})


def test_the_screen_can_find_every_note():
    xml, notes = musicxml.write(score.build(fake(2)), "x")
    svg = "".join(engrave.screen(xml, 390))
    assert all(f'id="{i}"' in svg for n in notes for i in n["ids"])


def test_paper():
    xml, _ = musicxml.write(score.build(fake(2, beats=200)), "x")
    pdf = engrave.paper(xml, "Em Ơi Hà Nội Phố ✨", "As played by nobody")
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page\n") + pdf.count(b"/Type/Page/") >= 2
    assert engrave.paper(xml, "千本桜", "").startswith(b"%PDF")


@pytest.mark.parametrize("title,printed", {
    "🎹 Merry-Go-Round of Life ハウルの動く城 【Piano】": "Merry-Go-Round of Life Piano", "Bến Thượng Hải – Đêm ✨": "Bến Thượng Hải – Đêm",
    "(PIANO) #1": "(PIANO) #1", "Für Elise — L. v. Beethoven": "Für Elise — L. v. Beethoven", "千本桜": ""}.items())
def test_titles_keep_what_the_font_has(title, printed):
    assert engrave.printable(title) == printed
