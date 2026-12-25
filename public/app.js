import { clerk, fromGoogle, toGoogle } from "./login.js";
import { gymnopedie } from "./tune.js";
import { WORDS } from "./words.js";

const $ = (id) => document.getElementById(id);
const all = (query, from = document) => [...from.querySelectorAll(query)];
const NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
const DEFAULTS = { title: null, time: "auto", bpm: null, bar_shift: 0, split: null, transpose: 0, chords: true };
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const minutes = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

let song = null;      // the piece that is open
let settings = { ...DEFAULTS };
let sheet = null;     // notes, clock and tempo of the sheet on screen
let request = 0;
let drawn = null;     // the latest drawing; the server saves the settings while it draws

const memory = { // a browser may refuse to store anything
  get: (key) => { try { return localStorage[key]; } catch { return undefined; } },
  set: (key, value) => { try { localStorage[key] = value; } catch { /* then it is not remembered */ } },
};

/* ---------- English and Vietnamese ---------- */
let lang = memory.get("lang") === "vi" ? "vi" : "en";
const t = (key, values = {}) => WORDS[lang][key].replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");

function useLang(next) {
  lang = next;
  memory.set("lang", next);
  document.cookie = `lang=${next};path=/;max-age=31536000;samesite=lax`;
  document.documentElement.lang = next;
  for (const e of all("[data-t]")) {
    const text = WORDS[next][e.dataset.t];
    if (text.includes("<")) e.innerHTML = text; else e.textContent = text; // only ever text from words.js
  }
  for (const e of all("[data-t-label]")) { e.setAttribute("aria-label", t(e.dataset.tLabel)); if (e.matches("button")) e.title = t(e.dataset.tLabel); }
  for (const e of all("[data-t-hint]")) e.placeholder = t(e.dataset.tHint);
  for (const e of all("[data-t-title]")) e.title = t(e.dataset.tTitle);
  for (const e of all("[data-act=lang]")) e.textContent = next === "vi" ? "EN" : "VI";
  $("split").innerHTML = `<option value="">${t("splitAuto")}</option>` +
    Array.from({ length: 25 }, (_, k) => 48 + k).map((p) =>
      `<option value="${p}">${t("splitAt", { note: NAMES[p % 12] + (Math.floor(p / 12) - 1) })}</option>`).join("");
  $("time").innerHTML = `<option value="auto">${t("auto")}</option>` +
    ["2/4", "3/4", "4/4", "6/8", "9/8", "12/8"].map((m) => `<option>${m}</option>`).join("");
  showTheme();
  showHearing();
}

/* ---------- Light and dark ---------- */
const theme = () => document.documentElement.dataset.theme;
function showTheme() {
  const dark = theme() === "dark";
  for (const e of all("[data-act=theme]")) {
    e.querySelector("use").setAttribute("href", dark ? "#i-sun" : "#i-moon");
    e.title = t(dark ? "toLight" : "toDark");
    e.setAttribute("aria-label", e.title);
  }
  document.querySelector("[name=theme-color]").content = getComputedStyle(document.documentElement).getPropertyValue("--canvas").trim();
}
function useTheme(next) {
  document.documentElement.dataset.theme = next;
  memory.set("theme", next);
  showTheme();
  stage?.theme(next);
  for (const [canvas, notes] of covers) drawRoll(canvas, notes);
  if (sheet) { track = null; paint(false); }
}
for (const e of all("[data-act=lang]")) e.onclick = () => {
  useLang(lang === "vi" ? "en" : "vi");
  if (song) drawn = draw(); else look();
};
for (const e of all("[data-act=theme]")) e.onclick = () => useTheme(theme() === "dark" ? "light" : "dark");

/* ---------- Asking the server, telling the user ---------- */
async function api(path, options) {
  let answer;
  try { answer = await fetch(path, options); } catch { throw new Error(t("noServer")); }
  if (answer.ok) return answer;
  if (answer.status === 401 && me?.email) lockOut();
  throw new Error(reason(await answer.json().catch(() => ({}))));
}
const reason = (body) => typeof body.detail === "string" ? body.detail : t("oops");
const ask = async (path, body) => (await api(path, body && {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
})).json();

let toastTimer;
function toast(text, keep) {
  $("toast").textContent = text;
  $("toast").hidden = !text;
  clearTimeout(toastTimer);
  if (!keep) toastTimer = setTimeout(() => { $("toast").hidden = true; }, 5000);
}

/* ---------- The picture of a piece ---------- */
// notes: [second, length, pitch, velocity, left hand?]
function drawRoll(canvas, notes, muted) {
  const w = canvas.clientWidth, h = canvas.clientHeight, dense = Math.min(devicePixelRatio || 1, 2);
  if (!w || !notes.length) return;
  canvas.width = w * dense;
  canvas.height = h * dense;
  const pen = canvas.getContext("2d"), style = getComputedStyle(document.documentElement);
  const colours = muted ? [muted, muted] : [style.getPropertyValue("--right"), style.getPropertyValue("--left")];
  const low = Math.min(...notes.map((n) => n[2])), high = Math.max(...notes.map((n) => n[2]));
  const end = Math.max(...notes.map((n) => n[0] + n[1])), thick = Math.max(1.5, Math.min(3.5, h / (high - low + 4) * 1.5));
  pen.scale(dense, dense);
  for (const side of [1, 0]) {
    pen.fillStyle = colours[side];
    for (const n of notes) {
      if (n[4] !== side) continue;
      pen.globalAlpha = 0.45 + 0.55 * Math.min(1, n[3] / 90);
      const y = (h - thick) * (1 - (n[2] - low) / Math.max(1, high - low));
      pen.beginPath();
      pen.roundRect(n[0] / end * w, y, Math.max(1.5, n[1] / end * w), thick, thick / 2);
      pen.fill();
    }
  }
}

