/* MixClip review screen.
   Reads the open set's data from /set/: peaks.json (its waveform), moments.json, bars.json (every bar's start) and
   songs.json (Shazam's guesses). Video and sound come from the 540p review copy at /media/review.mp4; covers are real
   frames from the set and show until the video has a frame. Liquid knob maths
   (src/data/reelMotion.ts liquidStep, D-0263). */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const TYPE_VAR = { drop: "--t-drop", rewind: "--t-rewind", crowd: "--t-crowd", blend: "--t-blend", own: "--t-own" };
// the stop finder can't tell a rewind from a DJ stop or a cut, and blends come from Shazam: both say so
const TYPE_LABEL = { drop: "DROP", rewind: "STOP", crowd: "CROWD", blend: "BLEND?", own: "YOUR PICK" };
const label = (m) => (m.ai ? "AI PICK" : m.type === "crowd" && m.visualOnly ? "CROWD?" : m.type === "blend" && m.source === "sound" ? "BLEND? (HEARD)"
  : TYPE_LABEL[m.type] || m.type.toUpperCase());
const mkey = (m) => `${m.type}@${m.time.toFixed(2)}`;
function whatHappened(m) {
  if (m.ai) return `${m.note ? `${m.note.replace(/([^.!?])$/, "$1.")} ` : ""}Made by an AI model. Keep it, skip it, or change it like any other: once you do, the AI can't change it.`;
  if (m.type === "own") return "A clip you made yourself. In Adjust, MOVE shifts it along the set a bar at a time.";
  if (m.type === "drop") return m.absent != null ? `The bass comes back after ${m.absent} bars without it.` : "The bass comes back.";
  if (m.type === "rewind") return `The music stops for ${m.length} s. A rewind, a DJ stop or a cut? Check by ear.`
    + (m.toSong ? ` Shazam's answer changes here: ${m.fromSong} → ${m.toSong}, so likely a cut into the next track.` : "");
  if (m.type === "blend" && m.source === "sound") return "The sound changes here (harmony, timbre and bass) as if into another track, "
    + "but Shazam didn't name a change. A guess from the audio alone: check it by ear.";
  if (m.type === "blend") return `Shazam's answer changes from ${m.fromSong} to ${m.toSong} somewhere in this clip.`
    + (m.source === "both" ? " The sound changes here too." : "") + " Experimental: the mix point is a guess.";
  if (m.type === "crowd") return `Hands go up in the crowd (about ${m.hands} at once). Found from the video alone, away from any drop or stop: club lights and a moving camera can fool it, so check it.`;
  return "";
}
const STORE = "mixclip-proto-v1"; // v2 format inside: decisions keyed by moment type and time

const state = { peaks: null, moments: [], songs: [], bars: [], noVideo: false, sel: 0, mode: "focus", playing: null, filter: "all",
  playIdx: null, resumeIdx: null, hoverPlay: false, hoverIdx: null, muted: false, adjRaf: 0, volume: 1 };
const VOL_STORE = "mixclip-volume";
// the song playing at time t (from Shazam, built by tools/build_ui_data.py), or null
const songAt = (t) => state.songs.find((s) => t >= s.start && t < s.end) || null;
const songName = (s) => (s && s.title ? `${s.artist} – ${s.title}` : "Unknown song");

function fmt(t) {
  t = Math.max(0, Math.round(t));
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
const cur = () => state.moments[state.sel];
// a clip length or a place inside a clip, as a clock: 41.9 -> 0:42, 62.2 -> 1:02
function clock(sec) { const s = Math.max(0, Math.round(sec)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }

/* ---------- settings + decisions on disk: the review server keeps both next to the set, so every browser shares them ---------- */
const DEFAULT_SETTINGS = { export: { width: 1080, height: 1920, quality: "high", encoder: "auto", fade_beats: 1, loudness: true, lufs: -14, true_peak: -1.5, folder: "", end_card: false, brand_corner: "tl", brand_size: "m", auto_name: true, raw_copy: false },
  clips: { before: 8, after: 16, follow: "calm" },
  screen: { show: { drop: true, rewind: true, blend: true, crowd: true }, hover_preview: true, advance_after_decide: true }, people: { auto: true }, songs: { auto: true } };
const SET_STORE = "mixclip-settings";
const clone = (o) => JSON.parse(JSON.stringify(o));
async function api(method, path, body) {
  const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.error || r.statusText), { status: r.status });
  return j;
}
const getPath = (o, p) => p.split(".").reduce((x, k) => (x == null ? x : x[k]), o);
function setPath(o, p, v) { const ks = p.split("."), last = ks.pop(); ks.reduce((x, k) => (x[k] ??= {}), o)[last] = v; }
const shown = (m) => !m.gone && state.settings?.screen?.show?.[m.type] !== false;
function fadeText() { const b = state.settings.export.fade_beats; return b === 0 ? "off in Settings" : b === 0.5 ? "½ beat" : `${b} beat${b === 1 ? "" : "s"}`; }
function isTouched(m) { return !m.gone && (m.state !== "new" || m.inBars !== m.defIn || m.outBars !== m.defOut || m.cropX !== 0.5 || m.fade !== true || m.loud !== true || hasMoves(m) || m.place != null || m.who != null || m.logo != null || m.voice != null || m.caps != null || lookOf(m) !== "full" || !!m.ai); }

/* ---------- filter: look at one decision at a time (the moment you're on stays in view until you move on) ---------- */
const FILTERS = { all: "ALL", new: "TO GO", kept: "KEPT", skipped: "SKIPPED" };
const matches = (m) => shown(m) && (state.filter === "all" || m.state === state.filter);
const byTime = (a, b) => state.moments[a].time - state.moments[b].time || a - b;   // your own clips sit at the end of the list: shown in their place
function visible() { return state.moments.map((_, i) => i).filter((i) => i === state.sel || matches(state.moments[i])).sort(byTime); }
function step(d) {
  const vis = visible(), pos = vis.indexOf(state.sel);
  select(vis[(pos + d + vis.length) % vis.length]);
}
function setFilter(f) {
  const n = state.moments.filter((m) => shown(m) && (f === "all" || m.state === f)).length;
  if (!n) { toast(`Nothing ${FILTERS[f].toLowerCase()} yet`, "info"); return; }
  state.filter = f;
  if (matches(cur())) renderAll(); else select(state.moments.map((_, i) => i).filter((i) => matches(state.moments[i])).sort(byTime)[0] ?? 0);
  $(".rail")?.scrollTo({ top: 0 });
  $(`.row[data-i="${state.sel}"]`)?.scrollIntoView({ block: "nearest" });
}
const barSec = (m) => 240 / m.bpm;
const clipLen = (m) => clipEnd(m) - clipStart(m);

/* ---------- data ---------- */
// each set's data comes from its own folder (/set/...)
let STORE_KEY = STORE;
async function load() {
  let st = null;
  try { st = await api("GET", "/api/state"); } catch (e) {
    state.loadError = e.status && e.status !== 404 ? e.message || `the engine answered with error ${e.status}` : "MixClip isn't running: open it from its icon"; return;
  }
  if (!st.set?.ready) {   // no set open yet, or it isn't ready: the Sets page is all there is
    Object.assign(state, { api: true, noSet: true, settings: st.settings, setInfo: st.set, sets: st.sets, prep: st.prepare });
    return;
  }
  const base = "set/";
  STORE_KEY = `${STORE}:${st.set.job}`;
  let real;
  try {
    state.peaks = await (await fetch(base + "peaks.json")).json();
    real = await (await fetch(base + "moments.json")).json();
  } catch {   // the drive went, or a file is damaged: the Sets page, with the reason
    Object.assign(state, { api: true, noSet: true, settings: st.settings, setInfo: st.set, sets: st.sets, prep: st.prepare,
      setsNote: `MixClip couldn't read ${st.set.name}'s files. Check its drive is plugged in, then close MixClip and open it again. `
        + "If it still can't, forget the set and add its video again." });
    return;
  }
  state.moments = real.moments.map((m, i) => ({ id: i, type: m.type, time: m.time, bpm: m.bpm, score: m.score,
    bar: m.bar, inBars: m.bar - m.in_bar, outBars: m.out_bar - m.bar, frame: m.frame, cropX: 0.5, state: "new",
    anaIn: m.bar - m.in_bar, anaOut: m.out_bar - m.bar, fade: true, loud: true,
    absent: m.absent_bars, length: m.length, fromSong: m.from_song, toSong: m.to_song, source: m.source,
    hands: m.hands, visualOnly: !!m.visual_only, crowd: m.crowd }));
  try { const r = await fetch(base + "songs.json"); if (r.ok) state.songs = (await r.json()).songs; } catch {}
  try { const r = await fetch(base + "bars.json"); if (r.ok) state.bars = (await r.json()).starts; } catch {}
  state.found = state.moments.length;
  Object.assign(state, { api: true, logos: st.logos || [], settings: st.settings, setInfo: st.set, xp: st.export, people: st.people, sets: st.sets, prep: st.prepare });
  const server = st.review;
  applyDefaultLengths(true);
  let local = null;
  try { local = JSON.parse(localStorage.getItem(STORE_KEY) || "null"); } catch {}   // a damaged copy: the one on disk is used
  let saved = local, push = false;
  // this browser's copy was made before something another window saved since: the newer list wins, this one is set aside
  const overtaken = server?.m && local && "base" in local && local.saved !== server.saved && (server.saved || 0) > (local.base || 0);
  if (overtaken && local.saved > server.saved) setAside();
  if (server?.m && local?.v === 2 && !local.saved) { saved = { v: 2, m: { ...local.m, ...server.m } }; push = true; } // first visit from this browser: merge
  else if (server?.m && (!local || overtaken || (server.saved || 0) >= (local.saved || 0))) saved = server;
  else if (local && state.api) push = true;
  state.base = server?.saved ?? null;   // what's on disk now: a save that finds something newer there is refused
  state.who = typeof saved?.who === "string" ? saved.who : "";   // the who-and-where line on the clips, per set
  state.line = saved?.line && typeof saved.line === "object" ? saved.line : null;   // the words' look, per set
  if (saved?.v === 2) addOwn(saved.own);
  state.aiGone = Array.isArray(saved?.aiGone) ? saved.aiGone : [];   // AI clips you removed: they stay away
  // nothing found at all: a clip of your own to start from, halfway through
  if (!state.moments.length && state.bars.length) addOwn([{ time: state.bars[Math.floor(state.bars.length / 2)] }]);
  if (saved?.v === 2) state.moments.forEach((m) => {
    const s = saved.m[mkey(m)]; if (!s) return;
    // saves from before 2026-12-10 (no fade/loud) stored every moment, counted on the old bar grid: an undecided one
    // keeps only its frame, its length follows the Settings default
    if (s.fade === undefined && s.state === "new") { if (s.cropX != null) m.cropX = s.cropX; return; }
    Object.assign(m, s); m.fade = s.fade ?? true; m.loud = s.loud ?? true;
  });
  else if (saved?.m?.length) { // v1 stored by list position, when the list was the drops alone, in time order
    const drops = state.moments.filter((m) => m.type === "drop");
    if (saved.n === drops.length) saved.m.forEach((s, i) => Object.assign(drops[i], s));
  }
  state.orphans = saved?.v === 2 ? orphansOf(saved.m) : {};
  if (st?.review_damaged) showNotice("This set's saved decisions couldn't be read: the file is damaged, so it's kept aside next to the set (review.damaged-….json). "
    + (local ? "What this window remembered is shown." : "The set starts with nothing decided."), "OK", hideNotice);
  if (push) save();
  await checkAi(true);
  watchPeople();
}
// drops and stops take the Settings length unless you've changed that clip; blends keep their whole changeover
function applyDefaultLengths(first = false) {
  const c = state.settings.clips;
  state.moments.forEach((m, i) => {
    const dIn = m.type === "blend" ? m.anaIn : c.before, dOut = m.type === "blend" ? m.anaOut : c.after;
    if (m.anaIn == null) return;
    const was = (x) => x.inBars === m.defIn && x.outBars === m.defOut;
    // undo steps made at the old default length follow too, or undoing a keep would bring the old length back
    if (!first) [...hist.undo, ...hist.redo].filter((h) => h.i === i).flatMap((h) => [h.before, h.after]).filter(was).forEach((x) => { x.inBars = dIn; x.outBars = dOut; });
    if (first || was(m)) { m.inBars = dIn; m.outBars = dOut; }
    m.defIn = dIn; m.defOut = dOut;
  });
}
/* ---------- your own clips: made from scratch on a bar of the set, for what MixClip didn't find ---------- */
// the nearest bar line to a time
function nearBar(t) {
  const b = state.bars; let lo = 0, hi = b.length - 1;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (b[mid] < t) lo = mid + 1; else hi = mid; }
  return lo > 0 && t - b[lo - 1] <= b[lo] - t ? lo - 1 : lo;
}
function bpmAt(bar) {   // the tempo around a bar: the middle one of the bars beside it
  const b = state.bars, d = [];
  for (let i = Math.max(1, bar - 4); i <= Math.min(b.length - 1, bar + 4); i++) d.push(b[i] - b[i - 1]);
  d.sort((x, y) => x - y);
  const bpm = 240 / (d[d.length >> 1] || 240 / 140); return bpm > 30 && bpm < 400 ? bpm : 140;
}
const ownFrame = (t) => `set/own_${Math.round(t * 1000)}.jpg`;
function ownMoment({ time, bpm }) {
  const bar = state.bars.length ? nearBar(time) : null, c = state.settings.clips;
  return { id: state.moments.length, type: "own", time, bpm: bpm > 0 && bpm < 400 ? bpm : bar == null ? 140 : bpmAt(bar), score: null, bar, frame: ownFrame(time),
    cropX: 0.5, state: "new", fade: true, loud: true, inBars: c.before, outBars: c.after, defIn: c.before, defOut: c.after, anaIn: c.before, anaOut: c.after };
}
// the saved ones, checked; a moment's place in state.moments never changes (undo and recordings go by it), so they go last
function addOwn(list) {
  for (const o of Array.isArray(list) ? list.slice(0, 1000) : []) {
    if (typeof o?.time !== "number" || !(o.time >= 0 && o.time < state.peaks.duration)) continue;
    const m = ownMoment(o), was = state.moments.find((x) => x.type === "own" && mkey(x) === mkey(m));
    if (typeof o.ai === "string") Object.assign(was || m, { ai: o.ai, aiRev: o.rev || 0, aiSig: o.sig || "", note: String(o.note || "") });
    if (was) was.gone = false; else state.moments.push(m);
  }
}
/* ---------- clips an AI model made, through MixClip's connector (ai.json in the set's folder) ---------- */
// what an AI clip is made of, as one short code: if it's no longer what the AI sent, you changed it, and yours stays
const AI_FIELDS = ["inBars", "outBars", "cropX", "pan", "fade", "loud", "place", "who", "logo", "voice", "caps"];
function aiSig(m) {
  let h = 5381; const s = JSON.stringify([+m.time.toFixed(2), ...AI_FIELDS.map((f) => m[f] ?? null),
    ...(lookOf(m) === "full" ? [] : [m.look])]);   // only when there is one: clips from before looks keep their code
  for (let i = 0; i < s.length; i++) h = ((h * 33) ^ s.charCodeAt(i)) >>> 0;
  return h.toString(36);
}
const aiYours = (m) => m.gone || m.state !== "new" || aiSig(m) !== m.aiSig;
// puts new and changed AI clips in the list, undecided; returns how many. Nothing is saved by this: your next change saves them too
function takeAi(clips) {
  let n = 0;
  for (const c of Array.isArray(clips) ? clips.slice(0, 500) : []) {
    if (typeof c?.id !== "string" || typeof c.time !== "number" || !(c.time >= 0 && c.time < state.peaks.duration) || state.aiGone.includes(c.id)) continue;
    let m = state.moments.find((x) => x.ai === c.id);
    if (m ? c.rev <= m.aiRev || aiYours(m) : state.moments.some((x) => x.type === "own" && !x.gone && Math.abs(x.time - c.time) < 0.05)) continue;
    if (!m) state.moments.push(m = ownMoment({ time: c.time, bpm: c.bpm }));
    Object.assign(m, { ai: c.id, aiRev: c.rev, note: String(c.note || "").slice(0, 300), inBars: c.inBars, outBars: c.outBars, defIn: c.inBars, defOut: c.outBars, anaIn: null,
      cropX: c.cropX, pan: c.pan || null, followed: !!c.followed, fade: c.fade !== false, loud: c.loud !== false, place: null, who: "", logo: null, voice: null, caps: c.caps || null, look: c.look && lookOf(c) !== "full" ? c.look : null });
    m.aiSig = aiSig(m); n++;
  }
  return n;
}
let aiSeen = "";
async function checkAi(first = false) {
  if (!state.api || state.noSet || document.hidden) return;
  let r; try { r = await api("GET", "/api/ai"); } catch { return; }
  const now = JSON.stringify((Array.isArray(r.clips) ? r.clips : []).map((c) => [c?.id, c?.rev]));
  if (now === aiSeen || r.job !== state.setInfo?.job) return;
  aiSeen = now;
  const n = takeAi(r.clips);
  if (first || !n) return;
  renderAll(); toast(`${n === 1 ? "A clip" : `${n} clips`} from an AI: look for AI PICK in the list`, "info");
}
setInterval(checkAi, 4000);
function startPlacing(on = !state.placing) {
  if (on && !state.bars.length) return toast("This set has no bar lines yet, so a clip can't be placed", "info");
  state.placing = on; $(".timeline").classList.toggle("placing", on); $("#newClipBtn").setAttribute("aria-pressed", String(on));
  $("#newClipText").textContent = on ? "CLICK THE WAVEFORM" : "+ NEW CLIP";
  if (on) toast("Click the waveform where the moment is. Esc to leave it", "info");
}
function placeClip(t) {
  startPlacing(false);
  const bar = nearBar(t), time = +barTime(bar).toFixed(3);
  const at = state.moments.findIndex((m) => shown(m) && (m.bar === bar || Math.abs(m.time - time) < 0.05));
  if (at >= 0) { select(at); return toast(`There's already a clip on that bar: ${label(cur()).toLowerCase()} at ${fmt(cur().time)}`, "info"); }
  const i = state.moments.push({ ...ownMoment({ time }), gone: true }) - 1, before = snap(i);
  Object.assign(state.moments[i], { gone: false, state: "kept" });
  if (state.filter !== "all" && state.filter !== "kept") state.filter = "all";
  save(); record(i, before, `your clip at ${fmt(time)}`); select(i); setMode("adjust"); startPlay(i);
  toast(`Your clip at ${fmt(time)}, kept`, "", undoThis());
}
function moveClip(d) {
  const m = cur(), i = state.sel; if (m.type !== "own" || m.bar == null) return;
  const bar = Math.max(0, Math.min(state.bars.length - 1, m.bar + d)), time = +barTime(bar).toFixed(3);
  if (bar === m.bar) return toast(d < 0 ? "That's where the set starts" : "That's where the set ends", "info");
  if (state.moments.some((x) => x !== m && x.type === "own" && !x.gone && x.bar === bar)) return toast("You already have a clip on that bar", "info");
  const before = snap(i), playing = !!state.playing;
  if (hasMoves(m)) { m.cropX = cropAt(m, m.time); m.pan = null; m.followed = false; toast("The frame's moves belonged to the old place, so it's a still frame again", "info"); }
  Object.assign(m, { bar, time, bpm: bpmAt(bar), frame: ownFrame(time) });
  save(); record(i, before, `your clip moved to ${fmt(time)}`, "move"); select(i, { noScroll: true });
  if (playing && !state.playing) startPlay(i);
}
function removeClip() {
  const m = cur(), i = state.sel; if (m.type !== "own") return;
  if (state.moments.filter((x) => !x.gone).length < 2) return toast("It's the only clip in this set, so it stays. Skip it instead", "info");
  const before = snap(i); m.gone = true; save(); record(i, before, `removed your clip at ${fmt(m.time)}`);
  if (state.mode === "adjust") setMode("focus");
  select(i); toast(`Removed your clip at ${fmt(m.time)}`, "info", undoThis());
}
// a removed clip can't stay selected: the nearest one in time that's there
function standIn(i) {
  const t = state.moments[i].time, near = (f) => state.moments.map((_, j) => j).filter((j) => f(state.moments[j]))
    .sort((a, b) => Math.abs(state.moments[a].time - t) - Math.abs(state.moments[b].time - t))[0];
  return near(shown) ?? near((m) => !m.gone) ?? i;
}

