// The music of the front page: Erik Satie, Gymnopédie No. 1 (1888, public domain), up to the rest in bar 39, then again.
// Each line is a bar of three beats. On the left the accompaniment, beats divided by "/". On the right the melody:
// "." is a rest, "_" holds the note before.
const BARS = `
G2 / B3 D4 F#4 /        | . . .
D2 / A3 C#4 F#4 /       | . . .
G2 / B3 D4 F#4 /        | . . .
D2 / A3 C#4 F#4 /       | . . .
G2 / B3 D4 F#4 /        | . F#5 A5
D2 / A3 C#4 F#4 /       | G5 F#5 C#5
G2 / B3 D4 F#4 /        | B4 C#5 D5
D2 / A3 C#4 F#4 /       | A4 _ _
G2 / B3 D4 /            | F#4 _ _
D2 / A3 C#4 F#4 /       | . . .
G2 / B3 D4 F#4 /        | . . .
D2 / A3 C#4 F#4 /       | . . .
G2 / B3 D4 F#4 /        | . F#5 A5
D2 / A3 C#4 F#4 /       | G5 F#5 C#5
G2 / B3 D4 F#4 /        | B4 C#5 D5
D2 / A3 C#4 F#4 /       | A4 _ _
F#2 / A3 C#4 F#4 /      | C#5 _ _
B1 / B3 D4 F#4 /        | F#5 _ _
E2 / G3 B3 /            | E4 _ _
E2 / B3 D4 G4 /         | . . .
D2 / F3 A3 D4 /         | . . .
A1 / A3 C4 E4 /         | A4 B4 C5
D2 / G3 B3 E4 /         | E5 D5 B4
D2 / G3 B3 E4 /         | D5 C5 B4
D2 / C3 E3 A3 D4 /      | D5 _ _
D2 / C3 F#3 A3 D4 /     | _ _ D5
D2 / A3 C4 F4 /         | E5 F5 G5
D2 / A3 C4 E4 /         | A5 C5 D5
D2 / G3 B3 E4 /         | E5 D5 B4
D2 / C3 E3 A3 D4 /      | D5 _ _
D2 / C3 F#3 A3 D4 /     | _ _ D5
E2 / B3 E4 G4 /         | G5 _ _
F#2 / A3 C#4 F#4 /      | F#5 _ _
B1 / B3 D4 F#4 /        | B4 A4 B4
E2 / A3 C#4 F#4 /       | C#5 D5 E5
E2 / A3 C#4 F#4 /       | C#5 D5 E5
E2 / B2 A3 D4 / E3 B3 D4 | F#4 _ G4
A2 E3 G3 C4 E4 / /      | A4 _ _
D2 A2 D3 D4 F#4 A4 / /  | D5 _ _`;

const STEP = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const pitch = (name) => STEP[name[0]] + (name[1] === "#" ? 1 : 0) + 12 * (Number(name.at(-1)) + 1);

// Not as even as a machine: phrases slow down at the end, the melody stands out, high phrases grow, chords do not land all at once.
const LATE = { 4: 1.05, 8: 1.05, 12: 1.06, 16: 1.05, 21: 1.09, 26: 1.05, 31: 1.07, 36: 1.06, 37: 1.16, 38: 1.3, 39: 1.5 };
const wobble = (n) => { const x = Math.sin(n * 127.1) * 43758.5453; return x - Math.floor(x) - 0.5; };

export function gymnopedie() { // [second, length, pitch, velocity, left hand?], like the notes of a transcribed piece
  const notes = [], held = [];
  let now = 0.4, count = 0;
  BARS.trim().split("\n").forEach((line, b) => {
    const [under, tune] = line.split("|").map((part) => part.trim());
    const beat = 0.8 * (LATE[b + 1] ?? 1), at = [now, now + beat * 1.03, now + beat * 2.02, now + beat * 3];
    const fuller = b >= 21 && b < 31 ? 5 : b >= 36 ? -6 : 0;
    const add = (name, start, end, force, left) => {
      const note = [start + 0.012 * wobble(++count), 0, pitch(name), Math.round(force + 5 * wobble(count + 0.5)), left];
      note[1] = end - note[0];
      notes.push(note);
      return note;
    };
    under.split("/").forEach((names, k) => names.trim().split(/\s+/).filter(Boolean).forEach((name, n) =>
      add(name, at[k] + n * 0.007, at[3] + 0.12, (k || n ? 37 : 47) + fuller, 1))); // the pedal holds it to the end of the bar
    tune.split(/\s+/).forEach((name, k) => {
      if (name === "." || (name === "_" && !held.length)) held.length = 0;
      else if (name === "_") held[0][1] = at[k + 1] - held[0][0];
      else held[0] = add(name, at[k] - 0.01, at[k + 1] + 0.05, 62 + (pitch(name) - 74) * 0.9 + fuller, 0);
    });
    now = at[3];
  });
  return notes.sort((a, b) => a[0] - b[0]);
}