/* ---------- The sound of the piano ---------- */
let ctx, output, hall, bank;
const sounding = new Set();

async function loadPiano(background) {
  // With the silent switch of an iPhone on, background music stays silent, but a sheet that was asked for is heard.
  if (navigator.audioSession) navigator.audioSession.type = background ? "ambient" : "playback";
  ctx ??= new AudioContext();
  if (!bank) {
    output = ctx.createDynamicsCompressor();
    output.threshold.value = -14;
    output.connect(ctx.destination);
    hall = ctx.createConvolver();
    hall.buffer = echo();
    hall.connect(new GainNode(ctx, { gain: 0.5 })).connect(output);
    bank = Promise.all(Array.from({ length: 30 }, async (_, k) =>
      ctx.decodeAudioData(await (await api(`samples/${21 + 3 * k}.mp3`)).arrayBuffer())));
    bank.catch(() => { bank = null; });
  }
  await ctx.resume();
  return bank;
}

function echo() { // of a room, made here so that no file has to be loaded
  const size = Math.round(ctx.sampleRate * 2.6), room = ctx.createBuffer(2, size, ctx.sampleRate);
  for (const side of [0, 1]) {
    const wave = room.getChannelData(side);
    for (let k = 0, soft = 0; k < size; k++) wave[k] = (soft += (Math.random() * 2 - 1 - soft) * 0.2) * (1 - k / size) ** 3.2;
  }
  return room;
}

function strike(buffers, pitch, velocity, at, length, background) {
  const k = Math.min(29, Math.round((pitch - 21) / 3));
  const source = ctx.createBufferSource(), gain = ctx.createGain();
  source.buffer = buffers[k];
  source.playbackRate.value = 2 ** ((pitch - 21 - 3 * k) / 12);
  const loud = (background ? 0.8 : 0.5) * (velocity / 100) ** 1.5; // background music is played softly, so it is turned up a little for phone speakers
  gain.gain.setValueAtTime(loud, at);
  gain.gain.setValueAtTime(loud, at + length);
  const fade = background ? 0.9 : 0.22;
  gain.gain.exponentialRampToValueAtTime(0.0008, at + length + fade);
  source.connect(gain).connect(output);
  if (background) gain.connect(hall);
  source.start(at);
  source.stop(at + length + fade + 0.03);
  sounding.add(source);
  source.onended = () => sounding.delete(source);
}

function hush() {
  for (const s of sounding) { try { s.stop(); } catch { /* had not started yet */ } }
  sounding.clear();
}

/* ---------- The keys below the sheet ---------- */
const inSeconds = () => sheet.notes.map((n) => { const a = secondAt(n.on); return [a, secondAt(n.on + n.len) - a, n.pitch, n.velocity, n.hand ? 1 : 0]; });

let keys = {};
function layKeys(low, high) { // flat keys for a device that cannot draw the 3D piano, only as many as the piece needs
  const black = (p) => [1, 3, 6, 8, 10].includes(p % 12);
  if (innerWidth > 1000) { low = 21; high = 108; }
  low = Math.max(21, low - low % 12);
  high = Math.min(108, Math.max(high - high % 12 + 11, low + 35));
  if (black(low)) low--;
  const white = [];
  for (let p = low; p <= high; p++) if (!black(p)) white.push(p);
  const width = 100 / white.length;
  keys = {};
  $("keys").replaceChildren(...Array.from({ length: high - low + 1 }, (_, k) => {
    const p = low + k, key = document.createElement("i"), at = white.indexOf(p);
    key.style.left = `${at >= 0 ? at * width : (white.indexOf(p - 1) + 1) * width - width * 0.3}%`;
    key.style.width = `${at >= 0 ? width : width * 0.6}%`;
    if (at < 0) key.className = "black";
    return keys[p] = key;
  }));
}

/* ---------- Playback ---------- */
const player = { on: false, tick: 0, next: 0, startSecond: 0, startAt: 0, buffers: null, turn: 0 };
const original = $("original");
const byOriginal = () => document.querySelector("[name=voice]:checked").value === "original";

// Playback breathes with the player's own timing instead of ticking like a metronome.
const secondAt = (tick) => between(tick, 0, 1);
const tickAt = (second) => between(second, 1, 0);
function between(x, from, to) { // reads the clock that ties ticks to seconds, in either direction
  const c = sheet.clock;
  let a = 0, b = c.length - 1;
  while (b - a > 1) { const m = (a + b) >> 1; if (c[m][from] <= x) a = m; else b = m; }
  const step = (c[b][from] - c[a][from]) || 1;
  return c[a][to] + (x - c[a][from]) * (c[b][to] - c[a][to]) / step;
}

function showPlaying(on) {
  $("play").classList.toggle("playing", on);
  $("play").setAttribute("aria-label", t(on ? "stop" : "play"));
}

