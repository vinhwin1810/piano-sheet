"""Listens to the audio: Transkun gives notes and pedal, Beat This! gives beats and bar starts.

Runs on the CPU, because on an M1 Pro 60 seconds of music take 19 seconds there and 58 on the GPU (mps).
"""
import threading
from pathlib import Path

import numpy as np

_lock = threading.Lock()
_models: dict = {}


def _transkun(device: str):
    if "transkun" not in _models:
        import moduleconf
        import torch
        import transkun
        base = Path(transkun.__file__).parent / "pretrained"
        conf = moduleconf.parseFromFile(str(base / "2.0.conf"))["Model"]
        model = conf.module.TransKun(conf=conf.config)
        state = torch.load(base / "2.0.pt", map_location="cpu")
        model.load_state_dict(state.get("best_state_dict") or state["state_dict"], strict=False)
        _models["transkun"] = model.to(device).eval()
    return _models["transkun"]


def _beats():
    if "beats" not in _models:
        from beat_this.inference import Audio2Frames
        _models["beats"] = Audio2Frames(checkpoint_path="final0", device="cpu")
    return _models["beats"]


def hear_notes(wav: Path, device: str = "cpu") -> tuple[list[dict], list[list[float]]]:
    import soundfile
    import soxr
    import torch

    audio, rate = soundfile.read(wav, dtype="float32", always_2d=True)
    with _lock, torch.no_grad():
        model = _transkun(device)
        if rate != model.fs:
            audio = soxr.resample(audio, rate, model.fs)
        events = model.transcribe(torch.from_numpy(np.ascontiguousarray(audio)).to(device),
                                  discardSecondHalf=False)
    notes, pedal = [], []
    for e in events:
        if e.pitch > 0:
            notes.append({"start": round(float(e.start), 4), "end": round(float(e.end), 4),
                          "pitch": int(e.pitch), "velocity": int(e.velocity)})
        elif e.pitch == -64:
            pedal.append([round(float(e.start), 4), round(float(e.end), 4)])
    notes.sort(key=lambda n: (n["start"], n["pitch"]))
    return notes, sorted(pedal)


def hear_beats(wav: Path) -> dict:
    """How sure (0 to 1) it is that each frame is a beat, or the start of a bar. 50 frames per second."""
    import soundfile
    import torch
    audio, rate = soundfile.read(wav, dtype="float32", always_2d=True)
    with _lock, torch.no_grad():
        beat, down = _beats()(audio.mean(axis=1), rate)
    return {"rate": 50,
            "beat": [round(float(x), 3) for x in torch.sigmoid(beat)],
            "down": [round(float(x), 3) for x in torch.sigmoid(down)]}