let syncT = 0;
// decisions on moments this set no longer has (it was analysed again, and they moved or went): kept in the file as they are
function orphansOf(m) {
  const have = new Set(state.moments.map(mkey));
  return Object.fromEntries(Object.entries(m || {}).filter(([k, s]) => !have.has(k) && s
    && (["kept", "skipped"].includes(s.state) || s.voice || s.caps || s.who != null || s.logo || s.pan || s.look)));
}
// this browser's copy, out of the way but not lost
function setAside() { const s = localStorage.getItem(STORE_KEY); if (s) localStorage.setItem(`${STORE_KEY}:aside`, s); }
function reviewDoc() {
  return { v: 2, saved: Date.now(), who: state.who || "", ...(state.line ? { line: state.line } : {}),
    own: state.moments.filter((m) => m.type === "own" && !m.gone).map((m) => ({ time: m.time, bpm: m.bpm, ...(m.ai ? { ai: m.ai, rev: m.aiRev, sig: m.aiSig, note: m.note } : {}) })),
    aiGone: [...new Set([...(state.aiGone || []), ...state.moments.filter((m) => m.ai && m.gone).map((m) => m.ai)])].filter((id) => !state.moments.some((m) => m.ai === id && !m.gone)), m: { ...state.orphans, ...Object.fromEntries(state.moments.filter(isTouched).map((m) => [mkey(m),
    { inBars: m.inBars, outBars: m.outBars, cropX: m.cropX, state: m.state, fade: m.fade, loud: m.loud, pan: hasMoves(m) ? m.pan : null, followed: hasMoves(m) && !!m.followed,
      place: m.place ?? null, who: m.who ?? null, logo: m.logo ?? null, voice: m.voice ?? null, caps: m.caps ?? null, look: lookOf(m) === "full" ? null : m.look }])) } };
}
function save() {
  if (state.saveStale) return staleNotice();   // another window saved this set after this one loaded: nothing more from here
  const doc = reviewDoc();
  localStorage.setItem(STORE_KEY, JSON.stringify({ ...doc, base: state.base ?? null }));   // base: what it builds on
  if (!state.api) return;
  pendingDoc = doc;
  clearTimeout(syncT); syncT = setTimeout(flushSave, 300);
}
let pendingDoc = null, inFlight = null;
// one save at a time, the newest last: two on their way together could land the wrong way round.
// Export and leaving a set wait for this: they read the saved file
async function flushSave() {
  clearTimeout(syncT);
  while (inFlight) await inFlight;
  if (!pendingDoc || state.saveStale) return;
  const doc = pendingDoc; pendingDoc = null;
  return (inFlight = sendSave(doc).finally(() => { inFlight = null; }));
}
async function sendSave(doc) {
  const body = { ...doc, job: state.setInfo?.job, base: state.base ?? null };
  state.base = doc.saved;        // this window's own next save builds on this one, even before it lands
  try { await api("PUT", "/api/review", body); } catch (e) {
    if (e.status === 409 && /another window/.test(e.message)) {
      state.saveStale = true; setAside(); localStorage.removeItem(STORE_KEY); staleNotice();
    } else if (e.status === 409) movedNotice();
    else toast("Couldn't save to disk, only in this browser", "info");
  }
}
const staleNotice = () => showNotice("This set was changed in another MixClip window, so nothing more is saved from this one. Reload to carry on with the newest.");
const movedNotice = () => showNotice("MixClip has another set open now, so this page is out of date.");
async function reloadSaved() { await flushSave(); location.reload(); }
// a message that stays until it's dealt with, above everything
function showNotice(text, btn = "RELOAD", fn = () => location.reload()) {
  $("#noticeText").textContent = text; $("#noticeBtn").textContent = btn; $("#noticeBtn").onclick = fn; $("#notice").hidden = false;
}
function hideNotice() { $("#notice").hidden = true; }
// the set was switched from somewhere else (a video dropped on MixClip's icon, another window): follow it
async function checkSet() {
  if (!state.api || $("#setsAdd").disabled) return;   // this window is adding one itself right now
  let r; try { r = await api("GET", "/api/sets"); } catch { return; }
  if (r.current == null || r.current === (state.setInfo?.job || "")) {
    if (!$("#setsSheet").hidden) watchSets();   // the same set: a drive plugged back in, or a set that got ready meanwhile, shows
    return;
  }
  const busy = VC.rec || (!state.noSet && ["#settingsSheet", "#exportSheet", "#capSheet", "#keysheet"].some((s) => !$(s).hidden));
  if (busy) return movedNotice();
  location.reload();
}
addEventListener("focus", checkSet);
// closing the window or leaving within the save delay: send what's waiting anyway (keepalive outlives the page)
addEventListener("pagehide", () => {
  if (setNo > setSaved && state.api) fetch("/api/settings", { method: "PUT", keepalive: true, headers: { "Content-Type": "application/json" },
    body: JSON.stringify(state.settings) }).catch(() => {});
  if (!pendingDoc || !state.api) return;
  clearTimeout(syncT);
  fetch("/api/review", { method: "PUT", keepalive: true, headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...pendingDoc, job: state.setInfo?.job, base: state.base ?? null }) }).catch(() => {});
  pendingDoc = null;
});

/* ---------- timeline ---------- */
/* The three-band waveform: one mirrored bar per pixel,
   as tall as the column's loudness (curved by 1.6), coloured by mixing the low/mid/high colours weighted by how loud
   each band is (squared, mids +3 dB and highs +8 dB), then lifted to full brightness. A kick turns the
   column red even in a full mix. */
// The usual boost (mids +3 dB, highs +8 dB) suits band levels that run low up top; a set's levels are
// already closer together, so the boosts washed every column to white. Measured on a real set: no boost.
const MIX_GAIN_MID = 0, MIX_GAIN_HIGH = 0;
function rgbOf(str) {
  const t = str.trim(); let m = /^#([0-9a-f]{6})$/i.exec(t);
  if (m) return [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16));
  m = /^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/i.exec(t);
  return m ? [+m[1], +m[2], +m[3]] : [200, 200, 200];
}
function mixColour(low, mid, high, cols) {
  const db = (v) => 20 * Math.log10(Math.max(v, 1e-6));
  const v = [db(low), db(mid) + MIX_GAIN_MID, db(high) + MIX_GAIN_HIGH], mx = Math.max(...v);
  const w = v.map((x) => Math.pow(10, (x - mx) / 20) ** 2);
  const o = [0, 0, 0];
  for (let i = 0; i < 3; i++) for (let k = 0; k < 3; k++) o[k] += w[i] * cols[i][k];
  const s = Math.max(0.0001, Math.max(...o) / 255);
  return `rgb(${Math.round(o[0] / s)},${Math.round(o[1] / s)},${Math.round(o[2] / s)})`;
}
function drawWave() {
  const cv = $("#wave"), box = cv.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
  const W = Math.round(box.width * dpr), H = Math.round(box.height * dpr);
  cv.width = W; cv.height = H;
  const g = cv.getContext("2d"), p = state.peaks, n = p.low.length, mid = H / 2;
  const bands = [rgbOf(css("--band-low")), rgbOf(css("--band-mid")), rgbOf(css("--band-high"))];
  const colsData = [];
  let loudest = 0;
  for (let x = 0; x < W; x++) {
    const a = Math.floor((x / W) * n), b = Math.max(a + 1, Math.floor(((x + 1) / W) * n));
    let l = 0, m = 0, h = 0;
    for (let i = a; i < b && i < n; i++) { l = Math.max(l, p.low[i]); m = Math.max(m, p.mid[i]); h = Math.max(h, p.high[i]); }
    const e = Math.sqrt(l * l + m * m + h * h);
    colsData.push([l, m, h, e]);
  }
  // scale to the 98th-percentile column, not the single loudest, so one spike doesn't flatten the whole set
  const sorted = colsData.map((c) => c[3]).sort((a, b) => a - b);
  loudest = sorted[Math.floor(sorted.length * 0.98)] || 1;
  g.clearRect(0, 0, W, H);
  let last = "";
  colsData.forEach(([l, m, h, e], x) => {
    if (!e) return;
    const bh = Math.max(1, Math.min(1, Math.pow(e / loudest, 1.2)) * (H - 10 * dpr));
    const fill = mixColour(l, m, h, bands);
    if (fill !== last) { g.fillStyle = fill; last = fill; }
    g.fillRect(x, mid - bh / 2, 1, bh);
  });
}
function renderSongs() {
  const dur = state.peaks.duration;
  $("#songs").innerHTML = state.songs.map((s) => `<div class="song ${s.title ? "" : "unknown"} ${s.hits === 1 ? "single" : ""}" style="left:${(s.start / dur) * 100}%;width:${((s.end - s.start) / dur) * 100}%" title="${escH(songName(s))} · ${fmt(s.start)}–${fmt(s.end)}${s.key ? ` · ${s.key} (${s.camelot})` : ""}">${escH(s.title || "?")}</div>`).join("");
}
function renderMarkers() {
  const dur = state.peaks.duration;
  $("#markers").innerHTML = state.moments.map((m, i) => !shown(m) ? "" :
    `<div class="mk ${m.state} ${i === state.sel ? "sel" : ""} ${matches(m) || i === state.sel ? "" : "dim"}" data-i="${i}" style="left:${(m.time / dur) * 100}%;--c:var(${TYPE_VAR[m.type]})" title="${label(m).toLowerCase()} ${fmt(m.time)}"></div>`).join("");
  $("#playhead").style.left = `${(cur().time / dur) * 100}%`;
}

/* ---------- rail ---------- */
function thumbStyle(m) { return `background-image:url(${m.frame});background-size:auto 100%;background-position:${cropAt(m, m.time) * 100}% 0`; }
function renderList() {
  $("#list").innerHTML = visible().map((i) => [state.moments[i], i]).map(([m, i]) => `
    <li class="row ${i === state.sel ? "sel" : ""} ${m.state}" data-i="${i}" style="--c:var(${TYPE_VAR[m.type]})">
      <div class="thumb" style="${thumbStyle(m)}"></div>
      <div class="row-main"><span class="row-type">${label(m)}</span>
        <span class="row-sub">${fmt(m.time)}${m.bar != null ? `<span class="rs-bar"> · BAR ${m.bar + 1}</span>` : ""}<span class="rs-bpm"> · ${Math.round(m.bpm)}</span></span>
        ${state.songs.length ? `<span class="row-song">${escH(songAt(m.time)?.title || "Unknown song")}</span>` : ""}</div>
      <span class="state ${m.state}">${m.state === "kept" ? "KEPT" : m.state === "skipped" ? "SKIP" : ""}</span>
    </li>`).join("");
  const sm = state.moments.filter(shown);
  const k = sm.filter((m) => m.state === "kept").length, s = sm.filter((m) => m.state === "skipped").length;
  const counts = { all: sm.length, new: sm.length - k - s, kept: k, skipped: s };
  $$("#filterSeg button").forEach((b) => {
    b.setAttribute("aria-pressed", String(b.dataset.filter === state.filter));
    $("b", b).textContent = counts[b.dataset.filter];
  });
  $("#tally").innerHTML = `<button type="button" data-filter="kept"><b>${k}</b> KEPT</button> · <button type="button" data-filter="skipped">${s} SKIPPED</button> · <button type="button" data-filter="new">${counts.new} TO GO</button>`;
}

/* ---------- focus ---------- */
function renderFocus() {
  const m = cur();
  const img = $("#focusImg");
  img.style.cssText = `background-image:url(${m.frame});background-position:${cropAt(m, m.time) * 100}% 0`;
  if (V.focus) V.focus.style.objectPosition = `${posNow(m) * 100}% 50%`;
  $("#focusVert").style.setProperty("--c", `var(${TYPE_VAR[m.type]})`);
  $("#focusType").textContent = label(m);
  $("#factWhat").textContent = whatHappened(m);
  $("#focusTime").textContent = `at ${fmt(m.time)}`;
  paintClock(m);
  $("#focusBars").innerHTML = Array.from({ length: m.inBars + m.outBars }, (_, i) => `<i class="${i === m.inBars ? "drop" : ""}"></i>`).join("");
  $("#factLen").textContent = clock(clipLen(m));
  $("#factBars").textContent = `${m.inBars} in + ${m.outBars} out`;
  $("#factFrame").textContent = movesText(m);
  $("#factBpm").textContent = `${m.bpm.toFixed(1)} BPM`;
  $("#factScore").textContent = m.score == null ? "—" : m.score.toFixed(2);
  $("#factCrowd").textContent = m.type === "own" ? "—" : m.crowd == null ? "not scanned" : m.crowd >= 1 ? `hands up (${m.crowd} at once at most)` : m.crowd > 0 ? "a hand or two" : "no hands up seen";
  const sg = songAt(m.time);
  $("#factSong").textContent = state.songs.length ? songName(sg) + (sg && sg.hits === 1 ? " (heard once, check it)" : "") : "—";
  $("#factKey").textContent = sg && sg.key ? `${sg.key} · ${sg.camelot} (guess)` : "—";
  const off = state.settings.export.fade_beats === 0;
  $("#optFade").checked = m.fade && !off; $("#optFade").disabled = off;
  $("#optFadeLabel").textContent = `Fade in and out · ${fadeText()}`;
  $("#optLoud").checked = m.loud && state.settings.export.loudness; $("#optLoud").disabled = !state.settings.export.loudness;
  $("#keepBtn").setAttribute("aria-pressed", String(m.state === "kept"));
  $("#skipBtn").setAttribute("aria-pressed", String(m.state === "skipped"));
  $("#keepBtn").innerHTML = `${m.state === "kept" ? "KEPT ✓" : "KEEP"} <kbd>K</kbd>`;
  $("#skipBtn").innerHTML = `${m.state === "skipped" ? "SKIPPED" : "SKIP"} <kbd>S</kbd>`;
  $("#undecideBtn").hidden = m.state === "new";
  paintLook(); paintVoice(); paintCaps(); paintFocusPicture();
}

// big screens zoom the whole screen (style.css): mouse positions come in screen pixels, sizes and places in page pixels
function screenZoom() { const v = $("#focusVert"); return v.offsetWidth ? v.getBoundingClientRect().width / v.offsetWidth : 1; }

