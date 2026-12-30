/* MixClip review screen: voiceover and captions for a clip.
   Loaded before app.js and called from it. A clip's voice is {file, len, at, mode, lead}: a WAV in the set's voice
   folder (recorded here or picked from a file), where it starts in the clip, and which preset placed it. Its captions
   are {lines, style, place, fromVoice}: lines in clip seconds, each with its words' times when they came from the
   voice. The preview draws the same layout captions.py writes for libass (1080x1920 units, the fonts' own line
   heights), and plays the voice with the music turned down under it until the next bar line, as voice.py mixes it. */

const VC = { fonts: [], byKey: {}, rec: null, dev: {}, presets: [] };
const DEV_STORE = "mixclip-devices", CAPSTYLE_STORE = "mixclip-cap-style", PRESET_STORE = "mixclip-cap-presets";
const CAP_PLACE = [0.5, 0.68], CAP_USABLE = 0.84 * 1080, DUCK = 0.25, DUCK_RAMP = 0.12;
const BUILT_IN_PRESETS = [   // the first is the default look; each takes the first of its fonts there is (once they're known)
  { name: "Classic box", fonts: ["nippo", "russo"], style: { font: "russo", color: "#F4EAE0", size: 64, back: "box", backColor: "#07060A", backOpacity: 0.88, mode: "line", hi: "#FF5A1F" } },
  { name: "Snap bar", fonts: ["supreme", "poppins"], style: { font: "poppins", color: "#FFFFFF", size: 56, back: "bar", backColor: "#000000", backOpacity: 0.55, mode: "line", hi: "#FFE14D" } },
  { name: "Big outline, word by word", fonts: ["tanker", "anton"], style: { font: "anton", color: "#FFFFFF", size: 96, back: "outline", backColor: "#000000", backOpacity: 1, mode: "word", hi: "#FFE14D" } },
  { name: "Marker", fonts: ["sharpie", "knewave"], style: { font: "knewave", color: "#FFFFFF", size: 80, back: "shadow", backColor: "#000000", backOpacity: 0.6, mode: "line", hi: "#FF5A1F" } },
];
// a font that isn't on this computer is shown as the one the export uses instead (captions.default_font)
const withFont = (st) => (!VC.fonts.length || VC.byKey[st.font] ? st : { ...st, font: VC.font });
const capStyle = (m) => withFont({ ...BUILT_IN_PRESETS[0].style, ...(m.caps?.style || {}) });
const lastStyle = () => { try { return { ...BUILT_IN_PRESETS[0].style, ...JSON.parse(localStorage.getItem(CAPSTYLE_STORE) || "{}") }; } catch { return { ...BUILT_IN_PRESETS[0].style }; } };
const rgba = (hex, a) => `rgba(${parseInt(hex.slice(1, 3), 16)},${parseInt(hex.slice(3, 5), 16)},${parseInt(hex.slice(5, 7), 16)},${a})`;
const secs = (x) => `${(Math.round(x * 10) / 10).toFixed(1)} s`;