async function play() {
  const turn = ++player.turn;
  if (player.tick >= sheet.end - 1) player.tick = 0;
  showPlaying(true);
  try {
    if (byOriginal()) {
      original.currentTime = Math.max(0, secondAt(player.tick));
      await original.play();
    } else {
      player.buffers = await loadPiano();
    }
  } catch (e) {
    if (turn === player.turn) { stop(); toast(e.message || t("noSound")); }
    return;
  }
  if (turn !== player.turn) return;
  player.startSecond = secondAt(player.tick);
  player.startAt = ctx ? ctx.currentTime + 0.08 : 0;
  player.next = sheet.notes.findIndex((n) => n.on >= player.tick);
  if (player.next < 0) player.next = sheet.notes.length;
  player.on = true;
  pump();
  requestAnimationFrame(frame);
}

function stop() {
  player.turn++;
  player.on = false;
  original.pause();
  hush();
  showPlaying(false);
}

function pump() { // plans 1.5 seconds ahead, so that the sound goes on in a background tab
  if (!player.on || byOriginal()) return;
  while (player.next < sheet.notes.length) {
    const n = sheet.notes[player.next];
    const at = player.startAt + secondAt(n.on) - player.startSecond;
    if (at > ctx.currentTime + 1.5) break;
    const length = secondAt(n.on + n.len) - secondAt(n.on);
    strike(player.buffers, n.pitch, n.velocity, Math.max(at, ctx.currentTime), Math.max(length * 0.96, 0.06));
    player.next++;
  }
  setTimeout(pump, 300);
}

function frame() {
  if (!player.on) return;
  player.tick = tickAt(byOriginal()
    ? original.currentTime
    : player.startSecond + Math.max(0, ctx.currentTime - player.startAt));
  if (player.tick >= sheet.end || original.ended) {
    stop();
    player.tick = 0;
    paint(true);
    return;
  }
  paint(true);
  requestAnimationFrame(frame);
}

function moveTo(tick) {
  const again = player.on;
  if (again) stop();
  player.tick = Math.max(0, Math.min(tick, sheet.end));
  paint(false);
  if (again) play();
}

let lit = new Set();
function paint(follow) {
  const now = new Set();
  const list = sheet.notes, tick = player.tick;
  for (let k = firstNear(tick); k < list.length && list[k].on <= tick; k++) if (tick < list[k].on + list[k].len) now.add(list[k]);
  for (const n of lit) if (!now.has(n)) mark(n, false);
  for (const n of lit) if (now.has(n)) mark(n, true); // a key shared with a note that has just ended
  for (const n of now) if (!lit.has(n)) mark(n, true);
  if (follow && now.size && [...now].some((n) => !lit.has(n))) keepInView([...now].pop());
  lit = now;
  const begin = secondAt(0), whole = secondAt(sheet.end) - begin, gone = Math.max(0, secondAt(tick) - begin);
  $("now").textContent = minutes(gone);
  $("end").textContent = minutes(whole);
  if (document.activeElement !== $("seek") || player.on) $("seek").value = 1000 * gone / whole;
  paintTrack(gone / whole);
  stage?.at(secondAt(tick));
}

let track = null; // the picture of the piece twice: heard, and still to come
function paintTrack(part) {
  const canvas = $("roll"), w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w) return;
  if (!track) {
    const begin = secondAt(0), css = getComputedStyle(document.documentElement);
    const notes = inSeconds().map(([at, ...rest]) => [at - begin, ...rest]);
    track = [css.getPropertyValue("--faint"), null].map((muted) => {
      const layer = canvas.cloneNode();
      Object.defineProperties(layer, { clientWidth: { value: w }, clientHeight: { value: h } });
      drawRoll(layer, notes, muted);
      return layer;
    });
    track.ink = css.getPropertyValue("--ink");
    [canvas.width, canvas.height] = [track[0].width, track[0].height];
  }
  const pen = canvas.getContext("2d"), at = Math.round(canvas.width * part), dense = canvas.width / w;
  pen.clearRect(0, 0, canvas.width, canvas.height);
  if (at < canvas.width) pen.drawImage(track[0], at, 0, canvas.width - at, canvas.height, at, 0, canvas.width - at, canvas.height);
  if (at) pen.drawImage(track[1], 0, 0, at, canvas.height, 0, 0, at, canvas.height);
  pen.fillStyle = track.ink;
  pen.fillRect(Math.min(canvas.width - 2 * dense, at), 0, 2 * dense, canvas.height);
}

function firstNear(tick) { // goes back as far as the longest note can reach
  let a = 0, b = sheet.notes.length;
  while (a < b) { const m = (a + b) >> 1; if (sheet.notes[m].on < tick - sheet.longest) a = m + 1; else b = m; }
  return a;
}

function mark(n, on) {
  const name = n.hand ? "on-left" : "on-right";
  keys[n.pitch]?.classList.toggle(name, on);
  for (const id of n.ids) document.getElementById(id)?.classList.toggle(name, on);
}

function keepInView(n) {
  const system = document.getElementById(n.ids[0])?.closest(".system");
  if (!system) return;
  const s = system.getBoundingClientRect(), b = $("sheet").getBoundingClientRect();
  if (s.top < b.top || s.bottom > b.bottom - 10) $("sheet").scrollBy({ top: s.top - b.top - 16, behavior: calm.matches ? "auto" : "smooth" });
}

