# What this is built on

## In this repository

| Part | Where | Licence |
|---|---|---|
| [three.js](https://threejs.org) | `public/vendor/three` | MIT |
| [Mediabunny](https://mediabunny.dev) 1.66.8, unchanged, [source](https://github.com/Vanilagy/mediabunny/tree/v1.66.8) | `public/vendor/mediabunny` | MPL-2.0 |
| Piano sound: 30 notes rendered from MS Basic, the soundfont of MuseScore 4, by Frank Wen, Michael Cowgill and S. Christian Collins | `public/samples` | MIT, full notices in `public/samples/LICENSE.md` |
| Network code of the hand model from [PM2S](https://github.com/cheriell/PM2S), shortened | `app/handnet.py` | MIT, below |
| Erik Satie, Gymnopédie No. 1 (1888), typed in by hand | `public/tune.js` | public domain |

## Downloaded when it is first needed

| Part | Licence |
|---|---|
| [Transkun](https://github.com/Yujia-Yan/Transkun), which hears the notes and the pedal | MIT |
| [Beat This!](https://github.com/CPJKU/beat_this), which hears the beat | MIT |
| [Weights of the PM2S hand model](https://zenodo.org/records/10520196), Lele Liu and colleagues, *Performance MIDI-to-Score Conversion by Neural Beat Tracking*, ISMIR 2022 | CC BY 4.0 |
| Clerk's browser library, loaded from Clerk when somebody signs in | MIT |
| The typefaces Archivo and Be Vietnam Pro, from Google Fonts | OFL-1.1 |

## Python libraries

Verovio (LGPL-3.0) with its Leipzig music font (OFL-1.1), Typst (Apache-2.0) with the typeface Libertinus Serif (OFL-1.1), FastAPI,
PyJWT, urllib3, mido (MIT), Starlette, Uvicorn, Segno, NumPy, PyTorch, python-dotenv, SoundFile (BSD), cryptography (Apache-2.0 or BSD),
certifi (MPL-2.0), python-soxr (LGPL-2.1), yt-dlp (Unlicense).

## MIT License of PM2S

Copyright (c) 2022 Lele Liu

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