/* ---------- layout, as captions.py ---------- */
function capMaxChars(st) { const f = VC.byKey[st.font]; return Math.max(8, Math.floor(CAP_USABLE / (st.size * (f?.wide || 0.55)))); }
function capRows(text, max) {
  const out = [];
  for (const w of text.split(/\s+/).filter(Boolean)) { if (out.length && out[out.length - 1].length + 1 + w.length <= max) out[out.length - 1] += " " + w; else out.push(w); }
  return out.length ? out : [""];
}
// the rows a line takes, and the middle of them: its own place, or where the clip's look has its words (captions.ass_document)
function capPlaced(m, line, st) {
  const box = frontBox(m), said = timedWords(line).map((w) => w.w).join(" "), max = capMaxChars(st);
  const rows = capRows(said, box && said === said.toUpperCase() ? Math.max(8, Math.floor(max / 1.2)) : max);
  if (m.caps.place || !box) return { rows, at: m.caps.place || CAP_PLACE };
  const pad = { box: st.size * 0.22, bar: st.size * 0.3 }[st.back] || 0, half = rows.length * st.size * (VC.byKey[st.font]?.lh || 1.2) / 2 + pad;
  return { rows, at: [0.5, Math.max(270 + half, wordsBottom(box) - half) / 1920] };
}
function timedWords(line) {
  const text = line.text.replace(/\s+/g, " ").trim().split(" ").filter(Boolean), ws = line.words || [];
  if (ws.length && ws.length === text.length) return text.map((t, i) => ({ w: t, s: ws[i].s, e: ws[i].e }));
  const step = (line.e - line.s) / Math.max(1, text.length);
  return text.map((t, i) => ({ w: t, s: line.s + i * step, e: line.s + (i + 1) * step }));
}
function lineAt(m, ct) {
  const ls = [...(m.caps?.lines || [])].sort((a, b) => a.s - b.s);
  if (ct == null) return ls[0] || null;
  const l = ls.filter((l) => l.s <= ct).pop();   // one line at a time: a new one takes over, as captions.py shown_lines
  return l && ct < l.e ? l : null;
}
function paintCaps(m = cur(), ct = null) {
  const ov = $("#capOv"), box = $("#capBox"), bar = $("#capBar");
  if (!ov || !m) return;
  const line = m.caps ? lineAt(m, ct) : null;
  ov.hidden = !line || !VC.fonts.length;
  if (ov.hidden) return;
  const st = capStyle(m), f = VC.byKey[st.font] || { lh: 1.2 }, sc = $("#focusVert").clientWidth / 1080;
  const { rows, at: [cx, cy] } = capPlaced(m, line, st), fs = st.size * f.lh, words = timedWords(line);
  let idx = words.length - 1;
  if (st.mode === "word" && ct != null) { idx = 0; words.forEach((w, i) => { if (i === 0 || w.s <= ct) idx = i; }); }
  let k = 0;
  box.innerHTML = rows.map((r) => {
    const n = r.split(" ").length, html = words.slice(k, k + n).map((w, j) => {
      const i = k + j, cls = st.mode !== "word" ? "" : i === idx ? "now" : i > idx ? "later" : "";
      return `<span class="${cls}">${escH(w.w)}</span>`;
    }).join(" ");
    k += n; return `<span class="crow">${html}</span>`;
  }).join("<br>");
  const back = rgba(st.backColor, st.backOpacity);
  Object.assign(box.style, { fontFamily: `"cap-${st.font}"`, fontSize: `${st.size * sc}px`, lineHeight: `${fs * sc}px`, color: st.color,
    textShadow: st.back === "shadow" ? `${Math.max(2, st.size * 0.06) * sc}px ${Math.max(2, st.size * 0.06) * sc}px 0 ${back}` : "none" });
  if (!box.classList.contains("drag")) { box.style.left = `${cx * 1080 * sc}px`; box.style.top = `${cy * 1920 * sc}px`; }
  VC.capAt = [cx, cy];   // a drag starts from here
  box.style.setProperty("--hi", st.hi);
  box.style.setProperty("--stroke", st.back === "outline" ? `${2 * Math.max(2, st.size * 0.07) * sc}px` : "0px");
  box.style.setProperty("--stroke-c", back);
  box.style.setProperty("--box", st.back === "box" ? back : "transparent");
  box.style.setProperty("--pad", st.back === "box" ? `${st.size * 0.22 * sc}px` : "0px");
  box.classList.toggle("boxed", st.back === "box");
  bar.hidden = st.back !== "bar";
  if (!bar.hidden) {
    const bh = rows.length * fs + 2 * st.size * 0.3;
    Object.assign(bar.style, { top: `${(cy * 1920 - bh / 2) * sc}px`, height: `${bh * sc}px`, background: back });
  }
}

/* ---------- the voice in the preview ---------- */
function duckSpan(m) {
  const vo = m.voice, len = clipLen(m), end = vo.at + vo.len, n = m.inBars + m.outBars;
  for (let k = 0; k <= n; k++) { const t = clipTime(m, k) - clipStart(m); if (t >= end - 1e-3) return [vo.at, Math.min(len, t)]; }
  return [vo.at, len];
}
function voiceTick(m, t) {
  const ct = t - clipStart(m), a = $("#voiceAudio"), v = video();
  if (state.mode === "focus") { paintCaps(m, ct); paintStrip(m, ct); }
  if (VC.rec || !v) return;
  const vo = m.voice;
  if (!vo || state.mode !== "focus") { if (!a.paused) a.pause(); return; }
  const want = ct - vo.at;
  if (want >= 0 && want < vo.len) {
    if (a.dataset.f !== vo.file) { a.src = `/set/${vo.file}`; a.dataset.f = vo.file; }
    a.volume = state.volume; a.muted = state.muted || state.hoverPlay;
    if (a.paused || Math.abs(a.currentTime - want) > 0.2) a.currentTime = want;
    if (a.paused) a.play().catch(() => {});
  } else if (!a.paused) a.pause();
  const [d0, d1] = duckSpan(m), down = Math.min(Math.max(0, (ct - (d0 - DUCK_RAMP)) / DUCK_RAMP), Math.max(0, (d1 + DUCK_RAMP - ct) / DUCK_RAMP), 1);
  v.volume = state.volume * (1 - (1 - DUCK) * down);
}
function voiceStop() {
  const a = $("#voiceAudio"); if (a && !a.paused) a.pause();
  for (const v of Object.values(V)) if (v) v.volume = state.volume;
  if (state.mode === "focus" && state.moments?.length) { paintCaps(); paintStrip(cur(), null); }
}