/* ---------- Sheet ---------- */
async function draw() {
  const mine = ++request, id = song.id;
  $("sheet").classList.add("busy");
  try {
    const css = getComputedStyle($("sheet"));
    const width = Math.round($("sheet").clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight));
    const data = await ask(`/api/songs/${id}/sheet?width=${width}`, settings);
    if (mine !== request || song?.id !== id) return;
    const place = sheet ? player.tick / sheet.end : 0;
    stop();
    for (const n of lit) mark(n, false);
    lit = new Set();
    data.longest = Math.max(...data.notes.map((n) => n.len));
    sheet = data;
    // SVG that Verovio drew on the server. Nothing that anybody typed is in it, not even the title.
    $("sheet").innerHTML = data.pages.join("");
    track = null;
    player.tick = place * sheet.end;
    giveNotes();
    if (document.activeElement !== $("title")) $("title").value = data.title;
    document.title = `${data.title} | Piano sheet`;
    showSettings();
    paint(false);
  } catch (e) {
    if (mine === request) toast(e.message);
  } finally {
    if (mine === request) $("sheet").classList.remove("busy");
  }
}

function showSettings() {
  const shift = settings.transpose;
  $("key").textContent = sheet.key + (shift ? ` (${shift > 0 ? "+" : "−"}${Math.abs(shift)})` : "");
  $("down").disabled = shift <= -6;
  $("up").disabled = shift >= 6;
  $("chords").checked = settings.chords;
  $("time").options[0].textContent = settings.time === "auto" ? t("autoAs", { meter: sheet.meter }) : t("auto");
  $("time").value = settings.time;
  $("bpm").value = sheet.bpm;
  $("split").value = settings.split ?? "";
  $("facts").textContent = t("facts", sheet);
}

const change = (patch) => { settings = { ...settings, ...patch }; drawn = draw(); };
$("down").onclick = () => change({ transpose: settings.transpose - 1 });
$("up").onclick = () => change({ transpose: settings.transpose + 1 });
$("chords").onchange = (e) => change({ chords: e.target.checked });
$("time").onchange = (e) => change({ time: e.target.value, bar_shift: 0 });
$("bpm").onchange = (e) => {
  const v = Number(e.target.value);
  if (v >= 25 && v <= 320) change({ bpm: v, bar_shift: 0 }); else e.target.value = sheet.bpm;
};
$("half").onclick = () => change({ bpm: Math.max(25, sheet.bpm / 2), bar_shift: 0 });
$("double").onclick = () => change({ bpm: Math.min(320, sheet.bpm * 2), bar_shift: 0 });
$("earlier").onclick = () => change({ bar_shift: (settings.bar_shift - 1) % sheet.per_bar });
$("later").onclick = () => change({ bar_shift: (settings.bar_shift + 1) % sheet.per_bar });
$("split").onchange = (e) => change({ split: e.target.value ? Number(e.target.value) : null });
$("reset").onclick = () => change({ time: "auto", bpm: null, bar_shift: 0, split: null });
$("title").onchange = (e) => change({ title: e.target.value.trim() || null });
$("title").onkeydown = (e) => { if (e.key === "Enter") e.target.blur(); };

/* The adjust panel: beside the sheet on a computer, sliding up from below on a phone */
let opener = null;
function openPanel() {
  opener = document.activeElement;
  $("adjust").classList.add("open");
  $("veil").hidden = false;
  $("adjust").querySelector(".shut").focus({ preventScroll: true });
}
function closePanel() {
  if (!$("adjust").classList.contains("open")) return;
  $("adjust").classList.remove("open");
  $("veil").hidden = true;
  opener?.focus({ preventScroll: true });
}
document.querySelector("[data-act=tuning]").onclick = openPanel;
$("adjust").querySelector(".shut").onclick = closePanel;
$("veil").onclick = closePanel;

for (const button of all("[data-export]")) {
  button.onclick = async () => {
    const kind = button.dataset.export, path = `/api/songs/${song.id}/export/${kind}`;
    button.disabled = true;
    if (kind === "pdf") toast(t("making"), true);
    try {
      await drawn;
      await (await api(path)).blob(); // a problem is shown here; the link below then downloads the finished file
      const link = document.createElement("a");
      link.href = path;
      link.download = "";
      link.click();
      toast(t("saved", { name: `${sheet.title}.${kind}` }));
      closePanel();
    } catch (e) { toast(e.message); }
    button.disabled = false;
  };
}

$("remove").onclick = () => {
  $("gone-lead").textContent = t("removeLead", { title: $("title").value });
  $("gone").showModal();
};
$("gone-yes").onclick = async () => {
  const id = song.id, title = $("title").value;
  $("gone-yes").disabled = true;
  try {
    await drop(id);
    shelf = shelf.filter((s) => s.id !== id);
    location.hash = "";
    toast(t("removed", { title }));
  } catch (e) { toast(e.message); }
  $("gone").close();
  $("gone-yes").disabled = false;
};

/* ---------- Telegram ---------- */
$("telegram").onclick = async () => {
  const id = song.id;
  $("telegram").disabled = true;
  try {
    const bot = await ask("/api/telegram");
    if (bot.linked) {
      toast(t("sending"), true);
      await drawn;
      await ask(`/api/songs/${id}/telegram`, {});
      toast(t("sent", { to: bot.to }));
    } else openBot(bot);
  } catch (e) { toast(e.message); }
  $("telegram").disabled = false;
};

function openBot(bot) {
  botProblem("");
  $("bot").showModal();
  showBot(bot);
}

function botProblem(text) {
  $("bot-problem").textContent = text;
  $("bot-problem").hidden = !text;
}

