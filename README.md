# Piano sheet

Paste a YouTube link, or pick a video from your phone, and get the sheet music of what was played. It is made for solo piano and for
sheets that are easy to read, and it works best on a phone.

![A sheet on a computer and on a phone, with the keyboard below it playing along](docs/sheet.webp)

- **Two staves, two hands.** Key, time signature, tempo and chord names are worked out from the recording.
- **Listen and follow.** Play the sheet on the app's own piano or play the original recording. The notes light up and the keys go down.
- **Change it.** Another key, another tempo, a different time signature, barlines moved by a beat. The sheet is drawn again right away.
- **Take it with you.** PDF, MusicXML and MIDI, or one press to get the PDF in your own Telegram.
- English and Vietnamese, light and dark.

![The front page: notes fall onto a 3D piano that plays Satie](docs/home.webp)

## How it is built

```mermaid
flowchart TB
  you["Phone or laptop"] <-->|"songs, sheets, PDF"| web["Website<br>FastAPI on Vercel"]
  you -->|"sound of a video"| db[("Supabase<br>songs, recordings, queue")]
  you -.->|"Google sign-in"| clerk["Clerk"]
  web <--> db
  web -->|"PDF"| telegram["Telegram"]
  db <-->|"next song, notes heard"| worker["Worker on a Mac<br>Transkun, Beat This!, PM2S"]
```

Listening to a song needs more memory and time than a free web server gives, and YouTube turns cloud servers away. So the website only
puts new songs in a queue. A computer at home takes them out one by one, writes down every note it hears, and sends that back.
Everything after that, such as sheets, playback, new keys and PDFs, is the website's work and goes on while the computer is off.

When you pick a video, the browser takes the sound out of it and sends only that, so a clip of 126 MB becomes 0.6 MB. (Files under 3 MB,
and the rare kind that the browser cannot open, are sent whole.)

### From a recording to a sheet

| Step | Where |
|---|---|
| Get the sound from YouTube or from a file | [`app/audio.py`](app/audio.py) |
| Hear notes, pedal and beats with two neural networks | [`app/transcribe.py`](app/transcribe.py) |
| Decide which hand plays each note: a third network, and rules about what a hand can reach | [`app/handnet.py`](app/handnet.py), [`app/hands.py`](app/hands.py) |
| Find the beat grid and the barlines, and round every note to a rhythm that a person can read | [`app/rhythm.py`](app/rhythm.py) |
| Work out the key, the names of the notes and the chords | [`app/harmony.py`](app/harmony.py) |
| Divide each hand into voices, set lengths, write MusicXML and MIDI | [`app/score.py`](app/score.py), [`app/musicxml.py`](app/musicxml.py) |
| Draw it for the screen (Verovio) and for paper (Typst) | [`app/engrave.py`](app/engrave.py) |

Around that: [`app/server.py`](app/server.py) is the website, [`app/worker.py`](app/worker.py) the queue, [`app/store.py`](app/store.py)
the database or plain files, [`app/door.py`](app/door.py) the sign-in, [`app/telegram.py`](app/telegram.py) the bot. The pages in
[`public/`](public) are plain HTML, CSS and JavaScript without a build step.

### Who gets in

Everybody sees the front page. Songs are only for the Google accounts on a list. Nobody signs in to the database: it answers only to
requests that carry a long random key, and all it knows of that key is its SHA-256. Emails and the bot code are encrypted with the same key
before they are stored, and recordings lie in a private bucket behind links that expire.

## How good is it

I took the sheets of eight old pieces (Mozart, Chopin, Clara Schumann, Joplin, C. P. E. Bach), let the computer play up to a minute of each
with a tempo that moves like a person's, six of them a second time very freely, and compared what the app wrote with the real sheet.

| | All 14 recordings | The 5 that were never used while building |
|---|---:|---:|
| Notes heard | 99.9% | 99.8% |
| Right hand or left | 95.3% | 96.4% |
| Note names (F♯ or G♭) | 91.8% | 97.8% |
| Rhythm from each note to the next | 95.2% | 89.7% |
| Exact place in the piece | 87.1% | 83.3% |
| Note lengths | 85.3% | 80.9% |
| Barlines | 89.2% | 69.8% |

Those are clean recordings of a sampled piano, so expect less from a noisy video. What goes wrong most is 4/4 written as 2/4, which is
what pulls the barlines down, and very free playing. The time signature and tempo buttons are there for that.

## Run it on your own computer

You need Python 3.11, [ffmpeg](https://ffmpeg.org), [Node.js](https://nodejs.org) (yt-dlp reads YouTube with it) and a free
[Clerk](https://clerk.com) application with Google as the only way to sign in.

```bash
cp .env.example .env    # then fill in the two Clerk keys and ALLOWED_ACCOUNTS
./run.sh                # http://localhost:5198
```

The first start installs the libraries, and the first song downloads the models. Without Supabase, songs are kept as plain files in `data/`.

## Put it online

Everything fits in the free plans of Vercel, Supabase and Clerk.

1. **Supabase.** Create a project and run the file in [`supabase/migrations`](supabase/migrations) in its SQL editor.
2. **The key.** Make one with `openssl rand -base64 32` and keep it as `APP_KEY`. Tell the database its SHA-256:

   ```bash
   printf %s "$APP_KEY" | shasum -a 256
   ```

   ```sql
   insert into private.app_keys (mark) values ('<what the line above printed>');
   ```

3. **Vercel.** Import this repository and set the variables of [`.env.example`](.env.example), all but `APP_URL`, which Vercel fills in by
   itself. `ALLOWED_ACCOUNTS` also takes the SHA-256 of an email. A `vercel.app` address works with a development instance of Clerk, a
   production instance needs a domain of your own.
4. **The worker.** On the computer that listens, put the same `SUPABASE_URL`, `SUPABASE_KEY` and `APP_KEY` in `.env`, then:

   ```bash
   ./run.sh worker
   ```

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/python tests/bench_pieces.py && .venv/bin/python tests/bench.py    # the table above
```

## Good to know

- Only transcribe recordings that you are allowed to use.
- A link stops working now and then because YouTube has changed something: `.venv/bin/pip install -U "yt-dlp[default]"`.
- Google does not let anybody sign in inside the browsers of Telegram, Zalo or Messenger. Open the page in Safari or Chrome.

What this is built on, with its licences, is listed in [THIRD-PARTY.md](THIRD-PARTY.md).