/* ---------- changing a clip's voice or captions (one undo step each) ---------- */
function changeClip(i, label, fn) {
  const m = state.moments[i], before = snap(i), inBefore = m.inBars;
  fn(m); save(); record(i, before, `${label} at ${fmt(m.time)}`);
  if (i === state.sel) { if (m.inBars !== inBefore) renderAll(); else { paintVoice(); paintCaps(); if (lookOf(m) !== "full") paintLook(); } }
}
function shiftCaps(m, d) {
  if (!m.caps?.fromVoice || !d) return;
  m.caps = { ...m.caps, lines: m.caps.lines.map((l) => ({ ...l, s: +(l.s + d).toFixed(3), e: +(l.e + d).toFixed(3),
    words: (l.words || []).map((w) => ({ ...w, s: +(w.s + d).toFixed(3), e: +(w.e + d).toFixed(3) })) })) };
}
function placeVoice(mode) {
  const m = cur(); if (!m.voice) return;
  changeClip(state.sel, { start: "voice over the start", before: "voice before the clip", any: "voice placed" }[mode], (m) => {
    const vo = { ...m.voice }, oldAt = vo.at;
    if (vo.mode === "before" && mode !== "before" && vo.lead) { m.inBars = Math.max(1, m.inBars - vo.lead); vo.lead = 0; }
    if (mode === "before" && vo.mode !== "before") {
      const want = Math.ceil(vo.len / barSec(m) - 1e-6);
      vo.lead = Math.max(0, Math.min(want, barsBefore(m) - m.inBars)); m.inBars += vo.lead;
      if (vo.lead < want) toast("This clip is close to the start of the set, so there isn't room for the whole voice before it: it runs on into the clip", "info");
    }
    vo.mode = mode; if (mode !== "any") vo.at = 0;
    m.voice = vo; shiftCaps(m, vo.at - oldAt);
  });
}
function setVoiceFile(i, file, len) {
  changeClip(i, state.moments[i].voice ? "voice replaced" : "voice added", (m) => {
    if (m.voice?.mode === "before" && m.voice.lead) m.inBars = Math.max(1, m.inBars - m.voice.lead);
    m.voice = { file, len, at: 0, mode: "start", lead: 0 };
    if (m.caps?.fromVoice) m.caps = null;   // they were the old recording's words
  });
}
function removeVoice() {
  const m = cur(); if (!m.voice) return;
  changeClip(state.sel, "voice taken off", (m) => {
    if (m.voice.mode === "before" && m.voice.lead) m.inBars = Math.max(1, m.inBars - m.voice.lead);
    m.voice = null; if (m.caps) m.caps = { ...m.caps, fromVoice: false };
  });
}
async function uploadVoice(i, b64, name) {
  $("#vRecLine").textContent = "Saving the recording…";
  try {
    const r = await api("POST", "/api/voice", { data: b64, name, job: state.setInfo?.job });
    const old = state.moments[i].caps;
    setVoiceFile(i, r.file, r.len);
    toast(`Voice added to the clip at ${fmt(state.moments[i].time)} (${secs(r.len)})`, "info");
    if (!state.moments[i].caps) makeCaps(i, true, old || {});
  } catch (e) { if (e.status === 409) movedNotice(); toast(e.status === 409 ? "Not saved: another set is open now" : e.message || "Couldn't save the recording", "info"); }
  paintVoice();
}
const toB64 = (blob) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1] || ""); r.onerror = no; r.readAsDataURL(blob); });