function showBot(bot) {
  $("bot-form").hidden = !!bot.name;
  $("bot-start").hidden = !bot.name;
  if (!bot.name) return;
  $("bot-link").href = `https://t.me/${bot.name}?start=${bot.code}`;
  $("bot-wait").innerHTML = WORDS[lang].botWait.replace("{code}", `/start ${bot.code}`);
  showPeople(bot.people);
  waitForStart();
}

function showPeople(people) { // whoever pressed Start before is picked by name
  $("bot-people").hidden = !people.length;
  $("bot-people").lastElementChild.replaceChildren(...people.map((person) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "key";
    button.textContent = person.name;
    button.onclick = async () => {
      try { if ((await ask("/api/telegram/link", { id: person.id })).linked) botReady(); } catch (e) { botProblem(e.message); }
    };
    return button;
  }));
}

function botReady() { // connected from a sheet, so that sheet is sent right away
  $("bot").close();
  if (song) $("telegram").click(); else openAccount();
}

let botTurn = 0;
async function waitForStart() {
  const turn = ++botTurn;
  const current = () => $("bot").open && turn === botTurn;
  let failed = false;
  while (current()) {
    try {
      const bot = await ask("/api/telegram/link", {});
      if (!current()) return;
      if (failed) botProblem("");
      failed = false;
      if (bot.linked) return botReady();
      showPeople(bot.people);
    } catch (e) { if (current()) { failed = true; botProblem(e.message); } }
    await sleep(1500);
  }
}

$("bot-form").onsubmit = async (e) => {
  e.preventDefault();
  const button = e.target.querySelector("button");
  botProblem("");
  button.disabled = true;
  try {
    const bot = await ask("/api/telegram", { token: $("token").value });
    $("token").value = "";
    showBot(bot);
  } catch (e) { botProblem(e.message); }
  button.disabled = false;
};
$("token").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("bot-form").requestSubmit(); } };
$("bot-other").onclick = () => { // the old bot keeps working until a new code is accepted
  botTurn++;
  botProblem("");
  showBot({ name: null });
  $("token").focus();
};

/* ---------- Going on with the phone ---------- */
$("open-phone").onclick = async () => {
  try {
    $("qr").innerHTML = (await ask("/api/phone")).qr; // SVG drawn by the server
    $("phone").showModal();
  } catch (e) { toast(e.message); }
};

/* ---------- Coming in, going out ---------- */
let me = null; // { email, clerk, site }: who is signed in, Clerk's public key, the address of the website

function meet(who) {
  me = who;
  document.body.dataset.who = me.email ? "owner" : "guest";
  if (!me.email) { shelf = []; listReady(); listDue(); }
  $("account-email").textContent = me.email || "";
  $("open-phone").hidden = !me.email || !me.site || !matchMedia("(pointer: fine)").matches;
  if (!me.email && me.clerk) clerk(me.clerk).catch(() => {}); // loaded ahead, so that the button leads to Google at once
}
function refuse(text) {
  $("refused").textContent = text;
  $("refused").hidden = !text;
}
function entering(on) {
  $("google").disabled = on;
  $("google").lastElementChild.textContent = t(on ? "entering" : "enter");
}

async function enter(way) { // Clerk says who this is, the server decides whether they may come in
  refuse("");
  entering(true);
  try {
    if (!me.clerk) meet(await ask("/api/me"));
    if (!me.clerk) throw new Error(t("noKey"));
    const session = await way(me.clerk).catch((e) => { console.warn(e); return null; });
    if (!session) throw new Error(t("noEnter"));
    const token = await session.getToken();
    try { meet(await ask("/api/session", { token })); } finally { session.remove().catch(() => {}); } // the app remembers this device by itself, so Clerk gets its session back
  } catch (e) { refuse(e.message); }
  entering(false);
}
$("google").onclick = async () => { await enter(toGoogle); if (me.email) route(); };

function lockOut() {
  meet({ ...me, email: null });
  refuse(t("lost"));
  if (location.hash) location.hash = ""; else home();
}
$("leave").onclick = async () => {
  try { meet(await ask("/api/leave", {})); $("account").close(); refuse(""); home(); } catch (e) { toast(e.message); }
};

async function openAccount() {
  if (!$("account").open) $("account").showModal();
  $("bot-now").textContent = $("bot-change").textContent = "";
  try {
    const bot = await ask("/api/telegram");
    $("bot-now").textContent = bot.linked ? t("botNow", { to: bot.to }) : t("botNone");
    $("bot-change").textContent = t(bot.linked ? "botChange" : "botGo");
    $("bot-change").onclick = async () => {
      try { const next = bot.linked ? await ask("/api/telegram/unlink", {}) : bot; $("account").close(); openBot(next); } catch (e) { $("bot-now").textContent = e.message; }
    };
  } catch (e) { $("bot-now").textContent = e.message; }
}
$("open-account").onclick = openAccount;
for (const box of all("dialog")) {
  for (const button of all(".shut, .no", box)) button.onclick = () => box.close();
  box.onclick = (e) => { if (e.target === box) box.close(); };
}

