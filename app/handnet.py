"""The network of PM2S that guesses left or right hand (Lele Liu and colleagues, ISMIR 2022).

Network code shortened from https://github.com/cheriell/PM2S, MIT License, Copyright (c) 2022 Lele Liu.
Weights: https://zenodo.org/records/10520196, CC BY 4.0.
"""
import hashlib
import urllib.request
from pathlib import Path

import torch
import torch.nn.functional as F
from torch import nn

WEIGHTS = Path(__file__).resolve().parent.parent / "models" / "pm2s_hand.pth"
URL = "https://zenodo.org/records/10520196/files/RNNHandPartModel.pth?download=1"
SHA256 = "35d0b768fc68f9ec23f77b512ce3cada9b4e9dd816e3ab1c2a1714fa05bc5805"
_net = None


class _Convs(nn.Module):
    def __init__(self, features: int, size: int):
        super().__init__()
        layers, before = [], 1
        for k, after in enumerate((size // 4, size // 2, size)):
            layers += [nn.Conv2d(before, after, (9, features if k == 0 else 1), padding=(4, 0)),
                       nn.BatchNorm2d(after), nn.ELU(), nn.Dropout(0.15)]
            before = after
        self.conv = nn.Sequential(*layers)

    def forward(self, x):
        return self.conv(x.unsqueeze(1)).squeeze(3).transpose(1, 2)


class _Gru(nn.Module):
    def __init__(self, size: int):
        super().__init__()
        self.grus_beat = nn.GRU(size, size, 2, batch_first=True, dropout=0.15, bidirectional=True)
        self.linear = nn.Linear(size * 2, size)

    def forward(self, x):
        return self.linear(self.grus_beat(x)[0])


class _Out(nn.Module):
    def __init__(self, size: int):
        super().__init__()
        self.linear = nn.Linear(size, 1)

    def forward(self, x):
        return torch.sigmoid(self.linear(x))


class HandNet(nn.Module):
    def __init__(self, size: int = 512):
        super().__init__()
        self.convs, self.gru, self.out = _Convs(128 + 401 + 2, size), _Gru(size), _Out(size)

    def forward(self, notes):
        pitch, start, length, velocity = notes.unbind(-1)
        gap = torch.cat([torch.zeros_like(start[:, :1]), start.diff(dim=1)], 1).clamp(0, 4)
        x = torch.cat([F.one_hot(pitch.long(), 128).float(),
                       F.one_hot(torch.round(gap / 0.01).long(), 401).float(),
                       length.unsqueeze(2), velocity.unsqueeze(2) / 127], 2)
        return self.out(self.gru(self.convs(x))).squeeze(-1)


def _load() -> HandNet:
    global _net
    if _net is None:
        if not WEIGHTS.exists():
            WEIGHTS.parent.mkdir(exist_ok=True)
            data = urllib.request.urlopen(URL, timeout=60).read()
            if hashlib.sha256(data).hexdigest() != SHA256:
                raise RuntimeError("The hand model did not download correctly, try again.")
            WEIGHTS.write_bytes(data)
        net = HandNet()
        net.load_state_dict(torch.load(WEIGHTS, map_location="cpu", weights_only=True))
        _net = net.eval()
    return _net


def left_chance(notes: list[dict]) -> list[float]:
    """Chance that each note belongs to the left hand. notes must be in order of time, then pitch."""
    if not notes:
        return []
    x = torch.tensor([[n["pitch"], n["start"], n["end"] - n["start"], n["velocity"]] for n in notes],
                     dtype=torch.float32)
    with torch.no_grad():
        return [round(float(p), 4) for p in _load()(x[None])[0]]