/* ---------- the look: how the picture fills the frame (looks.py works it out the same way, export.py draws it) ---------- */
const LOOKS = ["full", "whole", "wide", "whole-black", "wide-black"];
const lookOf = (m) => (LOOKS.includes(m.look) ? m.look : "full");   // none, or one this MixClip doesn't know: full screen
const lookName = (m) => { const [a, b] = lookOf(m).split("-"); return { full: "full screen", whole: "whole picture", wide: "wider picture" }[a] + (a === "full" ? "" : b ? " over black" : " over blur"); };
const lookKey = (shape, black) => (shape === "full" ? null : black ? `${shape}-black` : shape);
const evenUp = (x) => 2 * Math.floor(x / 2 + 0.5);
// where the picture in front goes, in 1080x1920 units: [x, y, w, h], or null when it fills the frame
function frontBox(m, ar = state.ar || 16 / 9) {
  const look = lookOf(m); if (look === "full") return null;
  if (look.startsWith("wide")) return [0, 270, 1080, 980];
  const s = Math.min(1080 / ar, 980), w = Math.min(1080, evenUp(s * ar)), h = Math.min(980, evenUp(s));
  return [evenUp((1080 - w) / 2), Math.min(Math.max(270, evenUp(824 - h / 2)), 1250 - h), w, h];
}
const wordsBottom = ([, y, , h]) => (y - 306 >= 130 ? y - 36 : Math.min(1215, y + h - 35));
// the piece of a W x H video the wider picture shows, and a 9:16 position as the wider one with the same middle
const wideBox = (W, H) => (H * 1080 > W * 980 ? [W, (W * 980) / 1080] : [(H * 1080) / 980, H]);
function wider(x, W, H) {
  const n = cropBox(W, H)[0], w = wideBox(W, H)[0], room = W - w;
  return room < 1 ? 0.5 : Math.min(1, Math.max(0, (x * (W - n) + (n - w) / 2) / room));
}
const wideAt = (m, t, W, H) => (hasMoves(m) ? panAt(m.pan.map(([kt, x]) => [kt, wider(x, W, H)]), t) : wider(m.cropX, W, H));
// draws the clip's picture at time t the way the export will, from the video or a still of it
const blurCv = {};
function drawLook(cv, src, W, H, m, t) {
  const box = frontBox(m, W / H), g = cv.getContext("2d"), k = cv.width / 1080, [sw, sh] = cropBox(W, H);
  const cut = (to, x, y, w, h) => to.drawImage(src, cropAt(m, t) * (W - sw), (H - sh) / 2, sw, sh, x, y, w, h);
  if (!box) return cut(g, 0, 0, cv.width, cv.height);
  if (lookOf(m).endsWith("-black")) { g.fillStyle = "#000"; g.fillRect(0, 0, cv.width, cv.height); }
  else {   // blurred at 270x480 like the export, with room around it so the edges don't fade out
    const P = 30;
    for (const n of ["a", "b"]) if (!blurCv[n]) { blurCv[n] = document.createElement("canvas"); blurCv[n].width = 270 + 2 * P; blurCv[n].height = 480 + 2 * P; }
    const a = blurCv.a.getContext("2d"), b = blurCv.b.getContext("2d");
    cut(a, 0, 0, 270 + 2 * P, 480 + 2 * P); cut(a, P, P, 270, 480);
    b.filter = "blur(9px)"; b.drawImage(blurCv.a, 0, 0); b.filter = "none";
    g.drawImage(blurCv.b, P, P, 270, 480, 0, 0, cv.width, cv.height);
    g.fillStyle = "rgba(0,0,0,.4)"; g.fillRect(0, 0, cv.width, cv.height);
  }
  const to = box.map((v) => v * k);
  if (lookOf(m).startsWith("wide")) { const [w, h] = wideBox(W, H); g.drawImage(src, wideAt(m, t, W, H) * (W - w), (H - h) / 2, w, h, ...to); }
  else g.drawImage(src, 0, 0, W, H, ...to);
}
const stills = {};
function still(url, then) {   // a clip's cover picture, for when the video isn't there yet
  const im = (stills[url] ??= Object.assign(document.createElement("img"), { src: url }));
  if (im.naturalWidth) return im;
  im.addEventListener("load", then, { once: true }); return null;
}
function paintPicture(cv, m, v, t, again) {
  const on = lookOf(m) !== "full"; cv.hidden = !on; if (!on) return;
  const dpr = Math.min(2, devicePixelRatio || 1), w = Math.round(cv.clientWidth * dpr), h = Math.round(cv.clientHeight * dpr);
  if (!w || !h) return;
  const src = v && !state.noVideo && v.readyState >= 2 && v.videoWidth ? v : still(m.frame, again); if (!src) return;
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  drawLook(cv, src, src.videoWidth || src.naturalWidth, src.videoHeight || src.naturalHeight, m, src === v ? t : m.time);
}
const paintFocusPicture = () => { if (state.mode === "focus" && state.moments.length) paintPicture($("#focusCanvas"), cur(), V.focus, V.focus?.currentTime, paintFocusPicture); };
function paintTile(tile, v = null) {
  const m = state.moments[+tile.dataset.i], cv = $(".tile-look", tile);
  if (m && cv) paintPicture(cv, m, v, v?.currentTime, () => tile.isConnected && paintTile(tile));
}
function paintLookCard() {
  const m = cur(), [shape, black] = lookOf(m).split("-");
  $$("#lookShape button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === shape)));
  $$("#lookBack button").forEach((b) => { b.setAttribute("aria-pressed", String(shape !== "full" && b.dataset.v === (black || "blur"))); b.disabled = shape === "full"; });
  $("#lookAll").disabled = shape === "full" && !kept().some((k) => lookOf(k) !== "full");
  $("#pictureNote").textContent = { full: "The vertical cut fills the frame.", whole: "The whole picture, nothing cut off. The words go above it.",
    wide: "A wider piece of the picture. It follows the frame you set in Adjust, and the words go low on it." }[shape];
}
// an AI's words sit in a place that suits full screen: with no place picked by hand, they follow the look
function giveLook(m, look) {
  m.look = look;
  const p = m.ai && m.caps ? m.caps.place : undefined;
  if (look && p && p[0] === 0.5 && p[1] === 0.6) m.caps = { ...m.caps, place: null };
  else if (!look && p === null) m.caps = { ...m.caps, place: [0.5, 0.6] };
}
function setClipLook(shape, black) {
  const m = cur(), look = lookKey(shape, black), before = snap(state.sel);
  if ((look || "full") === lookOf(m)) return;
  giveLook(m, look); save(); record(state.sel, before, `${lookName(m)} at ${fmt(m.time)}`); renderAll();
}
function lookOnAll() {   // this clip's look on every kept clip, each its own undo step
  const look = lookOf(cur()) === "full" ? null : cur().look, ks = kept().filter((k) => k !== cur() && lookOf(k) !== lookOf(cur()));
  if (!ks.length) return toast("Every kept clip already has this", "info");
  ks.forEach((k) => { const i = state.moments.indexOf(k), before = snap(i); giveLook(k, look); record(i, before, `${lookName(k)} at ${fmt(k.time)}`); });
  save(); renderAll();
  toast(`${lookName(cur())[0].toUpperCase()}${lookName(cur()).slice(1)} on ${ks.length} more kept clip${ks.length === 1 ? "" : "s"}`, "info");
}
function wireLookCard() {
  const pick = (id, fn) => $(id).addEventListener("click", (e) => { const b = e.target.closest("button[data-v]"); if (b && !b.disabled) { fn(b.dataset.v); b.blur(); } });
  pick("#lookShape", (v) => setClipLook(v, lookOf(cur()).endsWith("-black")));
  pick("#lookBack", (v) => setClipLook(lookOf(cur()).split("-")[0], v === "black"));
  $("#lookAll").onclick = () => { lookOnAll(); $("#lookAll").blur(); };
}

/* ---------- what goes on top, on the vertical frame: the same layout brand.py draws (1080x1920 units) ---------- */
const LOOK_STORE = "mixclip-look", even = (x) => Math.max(2, 2 * Math.round(x / 2));
const CLEAR = { Instagram: [0, 210, 1080 - 84, 1920 - 310], TikTok: [60, 108, 1080 - 120, 1920 - 320] };   // x0 y0 x1 y1
const LINE_DEFAULT = { font: "russo", color: "#F4EAE0", back: "box", backColor: "#07060A", backOpacity: 0.88, align: "center" };
const lineOf = (m) => (m.who != null ? m.who : state.who || "").trim().slice(0, 80);   // brand.MAX_WORDS
const lineLook = () => withFont({ ...LINE_DEFAULT, ...(state.line || {}) });
const logoItem = (id) => (id ? (state.logos || []).find((l) => l.id === id) || null : null);
// each clip picks its own logo, none to start; one no longer on the shelf means none, as in export
const logoIdOf = (m) => (m.logo && logoItem(m.logo) ? m.logo : "");
const logoOf = (m) => logoItem(logoIdOf(m));
// what export puts on top of this clip (brand.needs_copy); with nothing, a raw copy would be the same file twice
function onTop(m) {
  return [logoOf(m) && "logo", lineOf(m) && "words", m.voice && m.voice.at < clipLen(m) && "voice", m.caps?.lines?.length && "captions"].filter(Boolean);
}
function brandLayout(m) {
  const ex = state.settings.export, k = { s: 0.75, m: 1, l: 1.3 }[ex.brand_size] || 1;
  const item = logoOf(m), logo = !!item, who = lineOf(m), look = lineLook();
  const aspect = item && item.w > 0 && item.h > 0 ? item.w / item.h : 899 / 643;
  const logoW = even(Math.min(300, 215 * aspect) * k), logoH = logo ? Math.round(logoW / aspect) : 0, gap = logo ? Math.round(32 * k) : 0;
  const cw = look.font === "nippo" ? 0.6 : (VC.byKey?.[look.font]?.wide || 0.6);
  const box = frontBox(m), bw = Math.max(2, Math.round(14 * k)), room = box ? 950 - 2 * bw : 1080 - 128;
  const size = who ? Math.max(12 * k, Math.min(40 * k, room / (cw * who.length))) : 0;   // long lines shrink to fit, as brand.py
  const lineH = who ? Math.round(size * 1.2) + 2 * bw : 0;
  const blockH = who ? logoH + gap + lineH : logoH;
  const corner = ["tl", "tr", "bl", "br"].includes(ex.brand_corner) ? ex.brand_corner : "tl";
  let right = !m.place && corner[1] === "r" ? 64 : 0, mid = false, x0 = 64, y0 = corner[0] === "b" ? 1920 - 320 - blockH : 120;
  if (m.place) { x0 = Math.round(m.place[0] * 1080); y0 = Math.round(m.place[1] * 1920); }
  else if (box) {   // brand.py _look_place: words alone where the look has its line, a logo in that corner of the picture
    const [x, y, w, h] = box, over = who && look.back === "box" ? bw : 0, tall = who ? blockH - 2 * bw + over : logoH;
    const spot = wordsBottom(box), onPic = spot > y, caps = !!m.caps?.lines?.length && !m.caps.place;
    if (!logo) { mid = true; right = 0; y0 = caps ? (onPic ? y : y + h) + 36 + over : spot - tall; }
    else {
      const left = Math.max(65, x + 36) + over;
      if (right) right = 1080 - (Math.min(1015, x + w - 36) - over);
      x0 = left; y0 = corner[0] === "b" && !(caps && onPic) ? Math.min(1250, y + h) - 36 - tall : y + 36;
    }
  }
  return { logo, item, who, look, logoW, logoH, gap, size, bw, x0, y0, right, mid, room: box ? room : 0 };
}
// the logo and words as drawn, in 1080 units: their place and size, and how far in from the frame's edges the block
// may go so the words' box stays on it (brand.layout's left, right, above and below)
function blockNow(L) {
  const v = $("#focusVert"), z = screenZoom(), u = z * v.clientWidth / 1080, f = v.getBoundingClientRect(), r = $("#bBlock").getBoundingClientRect();
  const w = r.width / u, h = r.height / u, over = L.who && L.look.back === "box" ? L.bw : 0;
  const room = over ? w - ($("#bLine").getBoundingClientRect().width / u - 2 * L.bw) : 0, before = { left: 0, right: room }[L.look.align] ?? room / 2;
  const left = Math.max(0, over - before), right = Math.max(0, over - (room - before));
  return { x: (r.left - f.left - v.clientLeft * z) / u, y: (r.top - f.top - v.clientTop * z) / u, w, h, u, left, right,
    minX: left, maxX: 1080 - right - w, minY: L.logo ? 0 : over, maxY: 1920 - h };
}
function paintLook() {
  if (!state.moments?.length) return;
  const m = cur(), L = brandLayout(m), on = !!state.look.brand;
  $("#optBrand").checked = on; $("#optSafe").checked = !!state.look.safe;
  $("#safeOv").hidden = !state.look.safe;
  const ov = $("#brandOv"), blk = $("#bBlock"), sc = $("#focusVert").clientWidth / 1080;
  ov.hidden = !on || (!L.logo && !L.who);
  const img = $("#bLogo"), src = L.item ? `/logos/${L.item.id}.png` : "";
  img.hidden = !L.logo;
  if (src && img.getAttribute("src") !== src) img.setAttribute("src", src);
  Object.assign(img.style, { width: `${L.logoW * sc}px`, marginBottom: `${L.gap * sc}px` });
  const line = $("#bLine"), lk = L.look, back = rgba(lk.backColor, lk.backOpacity), d = Math.max(2, Math.round(L.size * 0.08)) * sc;
  line.textContent = L.who;
  Object.assign(line.style, { fontFamily: `"cap-${lk.font}", var(--font-sans)`, color: lk.color, fontSize: `${L.size * sc}px`,
    padding: `${L.bw * sc}px`, marginTop: `${-L.bw * sc}px`,
    marginLeft: `${-L.bw * sc}px`, marginRight: `${-L.bw * sc}px`,   // the block is as wide as the words, not their box
    background: lk.back === "box" ? back : "transparent",
    webkitTextStroke: lk.back === "outline" ? `${2 * Math.max(2, Math.round(L.size * 0.09)) * sc}px ${back}` : "0",
    textShadow: lk.back === "shadow" ? `${d}px ${d}px 0 ${back}` : "none" });
  if (L.room && L.who && !ov.hidden) {   // wider than its letters' average: exactly to the edges, as brand.py
    const wide = line.getBoundingClientRect().width / screenZoom() / sc - 2 * L.bw;
    if (wide > L.room) line.style.fontSize = `${L.size * sc * L.room / wide}px`;
  }
  blk.dataset.align = lk.align;
  if (!blk.classList.contains("drag")) {
    blk.style.top = `${L.y0 * sc}px`;
    if (L.right) { blk.style.left = ""; blk.style.right = `${L.right * sc}px`; } else { blk.style.right = ""; blk.style.left = `${L.x0 * sc}px`; }
    if (L.mid && !ov.hidden) blk.style.left = `${(540 - blockNow(L).w / 2) * sc}px`;
    if (m.place && !ov.hidden) {   // as brand.py does: a place off the frame is pulled back in
      const b = blockNow(L);
      blk.style.left = `${Math.max(b.minX, Math.min(L.x0, b.maxX)) * sc}px`; blk.style.top = `${Math.max(b.minY, Math.min(L.y0, b.maxY)) * sc}px`;
    }
  }
  paintClipLogo(m);
  const inp = $("#clipWho");
  if (document.activeElement !== inp) inp.value = m.who || "";
  inp.placeholder = m.who === "" ? "no words on this clip" : state.who ? `${state.who} (the set's line)` : "the set has no line yet: type this clip's";
  $("#clipWhoSet").disabled = m.who == null; $("#clipWhoNone").disabled = m.who === "";
  $("#clipPlace").hidden = !m.place; $("#clipPlace").textContent = lookOf(m) === "full" ? "BACK TO THE CORNER" : "BACK TO ITS PLACE";
  paintLookCard();
  paintLineStyle();
  const notes = [];
  if (m.logo && !logoItem(m.logo)) notes.push("This clip's logo is no longer on the shelf, so none goes on.");
  if (/\p{Extended_Pictographic}/u.test(lineOf(m))) notes.push("Emoji don't show on the exported clip: the words' fonts have none.");
  if (on && !ov.hidden && state.look.safe) {
    const n = blockNow(L), b = [n.x - n.left, n.y - n.minY, n.x + n.w + n.right, n.y + n.h];
    const under = Object.entries(CLEAR).filter(([, c]) => b[0] < c[0] || b[1] < c[1] || b[2] > c[2] || b[3] > c[3]).map(([n]) => n);
    notes.push(under.length ? `Partly under ${under.join(" and ")}'s buttons or labels: drag it in.` : "Clear of both apps' buttons and labels.");
  }
  if (on && !ov.hidden) notes.push(m.place ? "Moved on this clip." : "Drag it on the frame to move it on this clip.");
  $("#lookNote").textContent = notes.join(" ");
  const top = onTop(m);
  $("#topNote").textContent = (top.length ? `On this clip's export: ${top.join(", ").replace(/, ([^,]*)$/, " and $1")}.`
    : "Nothing on top yet: this clip exports as it is.")
    + (m.voice && m.voice.at >= clipLen(m) ? " The voice starts after this clip ends, so it's left out: move it, or make the clip longer." : "");
}
function paintClipLogo(m) {
  const sel = $("#clipLogo");
  const opts = [["none", (state.logos || []).length ? "No logo" : "No logo (add logos in Settings)"], ...(state.logos || []).map((l) => [`id:${l.id}`, l.name])];
  const html = opts.map(([v, t]) => `<option value="${v}">${escH(t)}</option>`).join("");
  if (sel.dataset.html !== html) { sel.innerHTML = html; sel.dataset.html = html; }
  sel.value = logoIdOf(m) ? `id:${m.logo}` : "none";
  $("#clipLogoAll").disabled = !logoIdOf(m) && !kept().some((k) => logoIdOf(k));
}
function paintLineStyle() {
  const lk = lineLook(), font = $("#lineFont");
  if (!font.options.length && VC.fonts?.length) font.innerHTML = VC.fonts.map((f) => `<option value="${f.key}">${escH(f.label)}</option>`).join("");
  font.value = lk.font;
  $$("#lineBack button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.back)));
  $$("#lineAlign button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.align)));
  if (document.activeElement !== $("#lineColor")) $("#lineColor").value = lk.color.toLowerCase();
  if (document.activeElement !== $("#lineBackColor")) $("#lineBackColor").value = lk.backColor.toLowerCase();
  $("#lineOp").value = Math.round(lk.backOpacity * 100);
  $("#lineBackColor").disabled = $("#lineOp").disabled = lk.back === "none";
}
function setLineStyle(patch) {
  state.line = { ...lineLook(), ...patch }; save(); paintLook();
}
function setLook(k, v) { state.look[k] = v; localStorage.setItem(LOOK_STORE, JSON.stringify(state.look)); paintLook(); }
function setClipWords(who, label) {
  const m = cur(), before = snap(state.sel);
  m.who = who; if (who) state.look.brand = true;   // what you just typed shows
  save(); record(state.sel, before, `${label} at ${fmt(m.time)}`); setLook("brand", !!state.look.brand); renderList();
}
function wireLook() {
  try { state.look = JSON.parse(localStorage.getItem(LOOK_STORE) || "{}") || {}; } catch { state.look = {}; }
  $("#optBrand").addEventListener("change", (e) => setLook("brand", e.target.checked));
  $("#optSafe").addEventListener("change", (e) => setLook("safe", e.target.checked));
  const inp = $("#clipWho");
  const commit = () => { const v = inp.value.trim().slice(0, 120), m = cur(); const next = v ? v : m.who === "" ? "" : null;
    if (next !== m.who) setClipWords(next, next ? "words changed" : "words back to the set's line"); inp.blur(); };
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") commit(); if (e.key === "Escape") { inp.value = cur().who || ""; inp.blur(); } });
  inp.addEventListener("change", commit);
  $("#clipWhoSet").onclick = () => setClipWords(null, "words back to the set's line");
  $("#clipWhoNone").onclick = () => setClipWords("", "words taken off");
  $("#clipPlace").onclick = () => { const m = cur(), before = snap(state.sel); m.place = null; save(); record(state.sel, before, `logo back in the corner at ${fmt(m.time)}`); paintLook(); };
  $("#clipLogo").addEventListener("change", (e) => {
    const v = e.target.value, m = cur(), before = snap(state.sel);
    m.logo = v === "none" ? null : v.slice(3);
    if (m.logo) setLook("brand", true);   // what you just picked shows
    save(); record(state.sel, before, `${m.logo ? "logo changed" : "logo taken off"} at ${fmt(m.time)}`); paintLook(); renderList();
  });
  $("#clipLogoAll").onclick = () => {   // this clip's logo (or none) on every kept clip, each its own undo step
    const id = logoIdOf(cur()) || null, ks = kept().filter((k) => k !== cur() && (logoIdOf(k) || null) !== id);
    if (!ks.length) return toast("Every kept clip already has this", "info");
    ks.forEach((k) => { const i = state.moments.indexOf(k), before = snap(i); k.logo = id; record(i, before, `logo ${id ? "changed" : "taken off"} at ${fmt(k.time)}`); });
    save(); paintLook(); renderList();
    toast(`${id ? logoItem(id).name : "No logo"} on ${ks.length} more kept clip${ks.length === 1 ? "" : "s"}`, "info");
  };
  $("#lineFont").addEventListener("change", (e) => setLineStyle({ font: e.target.value }));
  $("#lineBack").addEventListener("click", (e) => { const b = e.target.closest("button[data-v]"); if (b) { setLineStyle({ back: b.dataset.v }); b.blur(); } });
  $("#lineAlign").addEventListener("click", (e) => { const b = e.target.closest("button[data-v]"); if (b) { setLineStyle({ align: b.dataset.v }); b.blur(); } });
  $("#lineColor").addEventListener("input", (e) => setLineStyle({ color: e.target.value.toUpperCase() }));
  $("#lineBackColor").addEventListener("input", (e) => setLineStyle({ backColor: e.target.value.toUpperCase() }));
  $("#lineOp").addEventListener("input", (e) => setLineStyle({ backOpacity: +(e.target.value / 100).toFixed(2) }));
  const blk = $("#bBlock"); let drag = null;
  blk.addEventListener("click", (e) => e.stopPropagation());   // a drag never starts or stops the clip
  blk.addEventListener("pointerdown", (e) => {
    e.stopPropagation(); e.preventDefault(); blk.setPointerCapture(e.pointerId);
    // the mouse and the boxes are measured on screen; the block is placed in page pixels (they differ on big screens)
    drag = { sx: e.clientX, sy: e.clientY, ...blockNow(brandLayout(cur())), sc: $("#focusVert").clientWidth / 1080, moved: false };
    blk.classList.add("drag");
  });
  blk.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = (e.clientX - drag.sx) / drag.u, dy = (e.clientY - drag.sy) / drag.u;
    if (Math.abs(dx) + Math.abs(dy) > 2) drag.moved = true;
    drag.nx = Math.max(drag.minX, Math.min(drag.maxX, drag.x + dx)); drag.ny = Math.max(drag.minY, Math.min(drag.maxY, drag.y + dy));
    blk.style.right = ""; blk.style.left = `${drag.nx * drag.sc}px`; blk.style.top = `${drag.ny * drag.sc}px`;
  });
  const end = () => {
    if (!drag) return;
    blk.classList.remove("drag");
    if (drag.moved) {
      const m = cur(), before = snap(state.sel);
      // the place is where the logo and the words together start (the words' box reaches a little past it)
      m.place = [+(drag.nx / 1080).toFixed(4), +(drag.ny / 1920).toFixed(4)];
      save(); record(state.sel, before, `logo moved at ${fmt(m.time)}`);
    }
    drag = null; paintLook();
  };
  blk.addEventListener("pointerup", end); blk.addEventListener("pointercancel", end);
}

/* ---------- adjust ---------- */
function renderAdjust() {
  const m = cur();
  $("#landImg").style.backgroundImage = `url(${m.frame})`;
  $("#adjImg").style.cssText = `background-image:url(${m.frame});background-position:${cropAt(m, m.time) * 100}% 0`;
  placeCrop(); setSlider(posNow(m), true); paintMoves();
  $("#adjBars").innerHTML = Array.from({ length: m.inBars + m.outBars }, (_, i) => `<i class="${i === m.inBars ? "drop" : ""}"></i>`).join("");
  $("#adjVert").style.setProperty("--c", `var(${TYPE_VAR[m.type]})`);
  const lo = -(m.inBars + 4), hi = m.outBars + 4, cells = [];
  for (let b = lo; b < hi; b++) {
    const inside = b >= -m.inBars && b < m.outBars;
    const cls = ["cell", inside ? "in" : "", b === 0 ? "moment" : "", b === -m.inBars ? "edge edge-in" : "", b === m.outBars - 1 ? "edge edge-out" : ""].join(" ");
    const tag = b === 0 ? (m.type === "own" ? "PICK" : label(m)) : b % 4 === 0 ? (b > 0 ? `+${b}` : `${b}`) : "";
    const k = inside ? b + m.inBars : "";
    cells.push(`<div class="${cls}" data-k="${k}" style="--c:var(${TYPE_VAR[m.type]})">${tag}</div>`);
  }
  $("#ruler").innerHTML = cells.join("");
  $("#ownTools").hidden = m.type !== "own";
  $("#adjLen").textContent = `${m.inBars}+${m.outBars} bars · ${clock(clipLen(m))}`;
  paintClock(m);
}
// the 9:16 frame on a picture W x H: as high as it, or as wide when the picture is narrower than 9:16 (export.py crop_window)
const cropBox = (W, H) => (H * 9 > W * 16 ? [W, (W * 16) / 9] : [(H * 9) / 16, H]);
function placeCrop() {
  const land = $("#land"), crop = $("#crop"), W = land.clientWidth, H = land.clientHeight, [bw, bh] = cropBox(W, H);
  crop.style.left = `${posNow(cur()) * (W - bw)}px`;
  crop.style.top = crop.style.bottom = `${(H - bh) / 2}px`;
  const m = cur(), shape = lookOf(m).split("-")[0], win = $("#cropWide"), [ww, wh] = shape === "wide" ? wideBox(W, H) : [W, H];
  win.hidden = shape === "full";   // what shows in front, when that's more than the vertical frame
  Object.assign(win.style, { width: `${ww}px`, height: `${wh}px`, top: `${(H - wh) / 2}px`, left: `${shape === "wide" ? wideAt(m, viewTime(m), W, H) * (W - ww) : 0}px` });
  crop.classList.toggle("behind", shape !== "full");
}
// with moves, a new position is a keyframe at the playhead; without, it is the clip's one still frame
function setCropX(x) {
  const m = cur(); x = Math.min(1, Math.max(0, x));
  if (hasMoves(m)) m.pan = upsertMove(m.pan, viewTime(m), x); else m.cropX = x;
  placeCrop(); paintMoves();
  $("#adjImg").style.backgroundPosition = `${x * 100}% 0`;
  if (V.focus) V.focus.style.objectPosition = `${x * 100}% 50%`;
  $("#frameVal").textContent = `${Math.round(x * 100)}%`;
}

/* ---------- moves: the frame travelling during a clip (keyframes in set time, eased like an editor's) ---------- */
const MOVE_SNAP = 0.25; // seconds: a keyframe this close to the playhead is the one being edited
const hasMoves = (m) => Array.isArray(m.pan) && m.pan.length > 1;
function panAt(pts, t) {
  if (t <= pts[0][0]) return pts[0][1];
  for (let i = 0; i < pts.length - 1; i++) {
    const [t0, x0] = pts[i], [t1, x1] = pts[i + 1];
    if (t < t1) { const u = (t - t0) / (t1 - t0); return x0 + (x1 - x0) * u * u * (3 - 2 * u); } // smoothstep, as the export
  }
  return pts[pts.length - 1][1];
}
const cropAt = (m, t) => (hasMoves(m) ? panAt(m.pan, t) : m.cropX);
// the time the views show: the playhead while it's inside the clip, otherwise the moment itself
function viewTime(m) {
  const v = V[state.mode === "adjust" ? "adjust" : "focus"];
  return v && !state.noVideo && v.readyState >= 1 && v.currentTime >= clipStart(m) - 0.05 && v.currentTime <= clipEnd(m) + 0.05 ? v.currentTime : m.time;
}
const posNow = (m) => cropAt(m, viewTime(m));
function upsertMove(pan, t, x) {
  t = +t.toFixed(3); x = +x.toFixed(4);
  const i = pan.findIndex((p) => Math.abs(p[0] - t) < MOVE_SNAP);
  const out = pan.map((p) => [...p]);
  if (i >= 0) out[i][1] = x; else out.push([t, x]);
  return out.sort((a, b) => a[0] - b[0]);
}
const movesIn = (m) => (hasMoves(m) ? m.pan.filter(([t]) => t >= clipStart(m) - 0.01 && t <= clipEnd(m) + 0.01) : []);
function movesText(m) {
  if (!hasMoves(m)) return `still · ${Math.round(m.cropX * 100)}%`;
  const n = movesIn(m).length;
  return `moves · ${n} keyframe${n === 1 ? "" : "s"}${m.followed ? " (follows the DJ)" : ""}`;
}
function paintMoves(t = null) {
  const m = cur(), s = clipStart(m), len = clipEnd(m) - s, now = t ?? viewTime(m);
  const kfs = movesIn(m);
  $("#movesTrack").innerHTML = kfs.map(([kt]) => `<i class="kf${Math.abs(kt - now) < MOVE_SNAP ? " on" : ""}" data-t="${kt}" style="left:${((kt - s) / len) * 100}%"></i>`).join("")
    + `<i class="moves-head" id="movesHead" style="left:${Math.min(100, Math.max(0, ((now - s) / len) * 100))}%"></i>`;
  $("#movesSay").textContent = movesText(m);
  $("#moveDelBtn").disabled = !kfs.some(([kt]) => Math.abs(kt - now) < MOVE_SNAP);
  $("#moveClearBtn").disabled = !hasMoves(m);
}
function changeMoves(label, fn) {
  const m = cur(), before = snap(state.sel);
  fn(m);
  if (Array.isArray(m.pan) && m.pan.length < 2) { if (m.pan.length) m.cropX = m.pan[0][1]; m.pan = null; }
  save(); placeCrop(); setSlider(posNow(m), true); paintMoves(); renderFocus(); renderList();
  record(state.sel, before, `${label} at ${fmt(m.time)}`);
}
function addMove() {
  changeMoves("a move", (m) => {
    const t = viewTime(m), x = posNow(m);
    const pan = hasMoves(m) ? m.pan : [[+clipStart(m).toFixed(3), m.cropX]];
    m.pan = upsertMove(pan, Math.abs(t - clipStart(m)) < MOVE_SNAP ? clipStart(m) + 2 * barSec(m) : t, x);
    m.followed = false;
  });
  toast("Move added at the playhead: drag the frame to where it should be then", "info");
}
function deleteMove() {
  const m = cur(), t = viewTime(m);
  if (!hasMoves(m) || !m.pan.some(([kt]) => Math.abs(kt - t) < MOVE_SNAP)) return toast("Put the playhead on a diamond to delete that move", "info");
  changeMoves("a move deleted", (m) => { m.pan = m.pan.filter(([kt]) => Math.abs(kt - t) >= MOVE_SNAP); });
}
function stillFrame() {
  if (!hasMoves(cur())) return;
  changeMoves("still frame", (m) => { m.cropX = +cropAt(m, clipStart(m)).toFixed(4); m.pan = null; m.followed = false; });
}
async function followDj() {
  if (!state.api) return toast("Needs MixClip running: open it from its icon", "info");
  const m = cur(), i = state.sel;
  $("#followBtn").disabled = true;
  try {
    const r = await api("POST", "/api/follow", { start: +clipStart(m).toFixed(3), end: +clipEnd(m).toFixed(3), job: state.setInfo?.job });
    if (state.sel !== i) return;
    if (!r.pan.length) return toast(r.why ? r.why[0].toUpperCase() + r.why.slice(1) : "Nobody to follow here", "info");
    changeMoves("follow the DJ", (m) => { m.pan = r.pan; m.followed = r.pan.length > 1; });
    toast(r.pan.length > 1 ? `Following the DJ: ${r.pan.length} keyframes. Play it to check, drag to fix any` : "The DJ barely moves here: one still frame on them", "info");
  } catch (e) {
    toast(e.status === 409 ? e.message[0].toUpperCase() + e.message.slice(1) : "Couldn't follow the DJ", "info");
  } finally { $("#followBtn").disabled = false; }
}
// how many bars the set has before the moment, and after it
const barsBefore = (m) => (onGrid(m) ? m.bar : Math.floor(m.time / barSec(m) + 1e-6));
function barsAfter(m) {
  const end = state.peaks.duration - 0.05;
  if (!onGrid(m)) return Math.max(1, Math.floor((end - m.time) / barSec(m)));
  let k = 1; while (k < 2000 && barTime(m.bar + k) < end) k++;
  return k;
}
function nudge(which, d) {
  const m = cur(), before = snap(state.sel), f = which === "in" ? "inBars" : "outBars", more = which === "in" ? -d : d;   // "+ bar" on START moves the start later
  const has = Math.max(1, which === "in" ? barsBefore(m) : barsAfter(m)), now = Math.min(m[f], has), most = Math.max(which === "in" ? 32 : 64, now);
  if (more > 0 && now >= has) return toast(which === "in" ? "That's where the set starts" : "That's where the set ends", "info");
  if (more > 0 && now >= most) return toast(`That's as long as a clip gets: ${most} bars ${which === "in" ? "before" : "after"} the moment`, "info");
  m[f] = Math.max(1, Math.min(most, now + more));
  save(); renderAdjust(); renderFocus();
  record(state.sel, before, `clip length at ${fmt(m.time)}`);
}
function moveCrop(d) {
  const before = snap(state.sel);
  setCropX(posNow(cur()) + d); setSlider(posNow(cur()), true); save();
  record(state.sel, before, `frame at ${fmt(cur().time)}`, "crop");
}

/* ---------- liquid knob (no overshoot) ---------- */
const LIQUID = { thumbPx: 12, stretchMaxPx: 4, fillRestPx: 4, fillHeldPx: 6, holdInS: 0.04, holdOutS: 0.045, trailHeld: 25, trailFree: 40 };
function liquidStep(s, cx, held, dt, still) {
  const step = Math.max(0, Math.min(0.05, dt)), target = held ? 1 : 0;
  let p = still ? target : s.p + (target - s.p) * (1 - Math.exp(-step / (held ? LIQUID.holdInS : LIQUID.holdOutS)));
  if (!held && p < 0.02) p = 0;
  let trail = s.trail;
  if (trail == null || still) trail = cx; else trail += (cx - trail) * (1 - Math.exp(-step * (held ? LIQUID.trailHeld : LIQUID.trailFree)));
  const lag = cx - trail, max = LIQUID.stretchMaxPx, stretch = still ? 0 : max * Math.tanh(Math.abs(lag) / max) * p;
  const knobW = LIQUID.thumbPx + stretch, knobMid = cx - (Math.sign(lag) * stretch) / 2;
  const fillPx = LIQUID.fillRestPx + (LIQUID.fillHeldPx - LIQUID.fillRestPx) * p;
  return { state: { p, trail }, knobW, knobMid, fillPx, settled: !held && p === 0 && stretch < 0.05 };
}
const liq = { s: { p: 0, trail: null }, held: false, raf: 0, last: 0 };
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
function sliderCx() {
  const r = $("#frameRange"), w = r.clientWidth;
  return LIQUID.thumbPx / 2 + (r.value / 1000) * (w - LIQUID.thumbPx);
}
function drawLiquid(still) {
  const now = performance.now(), dt = liq.last ? (now - liq.last) / 1000 : 0.016; liq.last = now;
  const o = liquidStep(liq.s, sliderCx(), liq.held, dt, still || reduced); liq.s = o.state;
  const knob = $("#liqKnob"), fill = $("#liqFill");
  knob.style.left = `${o.knobMid - o.knobW / 2}px`; knob.style.width = `${o.knobW}px`;
  knob.style.transform = liq.held ? "scale(1.15)" : "";
  fill.style.width = `${sliderCx()}px`; fill.style.height = `${o.fillPx}px`; fill.style.top = `${9 - o.fillPx / 2}px`;
  if (!o.settled || liq.held) liq.raf = requestAnimationFrame(() => drawLiquid(false)); else { liq.raf = 0; liq.last = 0; }
}
function kickLiquid() { if (!liq.raf) { liq.last = 0; liq.raf = requestAnimationFrame(() => drawLiquid(false)); } }
function setSlider(x, still) { $("#frameRange").value = Math.round(x * 1000); $("#frameVal").textContent = `${Math.round(x * 100)}%`; drawLiquid(still); }

/* ---------- wall ---------- */
function renderWall() {
  $("#wall").innerHTML = visible().map((i) => [state.moments[i], i]).map(([m, i]) => `
    <div class="tile ${m.state} ${i === state.sel ? "sel" : ""}" data-i="${i}" style="--i:${i};--c:var(${TYPE_VAR[m.type]})">
      <div class="vert-img" style="background-image:url(${m.frame});background-position:${cropAt(m, m.time) * 100}% 0"></div>
      ${lookOf(m) === "full" ? "" : `<canvas class="tile-look"></canvas>`}
      <span class="type-chip">${label(m)}</span>
      ${m.state !== "new" ? `<span class="state ${m.state}">${m.state === "kept" ? "KEPT" : "SKIP"}</span>` : ""}
      <div class="tile-meta"><span class="mono">${fmt(m.time)}</span><span class="mono" title="clip length">${clock(clipLen(m))}</span></div>
    </div>`).join("");
  $$("#wall .tile").forEach((t) => paintTile(t));
}

/* ---------- modes, selection, decisions ---------- */
function setMode(mode) {
  stopPlay();
  state.mode = mode;
  $("#viewFocus").hidden = mode !== "focus"; $("#viewAdjust").hidden = mode !== "adjust"; $("#viewWall").hidden = mode !== "wall";
  $$("#modeSeg button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.mode === (mode === "adjust" ? "focus" : mode))));
  placeHl($("#modeSeg"));
  requestAnimationFrame(fitViews);
  if (mode === "adjust") {
    requestAnimationFrame(renderAdjust); cueVideo();
    if (!state.adjRaf) state.adjRaf = requestAnimationFrame(drawAdj);
  }
  if (mode === "focus") cueVideo();
  if (mode === "wall") { renderWall(); $(`.tile[data-i="${state.sel}"]`)?.scrollIntoView({ block: "nearest" }); }
}
function doneAdjust() { save(); setMode("focus"); renderAll(); }
function select(i, opts = {}) {
  state.sel = (i + state.moments.length) % state.moments.length;
  if (cur().gone) state.sel = standIn(state.sel);
  const wasPlaying = !!state.playing && !state.hoverPlay;
  stopPlay(); renderAll(); cueVideo();
  if (wasPlaying) startPlay(state.sel);
  if (!opts.noScroll) {
    $(`.row[data-i="${state.sel}"]`)?.scrollIntoView({ block: "nearest" });
    if (state.mode === "wall") $(`.tile[data-i="${state.sel}"]`)?.scrollIntoView({ block: "nearest" });
  }
}
function decide(st) {
  const i = state.sel, m = cur(), before = snap(i);
  m.state = m.state === st ? "new" : st; save();
  const verb = m.state === "new" ? "cleared" : m.state === "kept" ? "Kept" : "Skipped";
  record(i, before, `${verb.toLowerCase()} ${label(m).toLowerCase()} at ${fmt(m.time)}`);
  const row = $(`.row[data-i="${state.sel}"]`);
  toast(`${verb[0].toUpperCase() + verb.slice(1)} · ${label(m).toLowerCase()} at ${fmt(m.time)}`, m.state === "kept" ? "" : "info", undoThis());
  const vis = visible(), pos = vis.indexOf(i);
  if (state.settings.screen.advance_after_decide && pos < vis.length - 1) select(vis[pos + 1]); else renderAll();
  if (st === "kept" && row) { const r = $(`.row[data-i="${m.id}"]`); r?.classList.add("flash"); }
}
// back to undecided
function undecide() {
  const i = state.sel, m = cur();
  if (m.state === "new") return toast("This one isn't decided yet", "info");
  const before = snap(i); m.state = "new"; save();
  record(i, before, `cleared ${label(m).toLowerCase()} at ${fmt(m.time)}`);
  toast(`Back to undecided · ${label(m).toLowerCase()} at ${fmt(m.time)}`, "info", undoThis());
  renderAll();
}
function renderAll() {
  renderList(); renderMarkers(); renderFocus();
  if (state.mode === "adjust") renderAdjust();
  if (state.mode === "wall") renderWall();
}

/* ---------- playback: the review copy (540p), looped over the clip, cut on the bar lines ----------
   Each view has its own <video>: Focus's vertical, Adjust's landscape (the vertical preview is drawn from it onto a
   canvas), and one Wall video that moves into whichever tile plays. */
const V = {};
const video = () => V[state.mode];
function barTime(i) {
  const b = state.bars;
  if (i < 0) return b[0] ?? 0;
  if (i < b.length) return b[i];
  // past the last bar (the music ends before the video does): keep counting at the last bar's length
  const last = b.length - 1, len = last > 0 ? b[last] - b[last - 1] : 2;
  return Math.min(state.peaks.duration, b[last] + (i - last) * len);
}
const onGrid = (m) => m.bar != null && state.bars.length > 0;
function clipStart(m) { return onGrid(m) ? barTime(m.bar - m.inBars) : m.time - m.inBars * barSec(m); }
function clipEnd(m) { return onGrid(m) ? barTime(m.bar + m.outBars) : m.time + m.outBars * barSec(m); }
// start time of the clip's bar k (0 = its first bar)
function clipTime(m, k) { return onGrid(m) ? barTime(m.bar - m.inBars + k) : clipStart(m) + k * barSec(m); }
// which of the clip's bars time t falls in, clamped to the clip
function barIndexAt(m, t) {
  const n = m.inBars + m.outBars;
  let k = 0;
  for (let i = 0; i < n; i++) if (clipTime(m, i) <= t + 0.01) k = i;
  return k;
}
function cueVideo(v = video()) {
  if (!v || state.noVideo || v.readyState < 1 || state.mode === "wall") return;
  v.currentTime = cur().time; // paused, the view shows the moment itself; play starts from the clip's first bar
}
function paintBars(m, t) {
  const k = barIndexAt(m, t);
  $$(state.mode === "adjust" ? "#adjBars i" : "#focusBars i").forEach((b, i) => b.classList.toggle("on", i <= k && i !== m.inBars));
  $$("#ruler .cell").forEach((c) => c.classList.toggle("now", +c.dataset.k === k));
  $("#playhead").style.left = `${(t / state.peaks.duration) * 100}%`;
  paintClock(m, t);
}
// "0:14 / 0:42": where you are in the clip, and how long the clip is
function paintClock(m, t = null) {
  const v = V[state.mode === "adjust" ? "adjust" : "focus"];
  if (t == null) t = v && v.readyState >= 1 && v.currentTime >= clipStart(m) && v.currentTime < clipEnd(m) ? v.currentTime : m.time;
  const len = clipLen(m), el = $(state.mode === "adjust" ? "#adjClock" : "#focusClock");
  if (el) el.textContent = `${clock(Math.min(len, Math.max(0, t - clipStart(m))))} / ${clock(len)}`;
}
// The set's review copy. Its address carries the file's own stamp (/api/state), and the players get it only once a set
// is open: in 1.1.0 they asked for a bare /media/review.mp4 before any set existed, and right after a first set got ready
// one of them was handed that old "not found" again, which switched play off until MixClip was opened again.
function mediaUrl(again = 0) {
  return `/media/review.mp4?v=${encodeURIComponent(state.setInfo?.review_stamp || "0")}${again ? `&r=${again}` : ""}`;
}
function videoFailed(v) {   // one bad answer doesn't switch play off: the player asks again, three times
  if (state.noVideo) return;
  v.tries = (v.tries || 0) + 1;
  if (v.tries > 3) { state.noVideo = state.videoBroken = true; v.hidden = true; return; }
  const n = v.tries;
  setTimeout(() => { if (!state.noVideo && v.tries === n) v.src = mediaUrl(n); }, 300 * n);
}
function startPlay(i, { hover = false } = {}) {   // while recording, the clip plays without sound: the microphone would hear it
  const v = video();
  if (state.noVideo || !v) {
    toast(state.videoBroken ? "The review copy wouldn't load, so clips can't play. Close MixClip and open it again"
      : "No review copy for this set yet, so clips can't play", "info"); return;
  }
  const resume = state.resumeIdx === i;
  stopPlay();
  const m = state.moments[i];
  state.playIdx = i; state.hoverPlay = hover;
  if (state.mode === "wall") {
    const tile = $(`.tile[data-i="${i}"]`); if (!tile) return;
    $(".vert-img", tile).after(v); v.style.objectPosition = `${cropAt(m, clipStart(m)) * 100}% 50%`;
  }
  v.muted = hover || state.muted || !!VC.rec;
  if (!resume || v.currentTime < clipStart(m) - 0.05 || v.currentTime >= clipEnd(m)) v.currentTime = clipStart(m);
  v.play().catch(() => {});
  v.closest(".vert, .land, .tile")?.classList.add("playing");
  state.playing = requestAnimationFrame(tick);
}
function togglePlay() {
  if (state.playing && !state.hoverPlay) stopPlay(true); else startPlay(state.sel);
}
function tick() {
  const v = video(), m = state.moments[state.playIdx];
  if (!v || !m) return stopPlay();
  if (v.currentTime >= clipEnd(m)) v.currentTime = clipStart(m); // loop the clip
  if (state.mode !== "wall") paintBars(m, v.currentTime);
  if (hasMoves(m)) {
    const x = cropAt(m, v.currentTime);
    v.style.objectPosition = `${x * 100}% 50%`;
    if (state.mode === "adjust") { placeCrop(); setSlider(x, true); paintMoves(v.currentTime); }
  } else if (state.mode === "adjust") paintMoves(v.currentTime);
  if (state.mode === "focus") paintFocusPicture();
  if (state.mode === "wall") { const tile = v.closest(".tile"); if (tile) paintTile(tile, v); }
  voiceTick(m, v.currentTime);   // the clip's voice and captions (voice.js)
  state.playing = requestAnimationFrame(tick);
}
// pause = true keeps the place, so Space carries on from there
function stopPlay(pause = false) {
  state.resumeIdx = pause && state.playing ? state.playIdx : null;
  for (const v of Object.values(V)) if (v && !v.paused) v.pause();
  if (state.playing) cancelAnimationFrame(state.playing);
  state.playing = null; state.hoverPlay = false;
  $$(".playing").forEach((el) => el.classList.remove("playing"));
  $$("#focusBars i, #adjBars i").forEach((b) => b.classList.remove("on"));
  $$("#ruler .cell.now").forEach((c) => c.classList.remove("now"));
  voiceStop();
}
function replay() { state.resumeIdx = null; startPlay(state.sel); }
function seekBars(d) {
  const v = video(), m = cur();
  if (!v || state.noVideo || state.mode === "wall") return;
  const n = m.inBars + m.outBars, inside = v.currentTime >= clipStart(m) && v.currentTime < clipEnd(m);
  const k = Math.min(n - 1, Math.max(0, (inside ? barIndexAt(m, v.currentTime) : m.inBars) + d));
  v.currentTime = clipTime(m, k);
  if (!state.playing) { state.resumeIdx = state.sel; paintBars(m, clipTime(m, k)); }
}
/* ---------- volume: one level for every view, remembered between visits ---------- */
function applyVolume() {
  for (const v of Object.values(V)) if (v) { v.volume = state.volume; if (!state.hoverPlay) v.muted = state.muted || !!VC.rec; }
  const pct = Math.round(state.volume * 100), off = state.muted || pct === 0;
  $("#volRange").value = pct; $("#volRange").style.setProperty("--p", `${pct}%`);
  $("#volVal").textContent = off ? "OFF" : pct;
  $("#vol").classList.toggle("muted", off);
  localStorage.setItem(VOL_STORE, JSON.stringify({ volume: state.volume, muted: state.muted }));
}
function setVolume(x) { state.volume = Math.min(1, Math.max(0, x)); if (state.volume > 0) state.muted = false; applyVolume(); }
function toggleMute() {
  if (!state.muted && state.volume === 0) state.volume = 0.5; // unmuting from zero needs a level to come back to
  else state.muted = !state.muted;
  applyVolume();
}
// Adjust's vertical preview: the landscape video, cropped to the frame, drawn every screen refresh
function drawAdj() {
  if (state.mode !== "adjust") { state.adjRaf = 0; return; }
  const v = V.adjust, cv = $("#adjCanvas");
  if (v && v.readyState >= 2 && v.videoWidth) {
    const dpr = Math.min(2, devicePixelRatio || 1), w = Math.round(cv.clientWidth * dpr), h = Math.round(cv.clientHeight * dpr);
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    drawLook(cv, v, v.videoWidth, v.videoHeight, cur(), v.currentTime);
  }
  state.adjRaf = requestAnimationFrame(drawAdj);
}

/* ---------- fit to the screen: the big picture takes whatever space the buttons leave ---------- */
function fitViews() {
  const stage = $("#stage");
  if (state.mode === "focus") {
    const view = $("#viewFocus"), cs = getComputedStyle(view), wrap = $(".focus-wrap");
    const gap = parseFloat(getComputedStyle(wrap).rowGap) || 0;
    const below = [...wrap.children].filter((el) => el.id !== "focusVert" && el.offsetParent)
      .reduce((h, el) => h + el.offsetHeight + (parseFloat(getComputedStyle(el).marginTop) || 0) + gap, 0);
    const availH = stage.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - below;
    const h = Math.max(180, Math.min(availH, (wrap.clientWidth * 16) / 9));
    $("#focusVert").style.height = `${Math.floor(h)}px`;
    paintLook(); paintCaps(); paintFocusPicture();
  }
  if (state.mode === "adjust") {
    const view = $("#viewAdjust"), cs = getComputedStyle(view), main = $(".adjust-main");
    const gap = parseFloat(getComputedStyle(main).rowGap) || 0;
    const rest = [...main.children].filter((el) => el.id !== "land").reduce((h, el) => h + el.offsetHeight + gap, 0);
    const availH = stage.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - rest;
    const ar = state.ar || 16 / 9, w = Math.max(Math.min(240, 240 * ar), Math.min(main.clientWidth, availH * ar));
    $("#land").style.width = `${Math.floor(w)}px`; $("#land").style.aspectRatio = String(ar);   // the video's own shape
    placeCrop();
  }
}

/* ---------- undo / redo: every keep, skip, length change and reframe ---------- */
const FIELDS = ["state", "inBars", "outBars", "cropX", "fade", "loud", "pan", "followed", "place", "who", "logo", "voice", "caps", "look",
  "gone", "time", "bar", "bpm", "frame"];   // the last five change only on your own clips
const hist = { undo: [], redo: [] };
const snap = (i) => Object.fromEntries(FIELDS.map((f) => [f, state.moments[i][f]]));
// key: repeated small steps of the same kind on the same moment (arrow-key reframing) merge into one undo
function record(i, before, label, key = null) {
  const after = snap(i), now = performance.now(), last = hist.undo[hist.undo.length - 1];
  if (FIELDS.every((f) => JSON.stringify(before[f]) === JSON.stringify(after[f]))) return;
  if (key && last && last.key === key && last.i === i && now - last.t < 1200) { last.after = after; last.t = now; return; }
  hist.undo.push({ i, before, after, label, key, t: now });
  if (hist.undo.length > 300) hist.undo.shift();
  hist.redo = []; updUndo();
}
function undo(redo = false) {
  const from = redo ? hist.redo : hist.undo, to = redo ? hist.undo : hist.redo;
  const h = from.pop();
  if (!h) { toast(redo ? "Nothing to redo" : "Nothing to undo", "info"); return; }
  Object.assign(state.moments[h.i], redo ? h.after : h.before); h.key = null; to.push(h); save();
  select(h.i);
  if (state.mode === "adjust") { setSlider(posNow(cur()), true); paintMoves(); }
  toast(`${redo ? "Redone" : "Undone"}: ${h.label}`, "info"); updUndo();
}
// a toast's UNDO button: undoes the change the toast is about, and only while it's still the latest one
function undoThis() {
  const h = hist.undo[hist.undo.length - 1];
  return { label: "UNDO", fn: () => (hist.undo[hist.undo.length - 1] === h ? undo()
    : toast("That isn't the last change any more: UNDO at the top steps back one change at a time", "info")) };
}
function updUndo() {
  $("#undoBtn").disabled = !hist.undo.length;
  const last = hist.undo[hist.undo.length - 1];
  $("#undoBtn").dataset.tip = last ? `Undo: ${last.label}` : "Nothing to undo yet";
}

/* ---------- segmented highlight ---------- */
function placeHl(seg) {
  let hl = $(".hl", seg); if (!hl) { hl = document.createElement("span"); hl.className = "hl"; seg.prepend(hl); }
  const on = $('button[aria-pressed="true"], button[aria-selected="true"]', seg); if (!on) return;
  hl.style.left = `${on.offsetLeft}px`; hl.style.width = `${on.offsetWidth}px`;
}

/* ---------- toast + tooltip ---------- */
function toast(msg, kind = "", action = null) {
  const t = document.createElement("div"); t.className = `toast ${kind}`; t.textContent = msg;
  if (action) {
    const b = document.createElement("button"); b.type = "button"; b.className = "toast-act"; b.innerHTML = `${action.label} <kbd>Z</kbd>`;
    b.onclick = () => { action.fn(); t.remove(); }; t.append(b);
  }
  $("#toasts").append(t);
  while ($("#toasts").children.length > 3) $("#toasts").firstElementChild.remove();
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 260); }, action ? 4200 : 2600);
}
function toggleKeys(show = $("#keysheet").hidden) { $("#keysheet").hidden = !show; }
function nextUndecided() {
  const all = state.moments.map((_, i) => i).sort(byTime), n = all.length, at = all.indexOf(state.sel);
  for (let d = 1; d <= n; d++) { const i = all[(at + d) % n]; if (state.moments[i].state === "new" && shown(state.moments[i])) return select(i); }
  toast("Every moment has a decision", "info");
}
function wallCols() {
  const t = $$("#wall .tile"); if (!t.length) return 1;
  let c = 0; for (const x of t) { if (x.offsetTop !== t[0].offsetTop) break; c++; } return c;
}
document.addEventListener("pointerover", (e) => {
  const el = e.target.closest("[data-tip]"), tip = $("#tip");
  if (!el) return tip.classList.remove("on");
  tip.textContent = el.dataset.tip; const r = el.getBoundingClientRect();
  tip.style.left = `${Math.min(innerWidth - 270, r.left)}px`; tip.style.top = `${r.bottom + 8}px`; tip.classList.add("on");
});