/* ---------- Listening and seeking ---------- */
$("sheet").onclick = (e) => {
  const at = e.target.closest?.(".note") || e.target.closest?.(".measure")?.querySelector(".note");
  const n = at && sheet.notes.find((n) => n.ids.includes(at.id));
  if (n) moveTo(n.on);
};
$("play").onclick = () => { if (!sheet) return; if (player.on || $("play").classList.contains("playing")) stop(); else play(); };
$("seek").oninput = (e) => {
  const begin = secondAt(0);
  moveTo(tickAt(begin + e.target.value / 1000 * (secondAt(sheet.end) - begin)));
};
for (const radio of all("[name=voice]")) {
  radio.onchange = () => { const again = player.on; stop(); if (again) play(); };
}
addEventListener("keydown", (e) => {
  if (e.key === "Escape") closePanel();
  if (e.code !== "Space" || !sheet || document.querySelector("dialog[open]")) return;
  if (e.target.closest?.("input:not([type=range]):not([type=radio]), select, button, textarea, a")) return;
  e.preventDefault();
  $("play").click();
});

let resizeTimer, lastWidth = innerWidth;
addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (Math.abs(innerWidth - lastWidth) < 30) return; // only the address bar of a phone, coming and going
    lastWidth = innerWidth;
    for (const [canvas, notes] of covers) drawRoll(canvas, notes);
    if (sheet) drawn = draw();
  }, 250);
});

/* ---------- The piano ---------- */
// One 3D piano in two places: on the front page it plays the background music, with a sheet open it sits below the sheet.
const TUNE = gymnopedie();
let stage = null, stageBuffers = null, hearing = false;
const underSheet = () => document.body.dataset.view === "song";

async function openPiano() {
  if (!stage && !openPiano.asked) {
    openPiano.asked = true;
    try {
      const { openStage } = await import("./stage.js");
      stage = openStage($("stage"), {
        calm: () => calm.matches, ended: playTune,
        strike: (pitch, velocity, length) => strike(stageBuffers, pitch, velocity, ctx.currentTime, length, true),
      });
      stage.theme(theme());
      new IntersectionObserver(tend).observe($("stage"));
      new ResizeObserver(() => stage.resize()).observe($("stage")); // Safari may get here before the style sheet has given it a size
      document.addEventListener("visibilitychange", tend);
      $("stage").classList.add("ready");
    } catch { stage = null; document.body.classList.add("no-stage"); } // no WebGL on this device
  }
  if (stage) seat(); else if (sheet) giveNotes();
}

function tend() { // runs on the front page only; scrolled out of view, the music goes on but nothing is drawn
  const inView = $("stage").getBoundingClientRect().bottom > 0;
  stage.run(!document.hidden && !underSheet() && (hearing || inView), inView);
}

function seat() {
  (underSheet() ? $("keys") : $("home")).prepend($("stage"));
  stage.place(underSheet());
  tend();
  if (underSheet()) { if (sheet) giveNotes(); } else { stage.resize(); playTune(); if (wantsMusic() && ctx?.state === "running") music(true); }
}

function giveNotes() { // of the open sheet, so that the piano knows which keys to show
  if (stage) stage.play(inSeconds(), secondAt(player.tick));
  else if (document.body.classList.contains("no-stage")) layKeys(Math.min(...sheet.notes.map((n) => n.pitch)), Math.max(...sheet.notes.map((n) => n.pitch)));
}

/* Background music, remembered once it was turned on. Browsers allow sound only after a touch, so next time any touch will do. */
const wantsMusic = () => memory.get("music") === "on";
const playTune = () => stage?.play(TUNE, hearing ? -0.6 : 9); // without sound it starts in the middle of a phrase, so that notes are falling

async function music(on) {
  if (on) {
    try { stageBuffers = await loadPiano(true); } catch (e) { return toast(e.message || t("noSound")); }
    if (hearing || underSheet()) return;
  } else hush();
  hearing = on;
  stage?.sound(on);
  if (stage) tend();
  showHearing();
}

function showHearing() {
  $("hear").querySelector("use").setAttribute("href", hearing ? "#i-loud" : "#i-mute");
  $("hear").setAttribute("aria-pressed", hearing);
  $("hear").title = t(hearing ? "quiet" : "listen");
}

$("hear").onclick = () => { memory.set("music", hearing ? "" : "on"); music(!hearing); };
for (const kind of ["touchend", "click", "keydown"]) addEventListener(kind, (e) => {
  if (stage && !hearing && wantsMusic() && !underSheet() && !e.target.closest?.("#hear, #songs, #google, [data-act]")) music(true);
}, { passive: true });

let lastScroll = 0;
addEventListener("scroll", () => {
  if ($("home").hidden) return;
  stage?.scroll(scrollY / $("stage").clientHeight, scrollY - lastScroll);
  lastScroll = scrollY;
}, { passive: true });

{ // Touching the keys. A mouse, or a finger below the sheet, may slide. On the front page sliding scrolls, so a finger only taps.
  let held = 0, from = null;
  const free = (e) => e.pointerType === "mouse" || underSheet();
  const tap = async (e) => {
    const pitch = stage?.keyAt(e.clientX, e.clientY);
    if (!pitch || pitch === held) return;
    held = pitch;
    stage.touch(pitch);
    try { const buffers = await loadPiano(!underSheet()); strike(buffers, pitch, 78, ctx.currentTime, 0.7); } catch { /* without sound the key still goes down */ }
  };
  $("stage").onpointerdown = (e) => { held = 0; from = e; if (free(e)) tap(e); };
  $("stage").onpointermove = (e) => { if (e.buttons && free(e)) tap(e); };
  $("stage").onpointerup = (e) => { if (from && !free(e) && Math.hypot(e.clientX - from.clientX, e.clientY - from.clientY) < 10) tap(e); from = null; };
}