/* ---------- recording ---------- */
async function toggleRecord() {
  if (VC.rec) return stopRecording();
  if (VC.starting) return;   // still asking for the microphone: a second press mustn't start a second recorder
  VC.starting = true;
  try { await startRecording(); } finally { VC.starting = false; }
}
async function startRecording() {
  if (!state.api) return toast("Recording needs MixClip running: open it from its icon", "info");
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return toast("This browser can't record here", "info");
  let stream;
  try {
    const want = (id) => navigator.mediaDevices.getUserMedia({ audio: { deviceId: id ? { exact: id } : undefined,
      echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    try { stream = await want(VC.dev.mic); }
    catch (e) {   // the microphone picked in Settings is unplugged: use the computer's own
      if (!VC.dev.mic || !["NotFoundError", "OverconstrainedError"].includes(e.name)) throw e;
      stream = await want(null); toast("The microphone picked in Settings isn't plugged in: recording with the default one", "info");
    }
  } catch (e) {
    return toast(e.name === "NotAllowedError" ? "MixClip isn't allowed to use the microphone: allow it in Windows' Settings, Privacy, Microphone (in a browser, from its address bar)"
      : ["NotFoundError", "OverconstrainedError"].includes(e.name) ? "No microphone found: plug one in, or pick another in Settings (P)"
        : `Can't use the microphone: ${e.message}`, "info");
  }
  const type = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported?.(t)) || "";
  const rec = new MediaRecorder(stream, type ? { mimeType: type } : {}), chunks = [];
  const ctx = new AudioContext(), an = ctx.createAnalyser(); an.fftSize = 1024;
  ctx.createMediaStreamSource(stream).connect(an);
  const buf = new Float32Array(an.fftSize), r = { rec, stream, ctx, i: state.sel, t0: performance.now(), raf: 0, cancel: false };
  VC.rec = r;
  rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  rec.onstop = async () => {
    if (r.cancel || !chunks.length) { paintVoice(); return; }
    uploadVoice(r.i, await toB64(new Blob(chunks, { type: rec.mimeType || "audio/webm" })), "recording");
  };
  const meter = () => {
    an.getFloatTimeDomainData(buf); let pk = 0; for (const x of buf) pk = Math.max(pk, Math.abs(x));
    const el = $("#vMeter i"); if (el) { el.style.width = `${Math.min(100, Math.sqrt(pk) * 100)}%`; el.classList.toggle("hot", pk > 0.9); }
    const s = (performance.now() - r.t0) / 1000;
    $("#vRecLine").textContent = `Recording ${clock(s)}: the clip plays without sound so you can time it. V or STOP to finish, Esc to throw it away.`;
    if (s > 120) return stopRecording();
    r.raf = requestAnimationFrame(meter);
  };
  stream.getAudioTracks?.().forEach((tr) => tr.addEventListener("ended", () => {   // unplugged, or taken by another app
    if (VC.rec !== r) return;
    stopRecording(); toast("The microphone stopped, so the recording ended there: what it heard is on the clip", "info");
  }));
  rec.start(250); meter();
  startPlay(state.sel); const v = video(); if (v) v.muted = true;
  paintVoice();
}
function stopRecording(cancel = false) {
  const r = VC.rec; if (!r) return;
  VC.rec = null; r.cancel = cancel;
  cancelAnimationFrame(r.raf);
  try { r.rec.stop(); } catch {}
  r.stream.getTracks().forEach((t) => t.stop()); r.ctx.close().catch(() => {});
  stopPlay(); applyVolume();
  if (cancel) toast("Recording thrown away", "info");
  paintVoice();
}
async function pickVoiceFile(file) {
  if (!file) return;
  if (file.size > 40e6) return toast("That file is too big for a clip's voice (40 MB at most)", "info");
  uploadVoice(state.sel, await toB64(file), file.name);
}

/* ---------- captions ---------- */
async function makeCaps(i = state.sel, quiet = false, look = state.moments[i].caps || {}) {
  const m = state.moments[i];
  if (!m.voice) return toast("Record or pick a voice first, or type the captions", "info");
  $("#capNote").textContent = "Listening to your voice (on this computer)…";
  const file = m.voice.file;
  try {
    const r = await api("POST", "/api/transcribe", { file: m.voice.file, job: state.setInfo?.job });
    $("#capNote").textContent = "";
    if (!r.lines.length) { toast("No words heard in that recording", "info"); paintVoice(); return; }
    if (m.voice?.file !== file) { paintVoice(); return; }   // the voice was taken off or recorded again meanwhile
    if (quiet && m.caps) { toast("You've written captions meanwhile, so those stay. MAKE FROM VOICE replaces them", "info"); paintVoice(); return; }
    const at = m.voice.at, sh = (x) => +(x + at).toFixed(3);
    changeClip(i, "captions made from the voice", (m) => {
      m.caps = { lines: r.lines.map((l) => ({ text: l.text, s: sh(l.s), e: sh(l.e), words: l.words.map((w) => ({ w: w.w, s: sh(w.s), e: sh(w.e) })) })),
        style: m.caps?.style || look.style || lastStyle(), place: m.caps?.place || look.place || null, fromVoice: true };
    });
    toast(quiet ? "Captions made from your voice: check the words (C to edit)" : "Captions made from your voice", "info");
  } catch (e) { $("#capNote").textContent = ""; toast(e.message || "Couldn't make captions", "info"); paintVoice(); }
}
function setCapStyle(patch, label) {
  const m = cur(); if (!m.caps) return;
  const style = { ...capStyle(m), ...patch };
  localStorage.setItem(CAPSTYLE_STORE, JSON.stringify(style));
  const before = snap(state.sel);
  m.caps = { ...m.caps, style }; save(); record(state.sel, before, `${label} at ${fmt(m.time)}`, `capstyle:${Object.keys(patch).join()}`);
  paintVoice(); paintCaps();
}
function allPresets() { return [...BUILT_IN_PRESETS, ...VC.presets]; }
function saveLook() {
  const m = cur(); if (!m.caps) return;
  const name = (prompt("Name this caption look:", "") || "").trim().slice(0, 40); if (!name) return;
  VC.presets = [...VC.presets.filter((p) => p.name !== name), { name, style: capStyle(m) }];
  localStorage.setItem(PRESET_STORE, JSON.stringify(VC.presets)); paintVoice(); toast(`Look saved: ${name}`, "info");
}
function lookOnAllKept() {
  const st = capStyle(cur()), ks = kept().filter((m) => m.caps && m !== cur());
  if (!ks.length) return toast("No other kept clip has captions yet", "info");
  ks.forEach((m) => { const i = state.moments.indexOf(m), before = snap(i); m.caps = { ...m.caps, style: { ...st } }; record(i, before, `caption look copied at ${fmt(m.time)}`); });
  save(); toast(`This look is now on ${ks.length} more kept clip${ks.length === 1 ? "" : "s"}`, "info");
}

/* the line editor: every line's words and times, changed together as one undo step */
function openCapSheet() {
  const m = cur(); stopPlay();
  const lines = m.caps?.lines?.length ? m.caps.lines : [{ text: "", s: 0, e: Math.min(3, +clipLen(m).toFixed(1)), words: [] }];
  VC.edit = lines.map((l) => ({ ...l })); VC.editSel = state.sel; VC.editHist = { undo: [], redo: [] };
  paintCapSheet(); $("#capSheet").hidden = false; $(".cap-t", $("#capLines"))?.focus();
}
function paintCapSheet() {
  $("#capLines").innerHTML = VC.edit.map((l, i) => `<div class="cap-line" data-i="${i}">
      <input class="cap-s" type="number" step="0.1" min="0" value="${(+l.s).toFixed(2)}" aria-label="starts (seconds into the clip)">
      <input class="cap-t" type="text" maxlength="200" spellcheck="true" value="${escH(l.text)}" aria-label="words">
      <input class="cap-e" type="number" step="0.1" min="0" value="${(+l.e).toFixed(2)}" aria-label="ends">
      <button type="button" class="btn cap-del" title="Take this line off">✕</button></div>`).join("");
  $("#capSheetNote").textContent = `Times are seconds into the clip (0 to ${clipLen(cur()).toFixed(1)}). Changing a word keeps the voice's timing when the number of words stays the same; otherwise its words are spread over the line.`;
}
// the editor's own undo: a copy of the lines before each change (typing inside a box keeps the box's own undo)
function capSnap() { readCapSheet(); VC.editHist.undo.push(VC.edit.map((l) => ({ ...l }))); VC.editHist.redo = []; }
function capUndo(redo) {
  readCapSheet();
  const from = redo ? VC.editHist.redo : VC.editHist.undo, to = redo ? VC.editHist.undo : VC.editHist.redo;
  if (!from.length) return toast(redo ? "Nothing to redo in the lines" : "Nothing to undo in the lines", "info");
  to.push(VC.edit.map((l) => ({ ...l }))); VC.edit = from.pop(); paintCapSheet(); $("#capSheet .keysheet-card")?.focus();
}
function capTyped(row) {   // a box left with changed words or times is one undo step
  const l = VC.edit[+row.dataset.i]; if (!l) return;
  const now = { text: $(".cap-t", row).value, s: +$(".cap-s", row).value || 0, e: +$(".cap-e", row).value || 0 };
  if (now.text === l.text && now.s === +l.s && now.e === +l.e) return;
  VC.editHist.undo.push(VC.edit.map((x) => ({ ...x }))); VC.editHist.redo = [];
  Object.assign(l, now);
}
function readCapSheet() {
  $$("#capLines .cap-line").forEach((row) => {
    const l = VC.edit[+row.dataset.i];
    l.text = $(".cap-t", row).value; l.s = +$(".cap-s", row).value || 0; l.e = +$(".cap-e", row).value || 0;
  });
}
function closeCapSheet(keep) {
  if (keep) {
    readCapSheet();
    const len = clipLen(state.moments[VC.editSel]), lines = VC.edit.filter((l) => l.text.trim()).map((l) => {
      let s = Math.max(0, Math.min(l.s, len)), e = Math.max(0, Math.min(l.e, len));
      if (e - s < 0.05) { s = Math.max(0, Math.min(s, len - 1)); e = Math.min(len, s + 1); }   // no time of its own: a second, never dropped
      return { ...l, text: l.text.trim().slice(0, 200), s, e };
    }).sort((a, b) => a.s - b.s);
    changeClip(VC.editSel, lines.length ? "captions edited" : "captions taken off", (m) => {   // the clip it was opened on
      m.caps = lines.length ? { lines, style: m.caps?.style || lastStyle(), place: m.caps?.place || null, fromVoice: !!m.caps?.fromVoice } : null;
    });
  }
  $("#capSheet").hidden = true; document.activeElement?.blur();
}

/* ---------- the card ---------- */
function paintStrip(m, ct) {
  const s = $("#vStrip"); if (!s || !m) return;
  const len = clipLen(m), n = m.inBars + m.outBars;
  if (s.dataset.k !== `${mkey(m)}:${n}:${len.toFixed(2)}`) {
    s.dataset.k = `${mkey(m)}:${n}:${len.toFixed(2)}`;
    s.querySelectorAll(".vtick").forEach((e) => e.remove());
    for (let k = 1; k < n; k++) s.insertAdjacentHTML("afterbegin", `<i class="vtick ${k === m.inBars ? "mom" : ""}" style="left:${((clipTime(m, k) - clipStart(m)) / len) * 100}%"></i>`);
  }
  const blk = $("#vBlock"), duck = $("#vDuck");
  blk.hidden = duck.hidden = !m.voice;
  if (m.voice && !blk.classList.contains("drag")) {
    const [d0, d1] = duckSpan(m);
    Object.assign(blk.style, { left: `${(m.voice.at / len) * 100}%`, width: `${Math.min(100, (m.voice.len / len) * 100)}%` });
    Object.assign(duck.style, { left: `${(d0 / len) * 100}%`, width: `${((d1 - d0) / len) * 100}%` });
  }
  $("#vHead").style.left = ct == null ? "-10px" : `${(ct / len) * 100}%`;
}
function paintVoice() {
  if (!state.moments?.length || !$("#voiceCard")) return;
  const m = cur(), vo = m.voice, recording = !!VC.rec;
  $("#vRec").textContent = recording ? "■ STOP" : "● RECORD";
  $("#vRec").classList.toggle("on", recording);
  $("#vMeter").hidden = !recording;
  $("#vPick").disabled = $("#vRemove").disabled = recording;
  $("#vRemove").disabled = recording || !vo;
  if (!recording) $("#vRecLine").textContent = vo ? `Voice: ${secs(vo.len)}${vo.mode === "before" ? `, the clip starts ${vo.lead} bar${vo.lead === 1 ? "" : "s"} earlier for it` : ""}. Space plays the clip with it.`
    : state.api ? "No voice on this clip. Record over it (V), or pick a recording from your phone." : "Voice needs MixClip running: open it from its icon.";
  $$("#vWhere button").forEach((b) => { b.disabled = !vo || recording; b.setAttribute("aria-pressed", String(!!vo && vo.mode === b.dataset.v)); });
  $("#vNote").textContent = vo ? (vo.mode === "any" ? "Drag your voice along the strip. The music is low under it and back up on the next bar line." : "Drag your voice along the strip to put it anywhere.") : "";
  paintStrip(m, null);
  const caps = m.caps, st = capStyle(m), off = !caps || recording;
  $("#capMake").disabled = !vo || recording; $("#capEdit").textContent = caps ? "EDIT WORDS" : "TYPE CAPTIONS";
  $("#capNone").disabled = !caps;
  $$("#capStyle select, #capStyle input, #capStyle button").forEach((el) => (el.disabled = off));
  const ps = allPresets(), match = ps.findIndex((p) => JSON.stringify({ ...BUILT_IN_PRESETS[0].style, ...p.style }) === JSON.stringify(st));
  $("#capPreset").innerHTML = `<option value="">${match < 0 ? "Your own look" : "Looks"}</option>` + ps.map((p, i) => `<option value="${i}" ${i === match ? "selected" : ""}>${escH(p.name)}</option>`).join("");
  if (!$("#capFont").options.length) $("#capFont").innerHTML = VC.fonts.map((f) => `<option value="${f.key}">${escH(f.label)}</option>`).join("");
  $("#capFont").value = st.font;
  $$("#capMode button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === st.mode)));
  $$("#capBack button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === st.back)));
  $("#capColor").value = st.color.toLowerCase(); $("#capBackColor").value = st.backColor.toLowerCase(); $("#capHi").value = st.hi.toLowerCase();
  $("#capOp").value = Math.round(st.backOpacity * 100); $("#capSize").value = st.size; $("#capSizeVal").textContent = st.size;
  $("#capHi").disabled = off || st.mode !== "word";
  $("#capBackColor").disabled = $("#capOp").disabled = off || st.back === "none";
  $("#capPlace").disabled = off || !caps?.place; $("#capPlace").textContent = lookOf(m) === "full" ? "BACK TO THE MIDDLE" : "BACK TO ITS PLACE";
  if (!$("#capNote").textContent.startsWith("Listening")) $("#capNote").textContent = !caps ? (vo ? "MAKE FROM VOICE turns your voice into captions on this computer, or type your own." : "Type captions, or record a voice and make them from it.")
    : `${caps.lines.length} line${caps.lines.length === 1 ? "" : "s"}. Drag them on the frame to move them.`;
}
function wireVoice() {
  try { VC.dev = JSON.parse(localStorage.getItem(DEV_STORE) || "{}") || {}; } catch { VC.dev = {}; }
  try { VC.presets = JSON.parse(localStorage.getItem(PRESET_STORE) || "[]") || []; } catch { VC.presets = []; }
  if (state.api) api("GET", "/api/fonts").then((r) => {
    VC.fonts = r.fonts; VC.byKey = Object.fromEntries(r.fonts.map((f) => [f.key, f]));
    VC.font = r.style?.font;
    if (r.fonts.length) { LINE_DEFAULT.font = VC.font; BUILT_IN_PRESETS.forEach((p) => (p.style.font = p.fonts.find((k) => VC.byKey[k]) || VC.font)); }
    const css = r.fonts.map((f) => `@font-face{font-family:"cap-${f.key}";src:url("${f.url}");font-display:block}`).join("");
    document.head.insertAdjacentHTML("beforeend", `<style id="capFonts">${css}</style>`);
    Promise.all(r.fonts.map((f) => document.fonts?.load(`40px "cap-${f.key}"`))).finally(() => { paintVoice(); paintCaps(); paintLook(); });
  }).catch(() => {});
  applySink();
  $("#vRec").onclick = () => toggleRecord();
  $("#vPick").onclick = () => $("#vFile").click();
  $("#vFile").onchange = (e) => { pickVoiceFile(e.target.files[0]); e.target.value = ""; };
  $("#vRemove").onclick = () => removeVoice();
  $$("#vWhere button").forEach((b) => (b.onclick = () => placeVoice(b.dataset.v)));
  $("#capMake").onclick = () => makeCaps();
  $("#capEdit").onclick = () => openCapSheet();
  $("#capNone").onclick = () => changeClip(state.sel, "captions taken off", (m) => { m.caps = null; });
  $("#capPreset").onchange = (e) => { if (e.target.value === "") return; const p = allPresets()[+e.target.value]; if (p) setCapStyle({ ...BUILT_IN_PRESETS[0].style, ...p.style }, `caption look: ${p.name}`); };
  $("#capSaveLook").onclick = () => saveLook();
  $("#capAll").onclick = () => lookOnAllKept();
  $("#capPlace").onclick = () => changeClip(state.sel, "captions back to the middle", (m) => { m.caps = { ...m.caps, place: null }; });
  $("#capFont").onchange = (e) => setCapStyle({ font: e.target.value }, "caption font");
  $$("#capMode button").forEach((b) => (b.onclick = () => setCapStyle({ mode: b.dataset.v }, b.dataset.v === "word" ? "captions word by word" : "captions line by line")));
  $$("#capBack button").forEach((b) => (b.onclick = () => setCapStyle({ back: b.dataset.v }, "caption backdrop")));
  $("#capColor").oninput = (e) => setCapStyle({ color: e.target.value.toUpperCase() }, "caption colour");
  $("#capBackColor").oninput = (e) => setCapStyle({ backColor: e.target.value.toUpperCase() }, "caption backdrop colour");
  $("#capHi").oninput = (e) => setCapStyle({ hi: e.target.value.toUpperCase() }, "caption highlight");
  $("#capOp").oninput = (e) => setCapStyle({ backOpacity: +e.target.value / 100 }, "caption backdrop");
  $("#capSize").oninput = (e) => setCapStyle({ size: +e.target.value }, "caption size");
  $("#capSheetDone").onclick = () => closeCapSheet(true);
  $("#capSheetCancel").onclick = () => closeCapSheet(false);
  $("#capAdd").onclick = () => { capSnap(); const last = VC.edit[VC.edit.length - 1], len = clipLen(cur()), s = last ? Math.max(0, Math.min(last.e, len - 2)) : 0; VC.edit.push({ text: "", s, e: Math.min(len, s + 2), words: [] }); paintCapSheet(); $$("#capLines .cap-t").pop()?.focus(); };
  $("#capLines").addEventListener("click", (e) => { const b = e.target.closest(".cap-del"); if (!b) return; capSnap(); VC.edit.splice(+b.closest(".cap-line").dataset.i, 1); paintCapSheet(); $("#capSheet .keysheet-card")?.focus(); });
  $("#capLines").addEventListener("change", (e) => { const row = e.target.closest(".cap-line"); if (row) capTyped(row); });
  $("#capSheet").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); closeCapSheet(false); } if (e.key === "Enter" && e.ctrlKey) closeCapSheet(true); });
  // drag the voice along the strip
  const blk = $("#vBlock"); let vd = null;
  blk.addEventListener("pointerdown", (e) => {
    const m = cur(); if (!m.voice || VC.rec) return;
    e.preventDefault(); blk.setPointerCapture(e.pointerId);
    vd = { sx: e.clientX, at: m.voice.at, w: $("#vStrip").getBoundingClientRect().width, len: clipLen(m), moved: false };
    blk.classList.add("drag");
  });
  blk.addEventListener("pointermove", (e) => {
    if (!vd) return; const m = cur();
    vd.next = Math.max(0, Math.min(vd.len - 0.2, vd.at + ((e.clientX - vd.sx) / vd.w) * vd.len));
    if (Math.abs(e.clientX - vd.sx) > 2) vd.moved = true;
    blk.style.left = `${(vd.next / vd.len) * 100}%`;
    $("#vRecLine").textContent = `Voice starts ${secs(vd.next)} into the clip`;
  });
  const vEnd = () => {
    if (!vd) return; blk.classList.remove("drag");
    if (vd.moved) { const at = +vd.next.toFixed(2); changeClip(state.sel, "voice moved", (m) => {
      const old = m.voice.at;
      if (m.voice.mode === "before" && m.voice.lead) m.inBars = Math.max(1, m.inBars - m.voice.lead);
      m.voice = { ...m.voice, at, mode: "any", lead: 0 }; shiftCaps(m, at - old);
    }); }
    vd = null; paintVoice();
  };
  blk.addEventListener("pointerup", vEnd); blk.addEventListener("pointercancel", vEnd);
  // drag the captions on the frame
  const box = $("#capBox"); let cd = null;
  box.addEventListener("click", (e) => e.stopPropagation());
  box.addEventListener("pointerdown", (e) => {
    e.stopPropagation(); e.preventDefault(); box.setPointerCapture(e.pointerId);
    const sc = $("#focusVert").clientWidth / 1080, [cx, cy] = VC.capAt || CAP_PLACE;
    cd = { sx: e.clientX, sy: e.clientY, x: cx * 1080, y: cy * 1920, sc, u: screenZoom() * sc, moved: false }; box.classList.add("drag");
  });
  box.addEventListener("pointermove", (e) => {
    if (!cd) return;
    const dx = (e.clientX - cd.sx) / cd.u, dy = (e.clientY - cd.sy) / cd.u;
    if (Math.abs(dx) + Math.abs(dy) > 2) cd.moved = true;
    cd.nx = Math.max(0, Math.min(1080, cd.x + dx)); cd.ny = Math.max(0, Math.min(1920, cd.y + dy));
    box.style.left = `${cd.nx * cd.sc}px`; box.style.top = `${cd.ny * cd.sc}px`;
    if (!$("#capBar").hidden) $("#capBar").style.transform = `translateY(${(cd.ny - cd.y) * cd.sc}px)`;
  });
  const cEnd = () => {
    if (!cd) return; box.classList.remove("drag"); $("#capBar").style.transform = "";
    if (cd.moved) changeClip(state.sel, "captions moved", (m) => { m.caps = { ...m.caps, place: [+(cd.nx / 1080).toFixed(4), +(cd.ny / 1920).toFixed(4)] }; });
    cd = null; paintCaps();
  };
  box.addEventListener("pointerup", cEnd); box.addEventListener("pointercancel", cEnd);
  navigator.mediaDevices?.addEventListener?.("devicechange", () => { if (!$("#settingsSheet").hidden) paintDevices(); });
}