/* ---------- wiring ---------- */
function wire() {
  $("#list").addEventListener("click", (e) => { const r = e.target.closest(".row"); if (r) select(+r.dataset.i, { noScroll: true }); });
  $("#markers").addEventListener("click", (e) => { if (state.placing) return; const k = e.target.closest(".mk"); if (k) select(+k.dataset.i); });
  $("#wall").addEventListener("click", (e) => { const t = e.target.closest(".tile"); if (t) { select(+t.dataset.i); setMode("focus"); } });
  V.focus = $("#focusVideo"); V.adjust = $("#adjVideo");
  V.wall = document.createElement("video");
  Object.assign(V.wall, { className: "tile-video", preload: "metadata", playsInline: true });
  const has = state.setInfo?.review_copy !== false;   // an older engine doesn't say: then there is one
  if (!has) state.noVideo = true;
  for (const [mode, v] of Object.entries(V)) {
    v.addEventListener("loadedmetadata", () => { if (v.videoWidth && v.videoHeight) state.ar = v.videoWidth / v.videoHeight; if (state.mode === "adjust") fitViews(); if (state.mode === mode) cueVideo(v); if (state.mode === "focus") fitViews(); });
    if (mode === "focus") ["seeked", "loadeddata"].forEach((e) => v.addEventListener(e, paintFocusPicture));   // paused, or stepped a bar
    v.addEventListener("loadedmetadata", () => { v.tries = 0; });
    v.addEventListener("error", () => videoFailed(v));
    if (has) v.src = mediaUrl();
  }
  $("#focusVert").addEventListener("click", togglePlay);
  $("#land").addEventListener("dblclick", togglePlay);
  $("#adjVert").addEventListener("click", togglePlay);
  $("#ruler").addEventListener("click", (e) => {
    const c = e.target.closest(".cell"); if (!c || c.dataset.k === "") return;
    const v = V.adjust, m = cur(); if (!v || state.noVideo) return;
    v.currentTime = clipTime(m, +c.dataset.k);
    if (!state.playing) { state.resumeIdx = state.sel; paintBars(m, v.currentTime); }
    placeCrop(); setSlider(cropAt(m, v.currentTime), true); paintMoves(v.currentTime);
  });
  // wall: hover a tile to preview it silently; Space plays the selected tile with sound
  let hoverT = 0;
  $("#wall").addEventListener("pointerover", (e) => {
    const t = e.target.closest(".tile"); if (!t || +t.dataset.i === state.hoverIdx) return;
    clearTimeout(hoverT); state.hoverIdx = +t.dataset.i;
    if ((state.playing && !state.hoverPlay) || !state.settings.screen.hover_preview) return;
    hoverT = setTimeout(() => { if (state.mode === "wall" && state.hoverIdx === +t.dataset.i) startPlay(+t.dataset.i, { hover: true }); }, 250);
  });
  $("#wall").addEventListener("pointerleave", () => { clearTimeout(hoverT); state.hoverIdx = null; if (state.hoverPlay) stopPlay(); });
  try { Object.assign(state, JSON.parse(localStorage.getItem(VOL_STORE) || "{}")); } catch {}
  applyVolume();
  $("#muteBtn").onclick = () => { toggleMute(); $("#muteBtn").blur(); };
  $("#volRange").addEventListener("input", (e) => setVolume(e.target.value / 100));
  $("#volRange").addEventListener("pointerup", (e) => setTimeout(() => e.target.blur(), 0));
  new ResizeObserver(() => requestAnimationFrame(fitViews)).observe($("#stage"));
  $$("#filterSeg button").forEach((b) => (b.onclick = () => setFilter(b.dataset.filter)));
  $("#tally").addEventListener("click", (e) => { const b = e.target.closest("[data-filter]"); if (b) setFilter(b.dataset.filter); });
  $("#undoBtn").onclick = () => undo();
  $("#keysBtn").onclick = () => toggleKeys(true);
  $("#keysClose").onclick = () => toggleKeys(false);
  $("#keysheet").addEventListener("click", (e) => { if (e.target.id === "keysheet") toggleKeys(false); });
  updUndo();
  $("#keepBtn").onclick = () => decide("kept"); $("#skipBtn").onclick = () => decide("skipped");
  $("#undecideBtn").onclick = () => undecide();
  $("#adjustBtn").onclick = () => setMode("adjust"); $("#doneBtn").onclick = doneAdjust;
  $("#followBtn").onclick = () => { followDj(); $("#followBtn").blur(); };
  $("#moveAddBtn").onclick = () => { addMove(); $("#moveAddBtn").blur(); };
  $("#moveDelBtn").onclick = () => { deleteMove(); $("#moveDelBtn").blur(); };
  $("#moveClearBtn").onclick = () => { stillFrame(); $("#moveClearBtn").blur(); };
  $("#movesTrack").addEventListener("click", (e) => {
    const v = V.adjust, m = cur(); if (!v || state.noVideo) return;
    const kf = e.target.closest(".kf"), r = $("#movesTrack").getBoundingClientRect();
    v.currentTime = kf ? +kf.dataset.t : clipStart(m) + ((e.clientX - r.left) / r.width) * (clipEnd(m) - clipStart(m));
    if (!state.playing) { state.resumeIdx = state.sel; paintBars(m, v.currentTime); }
    placeCrop(); setSlider(cropAt(m, v.currentTime), true); paintMoves(v.currentTime);
  });
  $$("[data-nudge]").forEach((b) => (b.onclick = () => { const [w, d] = b.dataset.nudge.split(":"); nudge(w, +d); }));
  $$("[data-move]").forEach((b) => (b.onclick = () => moveClip(+b.dataset.move)));
  $("#removeBtn").onclick = () => removeClip();
  $("#newClipBtn").onclick = () => { $("#newClipBtn").blur(); startPlacing(); };
  $("#exportBtn").onclick = () => openExport();
  wireSettings(); wireExport(); wireLook(); wireLookCard();
  for (const [id, f] of [["optFade", "fade"], ["optLoud", "loud"]]) $("#" + id).addEventListener("change", (e) => {
    const before = snap(state.sel); cur()[f] = e.target.checked; save();
    record(state.sel, before, `${f === "fade" ? "fade" : "loudness"} ${e.target.checked ? "on" : "off"} at ${fmt(cur().time)}`);
  });
  $$("#modeSeg button").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));

  // timeline hover + click
  const tl = $(".timeline");
  tl.addEventListener("pointermove", (e) => {
    const r = tl.getBoundingClientRect(), x = e.clientX - r.left;
    $("#hoverLine").style.display = "block"; $("#hoverLine").style.left = `${x}px`;
    const t = (x / r.width) * state.peaks.duration, bar = state.placing ? nearBar(t) : null;
    $("#hoverTime").textContent = state.placing ? `new clip at ${fmt(barTime(bar))} · bar ${bar + 1}` : fmt(t);
  });
  tl.addEventListener("pointerleave", () => ($("#hoverLine").style.display = "none"));
  tl.addEventListener("click", (e) => {
    if (!state.placing && e.target.closest(".mk")) return;
    const r = tl.getBoundingClientRect(), t = ((e.clientX - r.left) / r.width) * state.peaks.duration;
    if (state.placing) return placeClip(t);
    let best = state.sel; visible().forEach((i) => { if (Math.abs(state.moments[i].time - t) < Math.abs(state.moments[best].time - t)) best = i; });
    select(best);
  });

  // crop drag
  const crop = $("#crop"); let drag = null;
  crop.addEventListener("pointerdown", (e) => { crop.setPointerCapture(e.pointerId); drag = { x: e.clientX, start: posNow(cur()), before: snap(state.sel) }; });
  crop.addEventListener("pointermove", (e) => {
    if (!drag) return; const r = $("#land").getBoundingClientRect(), room = r.width - cropBox(r.width, r.height)[0];
    if (room < 2) return;   // filmed upright: the frame is the whole picture
    setCropX(drag.start + (e.clientX - drag.x) / room); setSlider(posNow(cur()), false); kickLiquid();
  });
  const dropped = () => { if (!drag) return; record(state.sel, drag.before, `frame at ${fmt(cur().time)}`); drag = null; save(); renderList(); };
  crop.addEventListener("pointerup", dropped); crop.addEventListener("pointercancel", dropped);

  // liquid slider
  const range = $("#frameRange"), wrap = $("#frameSlider");
  let slideBefore = null;
  range.addEventListener("pointerdown", () => { slideBefore = snap(state.sel); liq.held = true; wrap.dataset.held = ""; kickLiquid(); });
  addEventListener("pointerup", () => { if (liq.held) { liq.held = false; delete wrap.dataset.held; kickLiquid(); save(); renderList(); if (slideBefore) record(state.sel, slideBefore, `frame at ${fmt(cur().time)}`); slideBefore = null; } });
  range.addEventListener("input", () => { setCropX(range.value / 1000); kickLiquid(); });

  // keyboard (skip typing targets, ranges don't count as typing). The full list is the key sheet (?).
  // a menu or colour box picked with the mouse lets go of the keys afterwards, so K keeps the clip, not a font with a K
  let byMouse = false, held = false;
  addEventListener("pointerdown", (e) => { byMouse = true; if (e.button === 0) held = true; }, true);
  addEventListener("pointerup", () => (held = false), true); addEventListener("pointercancel", () => (held = false), true);
  addEventListener("pointermove", (e) => { if (!(e.buttons & 1)) held = false; }, true);
  addEventListener("change", (e) => { if (byMouse && e.target.matches?.("select, input[type=color]")) setTimeout(() => e.target.blur(), 0); }, true);
  const open = (el) => { try { return el.matches(":open"); } catch { return true; } };
  addEventListener("keydown", (e) => {
    const k = e.key, low = k.length === 1 ? k.toLowerCase() : k, mod = e.ctrlKey || e.metaKey, letter = k.length === 1 && k !== " " && !mod;
    if (letter && byMouse && e.target.matches?.("select") && !open(e.target)) { e.preventDefault(); e.target.blur(); }   // closed again without picking
    // typing in a box or a menu (a focused menu would also jump to the option starting with the letter)
    else if (e.target.matches?.("input:not([type=range], [type=color]), textarea, select, [contenteditable]")
      || (!letter && e.target.matches?.("input[type=color]"))) { byMouse = false; return; }
    if (held) return e.preventDefault();   // dragging something: a key now would move on to another clip under the mouse
    if (e.repeat && "ksxuz".includes(low)) return;   // holding a key mustn't decide (or undo) a run of clips unseen
    const sheet = ["#keysheet", "#setsSheet", "#settingsSheet", "#exportSheet", "#capSheet"].some((s) => !$(s).hidden);
    // a button still focused from a click would also press itself on Enter or Space: those keys are ours here
    if (!sheet && (k === "Enter" || k === " ") && e.target.closest?.("button")) e.preventDefault();
    if (mod && !sheet && !VC.rec && (low === "z" || low === "y")) { e.preventDefault(); return undo(low === "y" || e.shiftKey); }
    if (mod && !$("#capSheet").hidden && (low === "z" || low === "y")) { e.preventDefault(); return capUndo(low === "y" || e.shiftKey); }
    if (mod || e.altKey) return;
    if (k === "?") return toggleKeys();
    if (!$("#keysheet").hidden) { if (k === "Escape") toggleKeys(false); return; }
    if (!$("#setsSheet").hidden) { if ((k === "Escape" || low === "o") && !state.noSet && e.target.id !== "setsPath") closeSets(); return; }
    if (!$("#settingsSheet").hidden) { if (k === "Escape" || low === "p") closeSettings(); return; }
    if (!$("#exportSheet").hidden) { if (k === "Escape") closeExport(); return; }
    if (!$("#capSheet").hidden) { if (k === "Escape") closeCapSheet(false); return; }
    if (VC.rec) { if (k === "Escape") stopRecording(true); else if (low === "v") stopRecording(); return; }   // recording: V stops, Esc throws away
    if (!state.moments.length) return;
    if (low === "v" && state.mode === "focus") return toggleRecord();
    if (low === "c" && state.mode === "focus") return openCapSheet();
    if (low === "i") return startPlacing();
    if (k === "Escape" && state.placing) return startPlacing(false);
    if (low === "p") return openSettings();
    if (low === "o") return openSets();
    if (low === "e") return openExport();
    if (k === "Escape") { if (state.mode === "adjust") doneAdjust(); else if (state.mode === "wall") setMode("focus"); return; }
    if (k === " ") { e.preventDefault(); return togglePlay(); }
    if (low === "z") return undo(e.shiftKey);
    if (low === "r") return replay();
    if (low === "m") return toggleMute();
    if (low === "b" && state.mode === "focus") return setLook("brand", !state.look.brand);
    if (low === "g" && state.mode === "focus") return setLook("safe", !state.look.safe);
    if (k === "-" || k === "_") return setVolume(state.volume - 0.1);
    if (k === "=" || k === "+") return setVolume((state.muted ? 0 : state.volume) + 0.1);
    if (low === "n") return nextUndecided();
    if ("1234".includes(k) && k.length === 1) return setFilter(["all", "new", "kept", "skipped"][+k - 1]);
    if (low === "k") return decide("kept");
    if (low === "u") return undecide();
    if (low === "s" || low === "x") return decide("skipped");
    if (low === "f") return setMode("focus");
    if (state.mode === "adjust") {
      if (k === "Enter" || low === "a") return doneAdjust();
      if (k === "ArrowLeft" || k === "ArrowRight") { e.preventDefault(); return moveCrop((k === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 0.1 : 0.02)); }
      if (k === "ArrowUp" || k === "ArrowDown") { e.preventDefault(); return step(k === "ArrowUp" ? -1 : 1); }
      if (low === "d") return followDj();
      if (k === "Delete" || k === "Backspace") { e.preventDefault(); return deleteMove(); }
      if (k === "[") return nudge("in", -1); if (k === "]") return nudge("in", 1);
      if (k === ",") return nudge("out", -1); if (k === ".") return nudge("out", 1);
      return;
    }
    if (state.mode === "wall") {
      const d = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -wallCols(), ArrowDown: wallCols() }[k];
      if (d) { e.preventDefault(); const vis = visible(), j = vis.indexOf(state.sel) + d; if (j >= 0 && j < vis.length) select(vis[j]); return; }
      if (k === "Enter") { setMode("focus"); return; }
      if (low === "w") return setMode("focus");
      if (low === "a") return setMode("adjust");
      return;
    }
    if (k === "ArrowDown" || k === "ArrowUp") { e.preventDefault(); return step(k === "ArrowUp" ? -1 : 1); }
    if (k === "ArrowLeft" || k === "ArrowRight") { e.preventDefault(); return seekBars(k === "ArrowLeft" ? -1 : 1); }
    if (low === "a" || k === "Enter") return setMode("adjust");
    if (low === "w") return setMode("wall");
  });
  // recording: a click anywhere else would change the clip under it, or put the music back into the microphone
  document.addEventListener("click", (e) => {
    if (!VC.rec || e.target.closest?.("#vRec, #vol, #notice")) return;
    e.stopPropagation(); e.preventDefault(); toast("Still recording: press STOP first (or V)", "info");
  }, true);
  addEventListener("resize", () => { fitViews(); drawWave(); if (state.mode === "adjust") { placeCrop(); drawLiquid(true); } placeHl($("#modeSeg")); });
  // a mouse click on a switch drops focus, so keys go back to the shortcuts
  $$(".sw-row").forEach((l) => l.addEventListener("pointerup", () => setTimeout(() => document.activeElement?.blur(), 0)));
}