/* ---------- The front page ---------- */
let homeScroll = 0;
function show(view) {
  if ($("song").hidden && view === "song") homeScroll = scrollY;
  document.body.dataset.view = view;
  $("home").hidden = view !== "home";
  $("song").hidden = view !== "song";
  if (view === "home") { scrollTo(0, homeScroll); lastScroll = homeScroll; } else if (hearing) music(false);
  openPiano();
}

const rolls = new Map();   // the notes of each piece
const covers = new Map();  // the pictures now in the list
const rollOf = (id) => {
  if (!rolls.has(id)) rolls.set(id, ask(`/api/songs/${id}/roll`).then((r) => r.notes).catch(() => { rolls.delete(id); return []; }));
  return rolls.get(id);
};
const seen = new IntersectionObserver((list) => {
  for (const { isIntersecting, target } of list) if (isIntersecting) {
    seen.unobserve(target);
    rollOf(target.dataset.song).then((notes) => { covers.set(target, notes); drawRoll(target, notes); target.classList.add("ready"); });
  }
}, { rootMargin: "200px" });

let shelf = [];             // every piece, as the server last told
let shown = "";             // which of them are in the list now
let awake = true, drift = 0; // is the computer that listens on, and how far this clock is behind the server
let looks = 0, lookAgain = 0, lost = false;
const moving = (s) => s.status === "waiting" || s.status === "working";

async function look() { // at the pieces, and again for as long as one is on its way
  clearTimeout(lookAgain);
  if (!me?.email || document.hidden) return;
  const turn = ++looks;
  let pause = 0;
  try {
    const answer = await ask("/api/songs"), songs = answer.songs;
    if (turn !== looks) return;
    const before = new Set(shelf.filter(moving).map((s) => s.id));
    shelf = songs;
    awake = answer.awake;
    drift = answer.now - Date.now() / 1000;
    if (lost) { lost = false; problem(""); }
    listReady();
    listDue();
    const busy = songs.filter(moving);
    for (const s of songs) if (s.status === "ready" && before.has(s.id)) finished(s, busy.length);
    pause = busy.length && (!awake ? 20000 : busy.some((s) => s.status === "working") ? POLL : 4000);
  } catch (e) {
    if (turn !== looks) return;
    if (!song) { lost = true; problem(e.message); }
    pause = shelf.some(moving) && 10000;
  }
  if (pause) lookAgain = setTimeout(look, pause);
}
document.addEventListener("visibilitychange", () => { if (shelf.some(moving)) look(); });

function finished(s, busy) { // opens by itself, unless the user has gone on to something else
  if (!song && !busy && !sending.size && !$("url").value) location.hash = s.id; else toast(t("done", { title: s.title }));
}

function listReady() {
  const ready = shelf.filter((s) => s.status === "ready");
  $("empty").hidden = !!ready.length;
  const next = JSON.stringify(ready.map((s) => [s.id, s.title, s.settings.title]));
  if (next === shown) return;
  shown = next;
  covers.clear();
  $("songs").replaceChildren(...ready.map((s) => {
    const item = document.createElement("li"), link = document.createElement("a"), head = document.createElement("div");
    const name = document.createElement("b"), by = document.createElement("span"), long = document.createElement("time"), cover = document.createElement("canvas");
    link.href = `#${s.id}`;
    name.textContent = s.settings.title || s.title;
    by.textContent = s.artist || "";
    long.textContent = minutes(s.duration);
    cover.dataset.song = s.id;
    head.append(name, by);
    link.append(head, long, cover);
    item.append(link);
    seen.observe(cover);
    return item;
  }));
}

async function home() {
  for (const box of all("dialog[open]")) box.close();
  closePanel();
  if (sheet) { stop(); for (const n of lit) mark(n, false); }
  song = sheet = null;
  lit = new Set();
  request++;
  document.title = "Piano sheet";
  show("home");
  await look();
}

async function open(id) {
  try {
    const info = await ask(`/api/songs/${id}`);
    if (info.status !== "ready") { location.hash = ""; return; }
    song = info;
    settings = { ...DEFAULTS, ...info.settings };
    sheet = null;
    player.tick = 0;
    $("sheet").replaceChildren();
    $("title").value = settings.title || info.title;
    $("facts").textContent = "";
    original.src = `/api/songs/${id}/audio.mp3`;
    show("song");
    $("sheet").scrollTop = 0;
    lastWidth = innerWidth;
    await (drawn = draw());
  } catch (e) { location.hash = ""; problem(e.message); }
}

function problem(text) {
  $("problem").textContent = text;
  $("problem").hidden = !text;
}

/* ---------- New pieces, and the queue ---------- */
// The website only keeps the queue. A computer at home takes one piece after the other and tells how far it is.
const POLL = 1500;
const STEPS = { sound: [0, 40], sending: [40, 100], wait: [0, 2], download: [2, 12], listen: [12, 88], beat: [88, 96], write: [96, 100] };
const sending = new Map(); // files on their way from this device: { step, part, cut }
const cards = new Map();   // what is on screen of the pieces that are not ready