/* ---------- microphone and speakers (Settings): this browser's own choice, kept in it ---------- */
async function paintDevices() {
  const mic = $("#setMic"), out = $("#setOut");
  if (!mic) return;
  if (!navigator.mediaDevices?.enumerateDevices) { $("#setVoiceNote").textContent = "This browser can't list microphones."; return; }
  const ds = await navigator.mediaDevices.enumerateDevices();
  const mics = ds.filter((d) => d.kind === "audioinput"), outs = ds.filter((d) => d.kind === "audiooutput");
  const named = mics.some((d) => d.label);
  const opt = (d, i, what) => `<option value="${escH(d.deviceId)}">${escH(d.label || `${what} ${i + 1}`)}</option>`;
  mic.innerHTML = `<option value="">The computer's default</option>` + mics.filter((d) => d.deviceId !== "default").map((d, i) => opt(d, i, "Microphone")).join("");
  mic.value = VC.dev.mic && mics.some((d) => d.deviceId === VC.dev.mic) ? VC.dev.mic : "";
  const canOut = "setSinkId" in HTMLMediaElement.prototype;
  out.innerHTML = `<option value="">The computer's default</option>` + outs.filter((d) => d.deviceId !== "default").map((d, i) => opt(d, i, "Speakers")).join("");
  out.value = VC.dev.out && outs.some((d) => d.deviceId === VC.dev.out) ? VC.dev.out : "";
  out.disabled = !canOut;
  $("#setMicAllow").hidden = named;
  $("#setVoiceNote").textContent = (named ? `${mics.length} microphone${mics.length === 1 ? "" : "s"} found. A mic you plug in shows up here by itself.`
    : "Names show once the browser may use the microphone: SHOW NAMES asks it.") + (canOut ? "" : " This browser can't choose where sound plays: it uses the computer's default.");
}
function applySink() {
  if (!("setSinkId" in HTMLMediaElement.prototype)) return;
  [...Object.values(V), $("#voiceAudio")].filter(Boolean).forEach((el) => el.setSinkId(VC.dev.out || "").catch(() => {}));
}
function wireDevices() {
  $("#setMic").onchange = (e) => { VC.dev.mic = e.target.value; localStorage.setItem(DEV_STORE, JSON.stringify(VC.dev)); $("#setSaved").textContent = "Saved in this browser"; };
  $("#setOut").onchange = (e) => { VC.dev.out = e.target.value; localStorage.setItem(DEV_STORE, JSON.stringify(VC.dev)); applySink(); $("#setSaved").textContent = "Saved in this browser"; };
  $("#setMicAllow").onclick = async () => {
    try { const s = await navigator.mediaDevices.getUserMedia({ audio: true }); s.getTracks().forEach((t) => t.stop()); }
    catch { $("#setVoiceNote").textContent = "MixClip wasn't allowed to use the microphone: allow it in Windows' Settings, Privacy, Microphone (in a browser, from its address bar)."; return; }
    paintDevices();
  };
}