/* ---------- Settings page ---------- */
let setT = 0;
function paintSettings() {
  const s = state.settings;
  $$("#settingsSheet [data-set]").forEach((el) => {
    const v = getPath(s, el.dataset.set);
    if (el.matches("input[type=checkbox]")) el.checked = !!v;
    else el.setAttribute("aria-pressed", String(String(v) === el.dataset.val));
  });
  const ex = s.export, def = state.setInfo?.job ? `${state.setInfo.job}\\out` : "next to the set";
  if (document.activeElement !== $("#setFolder") && !$("#setFolder").dataset.typed) $("#setFolder").value = ex.folder;
  $("#setFolder").placeholder = def;
  $("#setFolderNote").textContent = `Clips go to ${ex.folder || def}, all in that one folder. Exporting again takes the next numbers, so nothing is overwritten.`;
  $$('#settingsSheet [data-set="export.lufs"]').forEach((b) => (b.disabled = !ex.loudness));
  paintPeople();
  if (document.activeElement !== $("#setWho") && !$("#setWho").dataset.typed) $("#setWho").value = state.who || "";   // typing not saved yet stays
  paintShelf();
  $("#setBrandNote").textContent = "What you put on a clip (a logo, words, a voice or captions) is on the file you export. For a copy without it, switch on Also save a raw copy on the Export page. "
    + "Each clip picks its logo on the side; add yours here.";
  const k = kept().length, sk = state.moments.filter((m) => !m.gone && m.state === "skipped").length;
  const lengths = state.moments.filter((m) => !m.gone && m.state === "new" && (m.inBars !== m.defIn || m.outBars !== m.defOut || m.cropX !== 0.5 || hasMoves(m))).length;
  $("#setDecisions").textContent = `${k} kept, ${sk} skipped` + (lengths ? `, ${lengths} undecided with a changed length or frame` : "")
    + (state.api ? `. Saved on this computer next to the set (${state.setInfo.job}\\review.json), so every browser sees the same list.` : ". Saved in this browser only (the screen isn't running from MixClip).")
    + (Object.keys(state.orphans || {}).length ? ` ${Object.keys(state.orphans).length} more, from before this set was analysed again, stay in that file: their moments aren't in the list any more.` : "");
  const n = (t) => state.moments.filter((m) => m.type === t && !m.gone).length;
  const info = state.setInfo ? [["Video", state.setInfo.source], ["Job folder", state.setInfo.job], ["Review copy", state.setInfo.review_copy ? "yes (540p, for this screen)" : "not made yet"]] : [];
  info.push(["Moments", `${state.moments.filter((m) => !m.gone).length}: ${n("drop")} drops, ${n("rewind")} stops, ${n("blend")} blends, ${n("crowd")} crowd${n("own") ? `, ${n("own")} your own` : ""}`], ["Bars", `${state.bars.length}`],
    ["Length", fmt(state.peaks.duration)]);
  $("#setInfo").innerHTML = info.map(([a, b]) => `<dt>${a}</dt><dd>${String(b).replace(/</g, "&lt;")}</dd>`).join("");
  paintLook();
}
function paintShelf() {
  const logos = state.logos || [];
  $("#logoShelf").innerHTML = logos.length ? logos.map((l) => `<div class="logo-item"><span class="pic"><img src="/logos/${l.id}.png" alt=""></span>
    <span class="nm" title="${escH(l.name)}">${escH(l.name)}</span><button type="button" class="btn" data-rm="${l.id}">REMOVE</button></div>`).join("")
    : `<span class="logo-empty">${state.api ? "No logos yet: add one." : "Needs MixClip running: open it from its icon."}</span>`;
  $("#logoAdd").disabled = !state.api;
}
async function addLogo(file) {
  if (!file) return;
  if (file.size > 20_000_000) return toast("That picture is too big for a logo (20 MB at most)", "info");
  const name = (prompt("Name this logo", file.name.replace(/\.[^.]+$/, "")) ?? "").trim();
  if (!name) return;
  try {
    const r = await api("POST", "/api/logos", { name, data: await toB64(file) });
    state.logos = r.logos; paintSettings(); renderFocus();
    toast(`${r.logo.name} added to the logos`, "info");
  } catch (e) { toast(e.message || "Couldn't add that logo", "info"); }
}
async function removeLogo(id) {
  const item = logoItem(id); if (!item) return;
  const users = state.moments.filter((m) => !m.gone && m.logo === id).length;
  if (!confirm(`Take ${item.name} off the logos?${users ? " Clips using it will have no logo." : ""} (The file is kept aside in MixClip's logos\\removed folder.)`)) return;
  try {
    const r = await api("POST", "/api/logos/remove", { id }); state.logos = r.logos;
    state.moments.forEach((m) => { if (m.logo === id) m.logo = null; });   // as the question said: no logo
    save(); paintSettings(); renderFocus(); renderList();
  }
  catch (e) { toast(e.message || "Couldn't remove that logo", "info"); }
}
function applySettings(changed = "") {
  if (changed.startsWith("clips.")) { applyDefaultLengths(); save(); }   // kept clips at the default length change with it
  if (changed.startsWith("screen.show") && !shown(cur())) { const j = state.moments.findIndex(shown); if (j >= 0) state.sel = j; }
  renderAll(); paintSettings();
}
let setPending = false, setSaving = Promise.resolve();
let setNo = 0, setSaved = 0;   // changes made, and how many of them are on disk
function storeSettings() {
  localStorage.setItem(SET_STORE, JSON.stringify(state.settings));
  $("#setSaved").textContent = "saving…";
  clearTimeout(setT);
  setNo++; setPending = true; setT = setTimeout(flushSettings, 250);
}
// START EXPORT waits for this: a switch flipped just before it counts
function flushSettings() {
  clearTimeout(setT);
  if (setPending) { setPending = false; setSaving = setSaving.then(pushSettings); }
  return setSaving;
}
async function pushSettings() {
  if (!state.api) { $("#setSaved").textContent = "saved in this browser"; return; }
  const no = setNo;
  try {
    const r = await api("PUT", "/api/settings", state.settings);
    setSaved = Math.max(setSaved, no);
    if (state.setInfo) state.setInfo.export_folder = r.export_folder;
    if (no !== setNo) return;      // changed again meanwhile: that's on its way, and this answer is already old
    state.settings = r.settings; $("#setSaved").textContent = "saved";
    if (state.noSet) return paintSets();
    paintSettings(); watchPeople();   // the switch starts or stops the scan
  } catch { $("#setSaved").textContent = "couldn't save"; }
}
function setSetting(path, value) {
  if (path === "screen.show." + Object.keys(state.settings.screen.show).find((t) => path.endsWith(t)) && !value
      && Object.entries(state.settings.screen.show).filter(([t, v]) => v && !path.endsWith(t)).length === 0) {
    toast("Keep at least one kind of moment showing", "info"); paintSettings(); return;
  }
  setPath(state.settings, path, value);
  if (path === "export.width") state.settings.export.height = value === 720 ? 1280 : 1920;
  storeSettings(); applySettings(path);
}
/* the background people scan (Follow the DJ, crowd moments): its state, polled while it runs */
let peopleT = 0;
function paintPeople() {
  const p = state.people, el = $("#setPeopleNote");
  if (!el) return;
  if (!state.api || !p) { el.textContent = "Needs MixClip running: open it from its icon."; return; }
  el.textContent = {
    scanning: `Finding the people in this set: ${Math.round(p.fraction * 100)}%. Follow the DJ works when it's done; it keeps going while you review.`,
    done: "This set is scanned: Follow the DJ is ready.",
    waiting: "Starting the scan…",
    off: "Off: a new set isn't scanned until you switch this on. It scans the set's review copy once, about 5 minutes for an hour of video, and is used by Follow the DJ and crowd moments.",
    no_review_copy: "This set has no review copy yet, so there's nothing to scan.",
    failed: `The scan failed: ${String(p.error).replace(/\.$/, "")}. Switch this off and on to try again.`,
  }[p.state] || "";
}
async function watchPeople() {
  clearTimeout(peopleT);
  if (!state.api) return;
  try { state.people = await api("GET", "/api/people"); }
  catch { if (["scanning", "waiting"].includes(state.people?.state)) peopleT = setTimeout(watchPeople, 2000); return; }
  paintPeople();
  if (state.people.state === "scanning" || state.people.state === "waiting") peopleT = setTimeout(watchPeople, 2000);
  else if (state.people.state === "done" && state.peopleWasRunning) toast("People found: Follow the DJ is ready", "info");
  state.peopleWasRunning = state.people.state === "scanning";
}
function openSettings() { stopPlay(); delete $("#setFolder").dataset.typed; delete $("#setWho").dataset.typed; paintSettings(); paintDevices(); $("#settingsSheet").hidden = false; $("#setSaved").textContent = ""; }
function closeSettings() {
  // typing that wasn't saved with its button or Enter is saved now, not lost (Esc inside the box throws it away)
  // read both boxes first: saving one repaints Settings, which would put the other back to what was saved
  const folder = $("#setFolder").value.trim(), who = $("#setWho").value.trim();
  if (folder !== (state.settings.export.folder || "") && !saveFolder(folder)) return;
  if (who !== (state.who || "").trim()) saveWho(who);
  $("#settingsSheet").hidden = true; document.activeElement?.blur();
}
function saveFolder(v = $("#setFolder").value.trim()) {
  delete $("#setFolder").dataset.typed;
  if (v && !/^([a-zA-Z]:[\\/]|\\\\)/.test(v)) { toast("Use a full folder path, like D:\\Clips", "info"); $("#setFolder").focus(); return false; }
  setSetting("export.folder", v); $("#setFolder").blur(); toast(v ? `Clips will go to ${v}` : "Clips will go next to the set", "info");
  return true;
}
function saveWho(v = $("#setWho").value.trim()) {
  delete $("#setWho").dataset.typed;
  state.who = v.slice(0, 80); if (state.who) setLook("brand", true);
  save(); $("#setWho").blur(); paintSettings();
  toast(state.who ? "Who-and-where line saved for this set" : "Who-and-where line cleared", "info");
}
function wireSettings() {
  $("#settingsBtn").onclick = openSettings;
  $("#setClose").onclick = closeSettings;
  $("#settingsSheet").addEventListener("click", (e) => {
    if (e.target.id === "settingsSheet") return closeSettings();
    const b = e.target.closest("button[data-set]"); if (!b) return;
    let v = b.dataset.val; try { v = JSON.parse(v); } catch {}
    setSetting(b.dataset.set, v); b.blur();
  });
  $$('#settingsSheet input[type=checkbox][data-set]').forEach((el) => el.addEventListener("change", () => setSetting(el.dataset.set, el.checked)));
  $("#setFolderSave").onclick = () => saveFolder();
  $("#setFolder").addEventListener("keydown", (e) => { if (e.key === "Enter") saveFolder(); if (e.key === "Escape") { delete $("#setFolder").dataset.typed; $("#setFolder").value = state.settings.export.folder || ""; $("#setFolder").blur(); } });
  ["#setFolder", "#setWho"].forEach((id) => $(id).addEventListener("input", () => ($(id).dataset.typed = "1")));
  $("#setFolderOpen").onclick = () => openFolder("exports");
  $("#setWhoSave").onclick = () => saveWho();
  $("#logoAdd").onclick = () => $("#logoFile").click();
  $("#logoFile").addEventListener("change", (e) => { const f = e.target.files[0]; e.target.value = ""; addLogo(f); });
  $("#logoShelf").addEventListener("click", (e) => { const b = e.target.closest("button[data-rm]"); if (b) removeLogo(b.dataset.rm); });

  $("#setWho").addEventListener("keydown", (e) => { if (e.key === "Enter") saveWho(); if (e.key === "Escape") { delete $("#setWho").dataset.typed; $("#setWho").value = state.who || ""; $("#setWho").blur(); } });
  $("#setBackup").onclick = () => {
    const name = state.setInfo?.name || "", doc = { set: name, ...reviewDoc() };   // what's on screen now
    const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([JSON.stringify(doc, null, 1)], { type: "application/json" })),
      download: `mixclip-decisions-${name ? name.replace(/[^\p{L}\p{N}._-]+/gu, "-").slice(0, 60) + "-" : ""}${new Date().toISOString().slice(0, 10)}.json` });
    a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  $("#setRestore").onclick = () => $("#restoreFile").click();
  $("#restoreFile").addEventListener("change", async (e) => {
    const f = e.target.files[0]; e.target.value = ""; if (!f) return;
    let doc; try { doc = JSON.parse(await f.text()); } catch { return toast("That file isn't a MixClip backup", "info"); }
    if (doc?.v !== 2 || !doc.m || typeof doc.m !== "object") return toast("That file isn't a MixClip backup (or is from a much older MixClip)", "info");
    const here = state.moments.filter((m) => m.type !== "own" && doc.m[mkey(m)]).length, mine = Array.isArray(doc.own) ? doc.own.length : 0, from = doc.set && doc.set !== state.setInfo?.name ? doc.set : "";
    if (!here && Object.keys(doc.m).some((k) => !k.startsWith("own@"))) return toast(`That backup is from another set${from ? ` (${from})` : ""}: none of its moments are in this one`, "info");
    if (!here && mine && from) return toast(`That backup is from another set (${from})`, "info");
    const n = Object.entries(doc.m).filter(([k, s]) => ["kept", "skipped"].includes(s?.state) && (k.startsWith("own@") || state.moments.some((m) => mkey(m) === k))).length;
    if (!confirm(`${from ? `That backup is from a set called ${from}. ` : ""}Put this set back to that backup (${n} kept or skipped)? What's on screen now is replaced; DOWNLOAD A BACKUP first if you might want it.`)) return;
    state.moments.forEach((m) => { if (m.type === "own") m.gone = true; });
    addOwn(doc.own);
    state.moments.forEach((m) => Object.assign(m, { state: "new", inBars: m.defIn, outBars: m.defOut, cropX: 0.5, fade: true, loud: true, pan: null, followed: false,
      place: null, who: null, logo: null, voice: null, caps: null, look: null }, doc.m[mkey(m)] || {}));
    if (cur().gone) state.sel = standIn(state.sel);
    state.orphans = orphansOf(doc.m);
    if (typeof doc.who === "string") state.who = doc.who;
    if (doc.line && typeof doc.line === "object") state.line = doc.line;
    hist.undo = []; hist.redo = []; updUndo(); save(); renderAll(); paintSettings(); toast("Back to the backup", "info");
  });
  $("#setClear").onclick = () => {
    const mine = state.moments.filter((m) => m.type === "own" && !m.gone), n = state.moments.filter((m) => isTouched(m) || mine.includes(m)).length;
    if (!n) return toast("There's nothing to clear", "info");
    if (!confirm(`Clear all ${n} decisions and adjustments for this set? That's every keep and skip, length, frame, look, logo, words, voice and captions${mine.length ? ", and the clips you made yourself" : ""}.\n\nA backup of the current list is kept next to the set${state.api ? " (review.backup-….json); RESTORE A BACKUP brings it back" : ""}.`)) return;
    state.moments.forEach((m) => Object.assign(m, { state: "new", inBars: m.defIn, outBars: m.defOut, cropX: 0.5, fade: true, loud: true, pan: null, followed: false,
      place: null, who: null, logo: null, voice: null, caps: null, look: null }));
    if (state.found) { mine.forEach((m) => (m.gone = true)); if (cur().gone) state.sel = standIn(state.sel); }   // with nothing found, one has to stay
    state.orphans = {};
    hist.undo = []; hist.redo = []; updUndo(); save(); renderAll(); paintSettings(); toast("Cleared. The old list is backed up next to the set", "info");
  };
  $("#setReset").onclick = () => {
    if (!confirm("Put every setting back to how it started? Your decisions are not touched.")) return;
    state.settings = clone(DEFAULT_SETTINGS); storeSettings(); applySettings("clips.");
  };
}
async function openFolder(what) {
  if (!state.api) return toast("Needs MixClip running: open it from its icon", "info");
  try { await api("POST", "/api/open", { what }); } catch (e) { toast(e.status === 404 ? "That folder doesn't exist yet: it's made by the first export" : "Couldn't open the folder", "info"); }
}