function listDue() {
  const due = shelf.filter((s) => s.status !== "ready").reverse(); // first come, first served
  for (const [id, card] of cards) if (!due.some((s) => s.id === id)) { card.remove(); cards.delete(id); }
  for (const s of due) {
    if (!cards.has(s.id)) $("work").append(newCard(s.id));
    const card = cards.get(s.id), file = sending.get(s.id), failed = s.status === "error";
    const step = file?.step || (s.status === "working" && s.step in STEPS ? s.step : s.status === "sending" ? "sending" : "wait");
    let part = file?.part || 0, text = t(`step_${step}`);
    if (file) text += `, ${Math.round(100 * part)}%`;
    else if (moving(s) && !awake) text = t("asleep");
    else if (s.status === "working") {
      const gone = Math.max(0, Date.now() / 1000 + drift - s.step_start), left = Math.round(s.step_seconds - gone);
      part = Math.min(1, (gone + POLL / 1000) / (s.step_seconds || 1)); // where it will be at the next look
      if (left > 3) text += `, ${t("left", { time: minutes(left) })}`;
    }
    card.querySelector("strong").textContent = s.title;
    card.querySelector("span").textContent = failed ? s.error : text;
    card.querySelector("span").classList.toggle("problem", failed);
    card.querySelector(".again").hidden = !failed;
    card.querySelector(".again").textContent = t("again");
    card.querySelector(".icon").title = t("dismiss");
    card.querySelector(".icon").setAttribute("aria-label", `${t("dismiss")}: ${s.title}`);
    card.querySelector(".bar").hidden = failed;
    card.querySelector("i").style.transform = `scaleX(${(STEPS[step][0] + (STEPS[step][1] - STEPS[step][0]) * part) / 100})`;
  }
  $("work").hidden = !due.length;
}

function newCard(id) {
  const card = $("card").content.firstElementChild.cloneNode(true);
  card.querySelector(".again").onclick = () => act(id, () => ask(`/api/songs/${id}/sent`, {}));
  card.querySelector(".icon").onclick = () => { const file = sending.get(id); if (file) file.cut.abort(); else act(id, () => drop(id)); };
  cards.set(id, card);
  return card;
}

async function act(id, what) {
  const buttons = all("button", cards.get(id));
  problem("");
  for (const b of buttons) b.disabled = true;
  try { await what(); await look(); } catch (e) { problem(e.message); }
  for (const b of buttons) b.disabled = false;
}

const drop = (id) => api(`/api/songs/${id}`, { method: "DELETE" });

function put(row) { // a piece that this page has just added, without waiting for the next look
  shelf = [row, ...shelf];
  listDue();
}

async function addLink(url) {
  const button = document.querySelector("#add button");
  problem("");
  button.disabled = true;
  try {
    put(await ask("/api/songs", { url }));
    $("url").value = "";
    look();
  } catch (e) { problem(e.message); }
  button.disabled = false;
}

async function addFile(file) {
  if (song) location.hash = "";
  problem("");
  const cut = new AbortController(), lock = await navigator.wakeLock?.request("screen").catch(() => null); // a phone that falls asleep stops sending
  let row;
  try {
    row = await ask("/api/songs", { name: file.name });
    const tell = (step) => (part) => { sending.set(row.id, { step, part, cut }); listDue(); };
    tell("sound")(0);
    put(row);
    const { soundOf, send } = await import("./sound.js");
    const sound = await soundOf(file, tell("sound"), cut.signal);
    await send(row.put, sound, tell("sending"), cut.signal);
    cut.signal.throwIfAborted();
    await ask(`/api/songs/${row.id}/sent`, {});
  } catch (e) {
    if (row) await drop(row.id).catch(() => {});
    if (!cut.signal.aborted) { console.warn(e); problem(e instanceof RangeError ? t("tooBig") : e instanceof TypeError ? t("noServer") : e.message || t("oops")); }
  }
  sending.delete(row?.id);
  lock?.release();
  look();
}
addEventListener("beforeunload", (e) => { if (sending.size) e.preventDefault(); });

$("add").onsubmit = (e) => {
  e.preventDefault();
  if (!$("url").value.trim()) { problem(t("needUrl")); $("url").focus(); return; }
  $("url").blur(); // puts the phone keyboard away, so that the progress can be seen
  addLink($("url").value);
};
$("file").onchange = (e) => { if (e.target.files[0]) addFile(e.target.files[0]); e.target.value = ""; };
$("back").onclick = () => { location.hash = ""; };

let dragging = 0;
const hasFile = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
addEventListener("dragenter", (e) => { if (hasFile(e)) { dragging++; $("drop").hidden = false; } });
addEventListener("dragleave", (e) => { if (hasFile(e) && --dragging <= 0) { dragging = 0; $("drop").hidden = true; } });
addEventListener("dragover", (e) => { if (hasFile(e)) e.preventDefault(); });
addEventListener("drop", (e) => {
  if (!hasFile(e)) return;
  e.preventDefault();
  dragging = 0;
  $("drop").hidden = true;
  if (e.dataTransfer.files[0] && me?.email) addFile(e.dataTransfer.files[0]);
});

useLang(lang);
function route() {
  const id = location.hash.slice(1);
  if (me?.email && /^[0-9a-f]{12}$/.test(id)) open(id); else home();
}
(async () => {
  const back = location.pathname === "/sso-callback";
  if (back || !location.hash) show("home"); // the piano appears at once, without waiting for the server
  try { meet(await ask("/api/me")); } catch (e) { meet({}); refuse(e.message); }
  if (back) {
    if (!me.email) await enter(fromGoogle);
    history.replaceState(null, "", "/");
  }
  route();
  addEventListener("hashchange", route);
})();