/* ---------- Export: the kept clips, from the 4K original, run by the review server ---------- */
let xpPoll = 0;
const kept = () => state.moments.filter((m) => !m.gone && m.state === "kept").sort((a, b) => a.time - b.time);
function exportSpecs() {
  return kept().map((m) => ({ start: +clipStart(m).toFixed(3), end: +clipEnd(m).toFixed(3), crop_x: +m.cropX.toFixed(4), bpm: m.bpm,
    type: m.type, set_time: m.time, bars: m.inBars + m.outBars, fade: m.fade, loud: m.loud, ...(hasMoves(m) ? { pan: m.pan } : {}),
    ...(m.who != null ? { who: m.who } : {}), ...(m.logo != null ? { logo: m.logo } : {}), ...(m.place ? { place: m.place } : {}),
    ...(m.voice ? { voice: { file: m.voice.file, at: m.voice.at, len: m.voice.len, back: +duckSpan(m)[1].toFixed(3) } } : {}), ...(m.caps ? { caps: m.caps } : {}), ...(lookOf(m) !== "full" ? { look: m.look } : {}) }));
}
// what the first exported clip will be called, as export.py's clip_filename
function firstName(m) {
  const mix = state.settings.export.auto_name === false ? "" : String(state.setInfo?.name || "").replace(/[<>:"/\\|?*\x00-\x1f]/g, " ").split(/\s+/).filter(Boolean).join(" ").slice(0, 75).replace(/^[ .]+|[ .]+$/g, "");
  const kind = { drop: "drop", rewind: "stop", blend: "blend", crowd: "crowd", own: "pick" }[m.type] || m.type, t = Math.floor(m.time);
  const next = String(state.xp?.next?.[mix ? "named" : "plain"] || 1).padStart(2, "0");   // after the clips already there
  return mix ? `${mix} - Clip ${next} - ${kind[0].toUpperCase()}${kind.slice(1)}.mp4` : `clip_${next}_${kind}_${Math.floor(t / 60)}-${String(t % 60).padStart(2, "0")}.mp4`;
}
function paintExportIdle() {
  const ks = kept(), ex = state.settings.export, total = ks.reduce((a, m) => a + clipLen(m), 0), edited = ks.filter((m) => onTop(m).length).length;
  const off = ks.filter((m) => !shown(m)).length;
  $("#xpSum").textContent = ks.length ? `${ks.length} clip${ks.length > 1 ? "s" : ""}, ${clock(total)} in all, cut from the set's own video.${off ? ` ${off} of them ${off > 1 ? "are" : "is"} a kind switched off in Settings.` : ""}` : "Nothing kept yet. Keep a clip with K first.";
  const opts = [["Size", `${ex.width} × ${ex.height}, the set's own frame rate`], ["Quality", { high: "Best", balanced: "Balanced", small: "Smaller files" }[ex.quality]],
    ["Encoder", ex.encoder === "cpu" ? "Processor only" : "Graphics card (processor if it fails)"], ["Fade", fadeText()],
    ["Loudness", ex.loudness ? `${ex.lufs} LUFS` : "as recorded"],
    ["Files", `${ks.length + (ex.raw_copy ? edited : 0)}${ex.raw_copy && edited ? `: ${ks.length} clip${ks.length > 1 ? "s" : ""} + ${edited} raw cop${edited > 1 ? "ies" : "y"}` : ", one per clip"}`], ...(ks.length ? [["Names", `${escH(firstName(ks[0]))}${ks.length > 1 ? ", and so on" : ""}`]] : []), ["Folder", `${escH(ex.folder || state.setInfo?.export_folder || "next to the set")}`]];
  $("#xpOpts").innerHTML = opts.map(([a, b]) => `<dt>${a}</dt><dd>${b}</dd>`).join("");
  $("#xpList").innerHTML = ks.map((m) => `<li><span class="xp-name">${label(m)} · ${fmt(m.time)}</span><span class="mono dim">${clock(clipLen(m))}</span>
    <span class="mono dim">${m.inBars + m.outBars} bars</span>${lookOf(m) !== "full" ? `<span class="dim">${lookName(m)}</span>` : ""}${!m.fade || !m.loud ? `<span class="dim">${[!m.fade && "no fade", !m.loud && "as recorded"].filter(Boolean).join(", ")}</span>` : ""}</li>`).join("");
  $("#xpRawRow").hidden = !ks.length; $("#xpRaw").checked = !!ex.raw_copy; $("#xpRaw").disabled = !edited;
  $("#xpRawNote").textContent = edited ? `A second file of each edited clip, without its logo, words, captions or voice. Its name ends in ${ex.auto_name === false ? "_raw" : "- Raw"}.` : "Nothing is on top of these clips, so they are already raw.";
  $("#xpMsg").textContent = state.api ? "" : "Export needs MixClip running: open it from its icon.";
  $("#xpStart").hidden = false; $("#xpStart").disabled = !ks.length || !state.api;
  $("#xpCancel").hidden = true; $("#xpOpen").hidden = true; $("#xpSettings").hidden = false;
}
function paintExportStatus(st) {
  const done = new Set(st.clips.map((c) => c.n)).size, raws = st.clips.length - done;   // clips, then the extra files beside them
  $("#xpRawRow").hidden = true;
  const frac = st.running ? (done + (st.n > done ? st.fraction : 0)) / Math.max(1, st.total) : 1;
  const plus = raws ? ` (+${raws} raw cop${raws > 1 ? "ies" : "y"})` : "";
  $("#xpSum").textContent = st.running ? `Exporting clip ${Math.max(st.n, 1)} of ${st.total}… ${Math.round(frac * 100)}%`
    : st.cancelled ? `Stopped. ${done} clip${done === 1 ? "" : "s"}${plus} finished.`
    : st.error ? st.error
    : st.ok ? `Done: ${done} clip${done === 1 ? "" : "s"}${plus}, all checked.` : `Finished with problems: see below.`;
  $("#xpOpts").innerHTML = st.folder ? `<dt>Folder</dt><dd>${escH(st.folder)}</dd>` + (st.encoder ? `<dt>Encoder</dt><dd>${st.encoder === "h264_nvenc" ? "graphics card" : "processor"}</dd>` : "") : "";
  const rows = st.clips.map((c) => `<li class="${c.problems.length ? "bad" : "good"}"><span class="xp-name">${escH(c.name)}</span><span class="mono dim">${c.raw && !c.problems.length ? "raw copy" : `${c.seconds}s`}</span>
    <span>${c.problems.length ? escH(c.problems.join("; ")) : "checked ✓"}</span></li>`);
  if (st.running && st.n > done) rows.push(`<li class="now"><span class="xp-name">${escH(st.name)}</span><span class="xp-bar"><i style="width:${Math.round(st.fraction * 100)}%"></i></span></li>`);
  $("#xpList").innerHTML = rows.join("");
  $("#xpMsg").textContent = st.messages.join(" ");
  $("#xpStart").hidden = st.running; $("#xpStart").textContent = "EXPORT AGAIN"; $("#xpStart").disabled = !kept().length;
  $("#xpCancel").hidden = !st.running; $("#xpOpen").hidden = st.running || !st.folder; $("#xpSettings").hidden = st.running;
}
async function pollExport() {
  clearTimeout(xpPoll);
  try {
    const st = await api("GET", "/api/export"); state.xp = st; paintExportStatus(st);
    if (st.running) xpPoll = setTimeout(pollExport, 500);
    else if (st.finished) toast(st.ok ? `Export done: ${st.total} clip${st.total === 1 ? "" : "s"}` : st.cancelled ? "Export stopped" : "Export finished with problems", st.ok ? "" : "info");
  } catch { xpPoll = setTimeout(pollExport, 1500); }
}
function openExport() {
  stopPlay(); $("#exportSheet").hidden = false; $("#xpStart").textContent = "START EXPORT";
  if (state.xp?.running) return pollExport();
  paintExportIdle();
  if (state.api) api("GET", "/api/export").then((st) => {   // what's in the folder now decides the next clip's number
    if ($("#exportSheet").hidden || state.xp?.running) return;
    state.xp = st; st.running ? pollExport() : paintExportIdle();
  }).catch(() => {});
}
function closeExport() { $("#exportSheet").hidden = true; document.activeElement?.blur(); }
function wireExport() {
  $("#xpClose").onclick = closeExport;
  $("#exportSheet").addEventListener("click", (e) => { if (e.target.id === "exportSheet") closeExport(); });
  $("#xpRaw").onchange = () => { setSetting("export.raw_copy", $("#xpRaw").checked); paintExportIdle(); };
  $("#xpSettings").onclick = () => { closeExport(); openSettings(); };
  $("#xpOpen").onclick = () => openFolder("last");
  $("#xpCancel").onclick = async () => { try { await api("POST", "/api/export/cancel", {}); $("#xpSum").textContent = "Stopping after this step…"; } catch {} };
  $("#xpStart").onclick = async () => {
    const specs = exportSpecs(); if (!specs.length) return;
    $("#xpStart").disabled = true;
    try { await flushSave(); await flushSettings(); if (state.saveStale) { staleNotice(); throw new Error("this set was changed in another window: reload first"); } state.xp = await api("POST", "/api/export", { clips: specs, job: state.setInfo?.job }); paintExportStatus(state.xp); pollExport(); }
    catch (e) { $("#xpMsg").textContent = `Couldn't start: ${e.message}.`; $("#xpStart").disabled = false; }
  };
}

/* ---------- sets: open another, add a video, watch it get ready ---------- */
const STEP_ORDER = [["audio", "Taking out the sound"], ["review", "Making the review copy"], ["songs", "Naming the songs (Shazam)"],
  ["keys", "Guessing the keys"], ["people", "Finding the people"], ["moments", "Finding the moments"], ["screen", "Building the screen"]];
const escH = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
let setsT = 0;
function paintSets() {
  const sets = state.sets || [], p = state.prep || {}, here = state.setInfo;
  $$("#setsSheet input[data-set]").forEach((el) => (el.checked = !!getPath(state.settings, el.dataset.set)));
  $("#setName").textContent = here ? here.name : "none";
  $("#setsClose").hidden = !!state.noSet;
  $("#setsSum").textContent = here?.ready && !state.noSet ? `Open: ${here.name}.` : sets.length ? "Pick a set, or add a new one." : "No sets yet. Add the first one below.";
  $("#setsList").innerHTML = sets.map((s) => {
    const st = !s.found ? "can't find its video or folder: is the drive plugged in?" : s.preparing ? "getting ready…" : s.queued ? "waiting its turn…"
      : s.ready ? `ready · ${s.kept} kept` : "not ready yet";
    const btns = [s.ready && !(s.current && !state.noSet) && s.found ? `<button type="button" class="btn btn-fill" data-act="open">OPEN</button>` : "",
      !s.ready && !s.preparing && s.found && !p.running ? `<button type="button" class="btn" data-act="prepare">GET READY</button>` : "",
      `<button type="button" class="btn" data-act="forget" data-tip="Takes it off this list only: its video and files stay">FORGET</button>`].join("");
    return `<li class="${s.current ? "here" : ""}" data-job="${escH(s.job)}"><span class="xp-name">${escH(s.name)}</span><span class="sets-st">${escH(st)}</span>${btns}</li>`;
  }).join("");
  $("#prepBox").hidden = !p.job;
  if (!p.job) return;
  $("#prepTitle").textContent = p.running ? `Getting ${p.name} ready` : p.ok ? `${p.name} is ready` : p.cancelled ? `${p.name}: stopped` : `${p.name}: didn't finish`;
  $("#prepList").innerHTML = STEP_ORDER.map(([name, label]) => {
    const s = p.steps?.[name] || { state: p.running ? "waiting" : "", fraction: 0 };
    const say = { done: "done ✓", skipped: "already done ✓", off: "switched off in Settings", failed: s.error || "failed",
      stopped: "stopped", waiting: "waiting", running: "" }[s.state] ?? "";
    return `<li class="${s.state}"><span class="xp-name">${escH(s.label || label)}</span>${s.state === "running"
      ? `<span class="xp-bar"><i style="width:${Math.round((s.fraction || 0) * 100)}%"></i></span><span class="mono dim">${Math.round((s.fraction || 0) * 100)}%</span>`
      : `<span class="dim">${escH(say)}</span>`}</li>`;
  }).join("");
  $("#prepMsg").textContent = [p.error, ...(p.warnings || [])].filter(Boolean).join(" · ");
  const mine = here && p.job === here.job;
  $("#prepStop").hidden = !p.running;
  $("#prepAgain").hidden = p.running || p.ok;
  $("#prepOpen").hidden = p.running || !p.ok || (mine && !state.noSet && !state.stale);
  $("#prepOpen").textContent = mine && !state.noSet ? "RELOAD TO SEE IT" : "OPEN IT";
}
async function watchSets() {
  clearTimeout(setsT);
  if (!state.api) return;
  const was = state.prep?.running;
  try { const r = await api("GET", "/api/sets"); state.sets = r.sets; state.prep = r.prepare; }
  catch { if (was || state.noSet) setsT = setTimeout(watchSets, 1500); return; }   // one failed check (the laptop slept) doesn't end the watch
  paintSets();
  if (state.prep.running) { setsT = setTimeout(watchSets, 1500); return; }
  if (was && state.prep.ok) {
    if (state.noSet && state.setInfo && state.prep.job === state.setInfo.job) return reloadSaved();
    if (state.setInfo && state.prep.job === state.setInfo.job) state.stale = true, paintSets(), toast("This set was brought up to date: reload to see it", "info");
  }
}
function openSets() { if (!state.noSet) stopPlay(); paintSets(); $("#setsSheet").hidden = false; $("#setsErr").textContent = ""; watchSets(); }
function closeSets() { if (state.noSet) return; $("#setsSheet").hidden = true; document.activeElement?.blur(); }
async function setsAction(act, job) {
  try {
    if (act === "open") { await flushSave(); await api("POST", "/api/sets/open", { job }); return location.reload(); }
    if (act === "prepare") { await api("POST", "/api/sets/prepare", { job }); return watchSets(); }
    if (act === "forget") {
      await api("POST", "/api/sets/forget", { job });
      if (state.setInfo?.job === job) return reloadSaved();
      toast("Taken off the list. Its video and files are untouched", "info"); return watchSets();
    }
  } catch (e) { $("#setsErr").textContent = e.message; }
}
async function addSet(video) {
  if ($("#setsAdd").disabled) return;                      // one at a time
  $("#setsPath").value = video; $("#setsErr").textContent = ""; $("#setsAdd").disabled = $("#setsBrowse").disabled = true;
  try {
    await flushSave(); await flushSettings();               // the server moves to the new set: this one's last change goes first
    const r = await api("POST", "/api/sets", { video });
    $("#setsPath").value = "";
    if (r.set.ready || !state.noSet) return reloadSaved();   // the server opened it: the page follows
    state.setInfo = r.set; watchSets();
  } catch (e) { $("#setsErr").textContent = e.message[0].toUpperCase() + e.message.slice(1) + "."; }
  finally { $("#setsAdd").disabled = $("#setsBrowse").disabled = false; }
}
// only MixClip's own window can learn a file's full path (tools/launch.pyw); a browser tab keeps the path box
const ownWindow = () => typeof window.pywebview?.api?.pick_video === "function";
async function browseVideo() {
  const b = $("#setsBrowse"); b.disabled = true;
  let video = null;
  try { video = await window.pywebview.api.pick_video(String(state.setInfo?.source || "").replace(/[^\\/]*$/, "")); }
  catch { $("#setsErr").textContent = "The file picker didn't open. Paste the video's path instead."; }
  finally { b.disabled = false; }
  if (video) addSet(video);
}
function dropVideo(video) {                                  // called by the window with the dropped file's path
  if ($("#setsSheet").hidden) openSets();
  if (video) addSet(video); else $("#setsErr").textContent = "Windows didn't say where that file is. Use BROWSE instead.";
}
function wireDrops() {
  const files = (e) => [...(e.dataTransfer?.types || [])].includes("Files"), veil = $("#dropVeil");
  let off = 0;
  // dragover repeats while a file is over the window: when it stops, the veil goes
  addEventListener("dragover", (e) => {
    if (!files(e)) return;
    e.preventDefault(); e.dataTransfer.dropEffect = state.api ? "copy" : "none"; veil.hidden = !state.api;
    clearTimeout(off); off = setTimeout(() => { veil.hidden = true; }, 400);
  });
  addEventListener("drop", (e) => {
    if (!files(e)) return;
    e.preventDefault(); veil.hidden = true;                  // or the window would leave MixClip and play the file
    if (!state.api) return;
    if (!ownWindow()) { openSets(); $("#setsErr").textContent = "A browser tab can't see where a file is. Paste its path, or drop it on the MixClip icon."; }
    else if (e.dataTransfer.files.length > 1) toast("One video at a time: adding the first", "info");
  });
  const show = () => { $("#setsBrowse").hidden = !ownWindow(); };
  addEventListener("pywebviewready", show); show();
}
function wireSets() {
  $("#setsBtn").onclick = openSets;
  $("#setsClose").onclick = closeSets;
  $("#setsSheet").addEventListener("click", (e) => {
    if (e.target.id === "setsSheet") return closeSets();
    const b = e.target.closest("button[data-act]");
    if (b) setsAction(b.dataset.act, b.closest("li").dataset.job);
  });
  $("#setsAdd").onclick = () => addSet($("#setsPath").value.trim());
  $("#setsPath").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#setsAdd").click(); e.stopPropagation(); });
  $("#setsBrowse").onclick = browseVideo;
  // the two steps a new set can do without, here too: before the first set there is no Settings page to find them on
  $$("#setsSheet input[data-set]").forEach((el) => el.addEventListener("change", () => { setPath(state.settings, el.dataset.set, el.checked); storeSettings(); }));
  wireDrops();
  $("#prepStop").onclick = () => api("POST", "/api/prepare/cancel", {}).then(watchSets)   // {}: the engine refuses a POST that isn't JSON
    .catch((e) => { $("#setsErr").textContent = `Couldn't stop it: ${e.message}.`; });
  $("#prepAgain").onclick = () => setsAction("prepare", state.prep.job);
  $("#prepOpen").onclick = () => (state.setInfo?.job === state.prep.job ? reloadSaved() : setsAction("open", state.prep.job));
}

// the installed app's engine stops by itself soon after the last window closes: each window says hello with its own id
// (the app window's id comes from its launcher), keeps pinging, and says bye when it goes
const WINDOW_ID = new URLSearchParams(location.search).get("w") || (crypto.randomUUID?.() || String(Math.random()).slice(2));
let pingLost = false;
const ping = () => fetch(`/api/ping?w=${encodeURIComponent(WINDOW_ID)}`, { cache: "no-store" }).then((r) => { if (!r.ok) throw 0; pingLost = false; }).catch(() => {
  if (!pingLost) toast("MixClip's engine isn't answering: close this window and open MixClip again from its icon", "info");
  pingLost = true;
});
ping(); setInterval(ping, 30000);
addEventListener("pagehide", () => fetch("/api/bye", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ w: WINDOW_ID }) }).catch(() => {}));

function showLoadError(why) {
  $("main")?.setAttribute("inert", "");
  document.body.insertAdjacentHTML("beforeend", `<div class="keysheet load-err" role="alertdialog" aria-label="MixClip couldn't open the set">
    <div class="keysheet-card"><div class="keysheet-head"><span class="label">MIXCLIP COULDN'T OPEN THE SET</span></div>
    <p>${escH(why[0].toUpperCase() + why.slice(1))}.</p>
    <p class="dim">Click TRY AGAIN. If it keeps happening, close this window and open MixClip again from its icon; the details are in
    MixClip's log (paste %LOCALAPPDATA%\\MixClip\\logs into File Explorer).</p>
    <button type="button" class="btn" id="loadAgain">TRY AGAIN</button></div></div>`);
  $("#loadAgain").onclick = () => location.reload();
  $("#loadAgain").focus();
}

(async () => {
  await load();
  if (state.loadError) return showLoadError(state.loadError);
  wireSets();
  if (!state.noSet && !state.moments.length) {
    state.noSet = true; $("main")?.setAttribute("inert", ""); openSets();
    $("#setsErr").textContent = `MixClip found nothing to clip in ${state.setInfo?.name || "this set"}: no drops, stops, blends or crowd moments. `
      + "Open another set, or check the video has its sound.";
    return;
  }
  if (state.noSet) { $("main")?.setAttribute("inert", ""); openSets(); if (state.setsNote) $("#setsErr").textContent = state.setsNote; return; }
  $(".set-title").textContent = state.setInfo?.name || "";
  paintSets();
  wire(); wireVoice(); wireDevices();
  document.fonts?.ready.then(() => { placeHl($("#modeSeg")); });
  if (!state.found) toast("MixClip found no moments in this set by itself. Make your own: + NEW CLIP, then click the waveform", "info");
  if (state.xp?.running) openExport();
  drawWave(); renderSongs(); renderAll(); setMode("focus"); fitViews();
})();
