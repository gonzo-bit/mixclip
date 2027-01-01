// The review screen's own code (ui/app.js, ui/voice.js), run in Node against a stand-in page and engine (harness.js).
// From the 2026-12-14 audit; test_ui_page.py runs it with the rest of the tests.
const { test } = require("node:test"), assert = require("node:assert/strict");
const boot = require("./harness.js");
const ok = async () => [200, {}];
const KEPT = { inBars: 8, outBars: 16, cropX: 0.5, state: "kept", fade: true, loud: true };
const KEY = "mixclip-proto-v1:J:/night.mixclip";
const json = (t, code) => JSON.parse(t.run(`JSON.stringify(${code})`) ?? "null");

// ---- saving ----
test("saves go one at a time, newest last, and never look like another window's", async () => {
  let disk = { saved: 1000, v: 2, m: {} }, n = 0, now = 0, most = 0;
  const put = async (d) => {
    most = Math.max(most, ++now);
    if (++n === 1) await new Promise((r) => setTimeout(r, 700));
    now--;
    if (disk.saved > (d.base ?? 0)) return [409, { error: "this set was changed in another window, so" }];
    disk = d; return [200, {}];
  };
  const t = await boot({ review: disk, put });
  t.run("decide('kept')"); await t.wait(400); t.run("decide('kept')"); await t.wait(350); t.run("decide('kept')"); await t.wait(1300);
  assert.equal(most, 1); assert.ok(!t.run("state.saveStale")); assert.equal(Object.keys(disk.m).length, 3);
});
test("another window's newer save stops this one, says so for good, and sets its own list aside", async () => {
  const t = await boot({ review: { saved: 1000, v: 2, m: {} }, put: async () => [409, { error: "this set was changed in another window" }] });
  t.run("decide('kept')"); await t.wait(500);
  assert.ok(t.run("state.saveStale")); assert.match(t.q("#noticeText").textContent, /another MixClip window/); assert.equal(t.q("#notice").hidden, false);
  assert.ok(JSON.parse(t.store[KEY + ":aside"]).m["drop@40.00"]); assert.equal(t.store[KEY], undefined);
});
test("a list left in this browser never goes over what another window saved since", async () => {
  const mine = { v: 2, saved: 3000, base: 1000, m: { "drop@40.00": KEPT } }, theirs = { v: 2, saved: 2000, m: { "drop@120.00": KEPT } };
  const t = await boot({ review: theirs, put: ok, local: { [KEY]: JSON.stringify(mine) } });
  await t.wait(400);
  assert.deepEqual(json(t, "kept().map((m)=>m.time)"), [120]); assert.ok(!t.calls.includes("PUT /api/review")); assert.ok(t.store[KEY + ":aside"]);
});
test("a list that never reached the disk is saved from this browser's copy", async () => {
  let disk; const mine = { v: 2, saved: 3000, base: 1000, m: { "drop@40.00": KEPT } };
  const t = await boot({ review: { v: 2, saved: 1000, m: {} }, put: async (d) => { disk = d; return [200, {}]; }, local: { [KEY]: JSON.stringify(mine) } });
  await t.wait(400); assert.ok(disk.m["drop@40.00"]);
});
test("a damaged copy in the browser doesn't stop the set from opening", async () => {
  const t = await boot({ review: { v: 2, saved: 1, m: { "drop@40.00": KEPT } }, put: ok, local: { [KEY]: "{broken" } });
  assert.equal(t.run("kept().length"), 1);
});
test("decisions on moments a new analysis no longer has stay in the file", async () => {
  let disk; const t = await boot({ review: { v: 2, saved: 1, m: { "blend@99.00": { ...KEPT, who: "mine" }, "drop@7.00": { state: "new", inBars: 8 } } }, put: async (d) => { disk = d; return [200, {}]; } });
  t.run("decide('kept')"); await t.wait(400);
  assert.equal(disk.m["blend@99.00"].who, "mine"); assert.equal(Object.keys(disk.m).length, 2);
});
test("a new default length is saved for the kept clips it changes, and undo doesn't bring the old one back", async () => {
  let disk; const t = await boot({ put: async (d) => { disk = d; return [200, {}]; } });
  t.run("decide('kept')"); await t.wait(400); t.run("setSetting('clips.before',16)"); await t.wait(700);
  assert.equal(disk.m["drop@40.00"].inBars, 16);
  t.run("undo()"); assert.equal(t.run("state.moments[0].inBars"), 16); assert.ok(!t.run("isTouched(state.moments[0])"));
});
test("a setting changed while the last one is being saved stays changed", async () => {
  let n = 0; const sv = [];
  const t = await boot({ put: ok, other: { "PUT /api/settings": async (b) => { sv.push(b.export.end_card); if (++n === 1) await new Promise((r) => setTimeout(r, 500)); return [200, { settings: b, export_folder: "x" }]; } } });
  t.run("setSetting('export.quality','small')"); await t.wait(400); t.run("setSetting('export.end_card',true)"); await t.wait(1000);
  assert.equal(t.run("state.settings.export.end_card"), true); assert.equal(sv.at(-1), true);
});
test("a backup from another set is refused", async () => {
  const t = await boot({ put: ok }); t.run("decide('kept')");
  t.q("#restoreFile").fire("change", { target: { files: [{ text: async () => JSON.stringify({ v: 2, set: "Other Night", m: { "drop@999.00": KEPT } }) }], value: "" } });
  await t.wait(50);
  assert.equal(t.run("kept().length"), 1); assert.match(t.toasts.at(-1), /Other Night/);
});
test("when MixClip has moved to another set, an idle window follows it", async () => {
  const t = await boot({ put: ok, other: { "GET /api/sets": async () => [200, { sets: [], prepare: {}, current: "J:/two.mixclip" }] } });
  await t.run("checkSet()"); assert.ok(t.calls.includes("RELOAD"));
  const u = await boot({ put: ok, other: { "GET /api/sets": async () => [200, { sets: [], prepare: {}, current: "J:/two.mixclip" }] } });
  u.q("#capSheet").hidden = false; await u.run("checkSet()");
  assert.ok(!u.calls.includes("RELOAD")); assert.match(u.q("#noticeText").textContent, /another set/);
});

// ---- voice and captions ----
const VOICE = { "POST /api/voice": async () => [200, { file: "voice/b.wav", len: 4 }], "POST /api/transcribe": async () => [200, { lines: [{ text: "NEW", s: 0, e: 1, words: [] }] }] };
test("a new recording replaces the captions made from the old one, and keeps their look", async () => {
  const t = await boot({ put: ok, other: VOICE });
  t.run("cur().voice={file:'voice/a.wav',len:3,at:5,mode:'any',lead:0};cur().caps={lines:[{text:'OLD TAKE',s:5,e:8,words:[]}],style:{font:'tanker'},place:[0.5,0.2],fromVoice:true}");
  await t.run("uploadVoice(0,'x','recording')"); await t.wait(50);
  assert.deepEqual(json(t, "cur().caps.lines.map((l)=>l.text)"), ["NEW"]); assert.equal(t.run("cur().caps.style.font"), "tanker"); assert.deepEqual(json(t, "cur().caps.place"), [0.5, 0.2]);
});
test("captions you typed are never replaced by themselves", async () => {
  let go; const t = await boot({ put: ok, other: { ...VOICE, "POST /api/transcribe": () => new Promise((r) => (go = () => r([200, { lines: [{ text: "heard", s: 0, e: 1, words: [] }] }]))) } });
  const p = t.run("uploadVoice(0,'x','recording')"); await t.wait(30);
  t.run("changeClip(0,'captions edited',m=>{m.caps={lines:[{text:'MINE',s:0,e:3,words:[]}],style:{},place:null,fromVoice:false}})"); go(); await p; await t.wait(30);
  assert.deepEqual(json(t, "cur().caps.lines.map((l)=>l.text)"), ["MINE"]);
});
test("the preview shows the same caption line as the export when two overlap", async () => {
  const t = await boot({ put: ok }), at = (s) => t.run(`(lineAt({caps:{lines:[{text:"first",s:1,e:3},{text:"second",s:2,e:4}]}},${s})||{text:null}).text`);
  assert.deepEqual([0.5, 1.5, 2.5, 3.5, 4.5].map(at), [null, "first", "second", "second", null]);
});
test("a caption line added at the clip's end is kept", async () => {
  const t = await boot({ put: ok });
  t.run("globalThis.L=clipLen(cur());cur().caps={lines:[{text:'one',s:0,e:L,words:[]}],style:{},place:null};openCapSheet()");
  t.q("#capAdd").onclick(); t.run("VC.edit.at(-1).text='my new words';closeCapSheet(true)");
  const ls = json(t, "cur().caps.lines"); assert.deepEqual(ls.map((l) => l.text), ["one", "my new words"]); assert.ok(ls[1].e - ls[1].s >= 1);
});
test("the export is told when the music comes back up", async () => {
  const t = await boot({ put: ok }); t.run("cur().voice={file:'voice/a.wav',len:3,at:0,mode:'start',lead:0};cur().state='kept'");
  assert.equal(json(t, "exportSpecs()")[0].voice.back, 4);
});
const MIC = `navigator.mediaDevices={getUserMedia:async()=>{const tr={stop(){},addEventListener(t,f){if(t==='ended')globalThis.UNPLUG=f}};return{getTracks:()=>[tr],getAudioTracks:()=>[tr]}}};globalThis.MediaRecorder=window.MediaRecorder=class{static isTypeSupported(){return true}constructor(){globalThis.REC=this;this.mimeType="audio/webm"}start(){}stop(){}};
 globalThis.AudioContext=class{createAnalyser(){return{getFloatTimeDomainData(){}}}createMediaStreamSource(){return{connect(){}}}close(){return Promise.resolve()}}`;
test("a microphone that's unplugged ends the recording and says so", async () => {
  const t = await boot({ put: ok }); t.run(MIC); await t.run("toggleRecord()"); assert.ok(t.run("!!VC.rec"));
  t.run("UNPLUG()"); assert.ok(!t.run("!!VC.rec")); assert.match(t.toasts.at(-1), /microphone/i);
});
test("while recording, the music stays out of the microphone", async () => {
  const t = await boot({ put: ok }); t.run(MIC); await t.run("toggleRecord()");
  t.run("setVolume(0.5);startPlay(0)"); assert.equal(t.run("V.focus.muted"), true);
  let stopped = 0; t.doc.click.forEach((f) => f({ target: { closest: () => null }, preventDefault() {}, stopPropagation() { stopped++; } }));
  assert.equal(stopped, 1); assert.match(t.toasts.at(-1), /STOP/);
});

// ---- lengths, keys, the rest ----
test("EARLIER and LONGER never shorten a long clip, and stop at the set's ends", async () => {
  const t = await boot({ put: ok, moments: [{ type: "blend", time: 200, bpm: 120, bar: 100, in_bar: 21, out_bar: 181, score: 0.4, frame: "x", from_song: "a", to_song: "b" }, { type: "drop", time: 10, bpm: 120, bar: 5, in_bar: 0, out_bar: 21, score: 1, frame: "x" }] });
  t.run("nudge('in',-1);nudge('out',1)"); assert.deepEqual(json(t, "[cur().inBars,cur().outBars]"), [79, 81]);
  t.run("nudge('in',1)"); assert.equal(t.run("cur().inBars"), 78);
  t.run("select(1);cur().inBars=5;nudge('in',-1)"); assert.equal(t.run("cur().inBars"), 5); assert.match(t.toasts.at(-1), /set starts/);
});
test("BEFORE THE CLIP only takes the bars the set has", async () => {
  const t = await boot({ put: ok, moments: [{ type: "drop", time: 10, bpm: 120, bar: 5, in_bar: 0, out_bar: 21, score: 1, frame: "x" }] });
  t.run("cur().inBars=3;cur().voice={file:'voice/a.wav',len:9,at:0,mode:'start',lead:0};placeVoice('before')");
  assert.deepEqual(json(t, "[cur().inBars,cur().voice.lead]"), [5, 2]); assert.match(t.toasts.at(-1), /start of the set/);
});
test("N skips the kinds switched off in Settings, and Export says when it includes one", async () => {
  const t = await boot({ put: ok, settings: { show: { crowd: false } } });
  t.run("nextUndecided()"); assert.equal(t.run("cur().type"), "drop");
  t.run("state.moments[1].state='kept';paintExportIdle()"); assert.match(t.q("#xpSum").textContent, /switched off in Settings/);
});
test("keys wait until the mouse button is let go", async () => {
  const t = await boot({ put: ok }), fire = (k, e) => t.win[k].forEach((f) => f({ target: { matches: () => false, closest: () => null }, preventDefault() {}, button: 0, ...e }));
  fire("pointerdown"); fire("keydown", { key: "k" }); assert.equal(t.run("kept().length"), 0);
  fire("pointerup"); fire("keydown", { key: "k" }); assert.equal(t.run("kept().length"), 1);
});
test("a logo picked on a clip shows straight away", async () => {
  const t = await boot({ put: ok, other: { logos: [{ id: "neon", name: "Neon", w: 10, h: 10 }] } });
  assert.ok(!t.run("state.look.brand")); t.q("#clipLogo").fire("change", { target: { value: "id:neon" } }); assert.ok(t.run("state.look.brand"));
});
test("an export that's refused says why", async () => {
  const t = await boot({ put: ok, other: { "POST /api/export": async () => [409, { error: "this page still shows another set: reload it" }] } });
  t.run("decide('kept')"); await t.q("#xpStart").onclick(); assert.match(t.q("#xpMsg").textContent, /another set/);
});
test("a video of any shape: the frame covers what the export will cut", async () => {
  const t = await boot({ put: ok });
  assert.deepEqual(json(t, "cropBox(1600,900)").map(Math.round), [506, 900]);
  assert.deepEqual(json(t, "cropBox(900,1600)"), [900, 1600]);            // filmed upright: nothing to move, and no dividing by zero
  assert.deepEqual(json(t, "cropBox(900,2000)"), [900, 1600]);
  t.run("state.ar=9/16;setMode('adjust')"); t.q("#land").getBoundingClientRect = () => ({ left: 0, top: 0, width: 270, height: 480 });
  const c = t.q("#crop"); c.fire("pointerdown", { clientX: 0 }); c.fire("pointermove", { clientX: 20 }); c.fire("pointerup");
  assert.equal(t.run("cur().cropX"), 0.5);
});

// ---- your own clips ----
const CLICK = (t, sec) => { t.q(".timeline").getBoundingClientRect = () => ({ left: 0, top: 0, width: 400, height: 80 }); t.q(".timeline").fire("click", { clientX: sec }); };   // the stand-in set is 400 s long
test("a clip from scratch: click the waveform, and it's kept on the nearest bar and saved", async () => {
  let disk; const t = await boot({ put: async (d) => { disk = d; return [200, {}]; } });
  t.run("startPlacing()"); CLICK(t, 200.7); await t.wait(400);
  assert.deepEqual(json(t, "[cur().type,cur().time,cur().bar,cur().state,state.mode]"), ["own", 200, 100, "kept", "adjust"]);
  assert.deepEqual([disk.own.length, disk.own[0].time, Math.round(disk.own[0].bpm)], [1, 200, 120]); assert.equal(disk.m["own@200.00"].state, "kept");
  assert.equal(json(t, "exportSpecs()")[0].type, "own"); assert.ok(!t.run("state.placing"));
});
test("your own clips are there again after a reload, in time order", async () => {
  const t = await boot({ review: { v: 2, saved: 1, own: [{ time: 60, bpm: 120 }, { time: "x" }, { time: 9999, bpm: 120 }], m: { "own@60.00": { ...KEPT, inBars: 4 } } }, put: ok });
  assert.deepEqual(json(t, "visible().map((i)=>state.moments[i].time)"), [40, 60, 80, 120]); assert.equal(t.run("kept()[0].inBars"), 4);
  t.run("select(0);step(1)"); assert.equal(t.run("cur().time"), 60);
});
test("undo takes a new clip away again, redo brings it back", async () => {
  const t = await boot({ put: ok }); t.run("startPlacing()"); CLICK(t, 200); t.run("undo()");
  assert.equal(t.run("kept().length"), 0); assert.ok(t.run("!cur().gone")); assert.equal(json(t, "reviewDoc().own").length, 0);
  t.run("undo(true)"); assert.equal(t.run("cur().time"), 200); assert.equal(t.run("kept().length"), 1);
});
test("your own clip moves by bars, stops at the set's ends, and can be removed", async () => {
  const t = await boot({ put: ok }); t.run("startPlacing()"); CLICK(t, 200); t.run("moveClip(8)");
  assert.deepEqual(json(t, "[cur().time,cur().bar]"), [216, 108]); t.run("moveClip(-500)"); assert.equal(t.run("cur().bar"), 0); t.run("moveClip(500)"); assert.equal(t.run("cur().bar"), 199);
  t.run("removeClip()"); assert.equal(t.run("kept().length"), 0); assert.ok(!json(t, "reviewDoc().m")["own@398.00"]); assert.notEqual(t.run("cur().type"), "own");
  t.run("select(0);moveClip(1)"); assert.equal(t.run("cur().time"), 40);      // the ones MixClip found stay where they are
});
test("placing where there's already a moment opens that one", async () => {
  const t = await boot({ put: ok }); t.run("startPlacing()"); CLICK(t, 80.3);
  assert.equal(t.run("cur().type"), "crowd"); assert.equal(t.run("state.moments.length"), 3);
});
test("CLEAR ALL and a backup put your own clips right too", async () => {
  const t = await boot({ put: ok }); t.run("startPlacing()"); CLICK(t, 200); const doc = JSON.stringify(json(t, "reviewDoc()"));
  t.q("#setClear").onclick(); assert.equal(t.run("state.moments.filter(shown).length"), 3);
  t.q("#restoreFile").fire("change", { target: { files: [{ text: async () => doc }], value: "" } }); await t.wait(50);
  assert.deepEqual(json(t, "kept().map((m)=>m.time)"), [200]);
});
test("a set where MixClip finds nothing still opens, on a clip of your own", async () => {
  const t = await boot({ put: ok, moments: [] }); assert.deepEqual(json(t, "[cur().type,cur().state]"), ["own", "new"]); assert.ok(!t.run("state.loadError"));
});

// ---- fonts, and the page without MixClip ----
const FONTS = (...keys) => ({ "GET /api/fonts": async () => [200, { style: { font: keys[0] }, fonts: keys.map((key) => ({ key, label: key, url: `x/${key}.ttf`, lh: 1.2, wide: 0.5 })) }] });
test("a font this computer doesn't have is shown as the one the export uses instead", async () => {
  const t = await boot({ put: ok, other: FONTS("russo", "anton") }); await t.wait(50);
  t.run("state.line={font:'nippo'};cur().caps={lines:[],style:{font:'tanker'}}");
  assert.deepEqual(json(t, "[lineLook().font,capStyle(cur()).font,allPresets().map((p)=>p.style.font)]"), ["russo", "russo", ["russo", "russo", "anton", "russo"]]);
  t.run("state.line={font:'anton'}"); assert.equal(t.run("lineLook().font"), "anton");
});
test("with your own fonts there, the looks keep them", async () => {
  const t = await boot({ put: ok, other: FONTS("nippo", "russo", "supreme", "tanker", "sharpie") }); await t.wait(50);
  assert.deepEqual(json(t, "[lineLook().font,...allPresets().map((p)=>p.style.font)]"), ["nippo", "nippo", "supreme", "tanker", "sharpie"]);
});
test("a page opened without MixClip says so", async () => {
  const t = await boot({ other: { "GET /api/state": async () => [404, {}] } });
  assert.match(t.run("state.loadError"), /isn't running/);
});

// ---- clips an AI model made ----
const AIC = (o = {}) => ({ id: "ai-1", rev: 1, time: 200, bpm: 120, inBars: 4, outBars: 6, cropX: 0.3, pan: [[192, 0.3], [198, 0.3], [198.01, 0.8]], followed: true, fade: true, loud: true,
  note: "Hood goes up", caps: { lines: [{ text: "HI", s: 0, e: 20, words: [] }], style: {}, place: [0.5, 0.6] }, ...o });
const AI = (list, job = "J:/night.mixclip") => ({ "GET /api/ai": async () => [200, { clips: list, job }] });
const AIM = "state.moments.find((m)=>m.ai)";
test("an AI's clip shows up undecided, says who made it, and saves nothing by itself", async () => {
  const t = await boot({ put: ok, other: AI([AIC()]) }); await t.wait(400);
  assert.deepEqual(json(t, `[label(${AIM}),${AIM}.state,${AIM}.inBars,${AIM}.outBars,${AIM}.caps.lines[0].text,hasMoves(${AIM}),shown(${AIM})]`), ["AI PICK", "new", 4, 6, "HI", true, true]);
  assert.match(t.run(`whatHappened(${AIM})`), /^Hood goes up\. Made by an AI/); assert.ok(!t.calls.includes("PUT /api/review"));
});
test("a clip that comes while the window is open is announced, once", async () => {
  const list = [], t = await boot({ put: ok, other: AI(list) });
  list.push(AIC()); await t.run("checkAi()"); await t.run("checkAi()");
  assert.equal(t.toasts.filter((x) => /from an AI/.test(x)).length, 1); assert.equal(t.run("state.moments.filter((m)=>m.ai).length"), 1);
});
test("an AI's change reaches a clip you haven't touched, and never one you have", async () => {
  for (const [yours, want] of [["", 9], ["m.state='kept'", 6], ["m.cropX=0.9", 6], ["m.outBars=7", 7]]) {
    const list = [AIC()], t = await boot({ put: ok, other: AI(list) });
    t.run(`{const m=${AIM};${yours}}`); list[0] = AIC({ rev: 2, outBars: 9 }); await t.run("checkAi()");
    assert.equal(t.run(`${AIM}.outBars`), want, yours);
  }
});
test("a kept AI clip comes back kept, and still yours, after a reload", async () => {
  let disk; const list = [AIC()], put = async (d) => { disk = d; return [200, {}]; }, t = await boot({ put, other: AI(list) });
  t.run(`state.sel=state.moments.indexOf(${AIM});decide('kept')`); await t.wait(400);
  list[0] = AIC({ rev: 3, outBars: 12 });
  const u = await boot({ review: disk, put: ok, other: AI(list) });
  assert.deepEqual(json(u, `[${AIM}.state,${AIM}.outBars,${AIM}.note,state.moments.filter((m)=>m.ai).length]`), ["kept", 6, "Hood goes up", 1]);
});
test("an undecided AI clip that was saved along with something else still takes the AI's change", async () => {
  let disk; const list = [AIC()], put = async (d) => { disk = d; return [200, {}]; }, t = await boot({ put, other: AI(list) });
  t.run("state.sel=0;decide('kept')"); await t.wait(400); list[0] = AIC({ rev: 2, outBars: 9 });
  const u = await boot({ review: disk, put: ok, other: AI(list) }); assert.equal(u.run(`${AIM}.outBars`), 9);
});
test("an AI clip you removed stays removed, and undo brings it back", async () => {
  let disk; const put = async (d) => { disk = d; return [200, {}]; }, t = await boot({ put, other: AI([AIC()]) });
  t.run(`state.sel=state.moments.indexOf(${AIM});removeClip()`); await t.wait(400); assert.deepEqual(disk.aiGone, ["ai-1"]);
  const u = await boot({ review: disk, put, other: AI([AIC({ rev: 5 })]) }); assert.equal(u.run("state.moments.some((m)=>m.ai)"), false);
  u.run("state.sel=0;decide('kept')"); await u.wait(400); assert.deepEqual(disk.aiGone, ["ai-1"]);
  t.run("undo()"); await t.wait(400); assert.deepEqual(disk.aiGone, []);
});
test("an AI clip never lands on a bar with your own clip, or from another set, and a bad list is ignored", async () => {
  const mine = { v: 2, saved: 1, own: [{ time: 200, bpm: 120 }], m: { "own@200.00": KEPT } };
  assert.equal((await boot({ review: mine, put: ok, other: AI([AIC()]) })).run("state.moments.some((m)=>m.ai)"), false);
  assert.equal((await boot({ put: ok, other: AI([AIC()], "J:/two.mixclip") })).run("state.moments.some((m)=>m.ai)"), false);
  assert.equal((await boot({ put: ok, other: AI([null, {}, { id: "x" }, AIC({ time: 9999 })]) })).run("state.moments.length"), 3);
});

// ---- looks: how the picture fills the frame ----
const FONT1 = { "GET /api/fonts": async () => [200, { style: { font: "russo" }, fonts: [{ key: "russo", label: "russo", url: "x/r.ttf", lh: 1.2, wide: 0.5 }] }] };
test("a look is chosen per clip, sent with the export, saved, and there again after a reload", async () => {
  let disk; const t = await boot({ put: async (d) => { disk = d; return [200, {}]; } });
  t.run("decide('kept');select(0);setClipLook('whole',false)"); await t.wait(400);
  assert.equal(disk.m["drop@40.00"].look, "whole"); assert.equal(json(t, "exportSpecs()")[0].look, "whole"); assert.equal(t.run("lookName(cur())"), "whole picture over blur");
  const u = await boot({ review: disk, put: ok }); assert.equal(u.run("lookOf(state.moments[0])"), "whole");
  u.run("select(0);setClipLook('whole',true)"); assert.equal(u.run("cur().look"), "whole-black");
  u.run("setClipLook('full',true)"); assert.equal(u.run("cur().look"), null); assert.equal(json(u, "exportSpecs()")[0].look, undefined);
});
test("a look on its own is saved, and undo and redo work on it", async () => {
  const t = await boot({ put: ok }); t.run("setClipLook('wide',true)"); assert.equal(json(t, "reviewDoc().m")["drop@40.00"].look, "wide-black");
  t.run("undo()"); assert.equal(t.run("lookOf(cur())"), "full"); assert.deepEqual(json(t, "reviewDoc().m"), {}); t.run("undo(true)"); assert.equal(t.run("cur().look"), "wide-black");
});
test("USE ON ALL KEPT CLIPS copies the look to the kept ones only, each its own undo step", async () => {
  const t = await boot({ put: ok }); t.run("state.moments[0].state=state.moments[1].state='kept';select(0);setClipLook('wide',false);lookOnAll()");
  assert.deepEqual(json(t, "state.moments.map(lookOf)"), ["wide", "wide", "full"]); assert.match(t.toasts.at(-1), /Wider picture over blur on 1 more/);
  t.run("undo()"); assert.deepEqual(json(t, "state.moments.map(lookOf)"), ["wide", "full", "full"]);
});
test("a backup brings looks back, and CLEAR ALL takes them off", async () => {
  const t = await boot({ put: ok }); t.run("decide('kept');select(0);setClipLook('wide',false)"); const doc = JSON.stringify(json(t, "reviewDoc()"));
  t.q("#setClear").onclick(); assert.equal(t.run("lookOf(state.moments[0])"), "full");
  t.run("state.moments[2].look='whole'");
  t.q("#restoreFile").fire("change", { target: { files: [{ text: async () => doc }], value: "" } }); await t.wait(50);
  assert.deepEqual(json(t, "state.moments.map(lookOf)"), ["wide", "full", "full"]);
});
test("a look this MixClip doesn't know shows and exports as full screen", async () => {
  const t = await boot({ review: { v: 2, saved: 1, m: { "drop@40.00": { ...KEPT, look: "sepia" } } }, put: ok });
  assert.equal(t.run("lookOf(state.moments[0])"), "full"); assert.equal(json(t, "exportSpecs()")[0].look, undefined);
});
test("the preview puts the picture and the words where the export does", async () => {
  const t = await boot({ put: ok, other: FONT1 }); await t.wait(50);
  const box = (look, ar) => json(t, `frontBox({look:'${look}'},${ar})`);
  assert.deepEqual(box("whole", 16 / 9), [0, 520, 1080, 608]); assert.deepEqual(box("wide-black", 16 / 9), [0, 270, 1080, 980]); assert.equal(box("full", 1), null);
  assert.deepEqual(box("whole", 9 / 16), [264, 270, 552, 980]);
  assert.deepEqual(json(t, "['whole','wide'].map((look)=>wordsBottom(frontBox({look},16/9)))"), [484, 1215]);
  assert.ok(Math.abs(t.run("wider(0.5,3840,2160)") - 0.5) < 1e-9); assert.equal(t.run("wider(0,3840,2160)"), 0); assert.equal(t.run("wider(0.3,900,1600)"), 0.5);
  const at = json(t, "capPlaced({look:'whole',caps:{place:null}},{text:'one line',s:0,e:2},{font:'russo',size:60,back:'outline'}).at");
  assert.ok(Math.abs(at[1] * 1920 - (484 - 36)) < 0.01);
  assert.deepEqual(json(t, "capPlaced({look:'whole',caps:{place:[0.2,0.3]}},{text:'one line',s:0,e:2},{font:'russo',size:60,back:'outline'}).at"), [0.2, 0.3]);
  assert.deepEqual(json(t, "capPlaced({caps:{place:null}},{text:'one line',s:0,e:2},{font:'russo',size:60,back:'outline'}).at"), [0.5, 0.68]);
});
test("an AI's look arrives with its clip, and changing it by hand makes the clip yours", async () => {
  const list = [AIC({ look: "whole", caps: null })], t = await boot({ put: ok, other: AI(list) });
  assert.equal(t.run(`lookOf(${AIM})`), "whole"); assert.ok(!t.run(`aiYours(${AIM})`));
  list[0] = AIC({ rev: 2, look: "wide" }); await t.run("checkAi()"); assert.equal(t.run(`lookOf(${AIM})`), "wide");
  t.run(`state.sel=state.moments.indexOf(${AIM});setClipLook('wide',true)`); assert.ok(t.run(`aiYours(${AIM})`));
  list[0] = AIC({ rev: 3, look: "full" }); await t.run("checkAi()"); assert.equal(t.run(`lookOf(${AIM})`), "wide-black");
});
test("an AI clip saved before there were looks doesn't look changed by hand", async () => {
  // the code MixClip gave this very clip on 2026-12-30, before looks
  const t = await boot({ put: ok, other: AI([AIC()]) }); await t.wait(50);
  assert.equal(t.run(`aiSig(${AIM})`), "pbehob"); assert.equal(t.run(`{const m={...${AIM},look:null};aiSig(m)}`), "pbehob");
});
test("an AI's words follow the look you pick, unless they were given a place", async () => {
  const t = await boot({ put: ok, other: AI([AIC()]) }), pick = (s) => t.run(`state.sel=state.moments.indexOf(${AIM});setClipLook('${s}',false)`);
  pick("whole"); assert.equal(json(t, `${AIM}.caps.place`), null); pick("full"); assert.deepEqual(json(t, `${AIM}.caps.place`), [0.5, 0.6]);
  t.run(`${AIM}.caps={...${AIM}.caps,place:[0.5,0.3]}`); pick("wide"); assert.deepEqual(json(t, `${AIM}.caps.place`), [0.5, 0.3]);
});

// ---- the review copy (2027-01-01: on another computer, play was dead right after the first set got ready) ----
test("each player asks for the set's own video, under an address no earlier answer can match", async () => {
  const t = await boot();
  for (const v of ["V.focus", "V.adjust", "V.wall"]) assert.equal(t.run(`${v}.src`), "/media/review.mp4?v=s1");
  assert.ok(!t.run("state.noVideo"));
});
test("a player that fails asks again, and play stays on", async () => {
  const t = await boot();
  t.q("#focusVideo").fire("error"); await t.wait(400);
  assert.ok(!t.run("state.noVideo")); assert.equal(t.q("#focusVideo").src, "/media/review.mp4?v=s1&r=1"); assert.ok(!t.q("#focusVideo").hidden);
  t.q("#focusVideo").fire("loadedmetadata"); t.q("#focusVideo").fire("error"); await t.wait(400);
  assert.equal(t.q("#focusVideo").src, "/media/review.mp4?v=s1&r=1");   // it had loaded, so the count starts again
});
test("a player that keeps failing says the video wouldn't load, not that there is none", async () => {
  const t = await boot();
  for (const ms of [400, 700, 1000]) { t.q("#focusVideo").fire("error"); await t.wait(ms); }
  assert.ok(!t.run("state.noVideo"));
  t.q("#focusVideo").fire("error");
  assert.ok(t.run("state.noVideo")); t.run("startPlay(0)");
  assert.match(t.toasts.at(-1), /wouldn't load/); assert.doesNotMatch(t.toasts.at(-1), /No review copy/);
});
test("a set with no review copy asks for no video and says so on play", async () => {
  const t = await boot({ set: { review_copy: false, review_stamp: "" } });
  assert.ok(!t.q("#focusVideo").src); assert.ok(t.run("state.noVideo")); t.run("startPlay(0)");
  assert.match(t.toasts.at(-1), /No review copy/);
});

// ---- a first set getting ready (2027-01-01 audit: things that froze the Sets page on someone else's computer) ----
const J = "J:/night.mixclip";
const setRow = (o = {}) => ({ name: "night", source: "J:/night.mp4", job: J, ready: false, found: true, kept: 0, preparing: true, queued: false, current: true, ...o });
const RUNNING = { running: true, job: J, name: "night", steps: { audio: { state: "running", fraction: 0.4 } }, ok: false, cancelled: false, error: "", warnings: [] };
const DONE = { ...RUNNING, running: false, ok: true };
const firstSet = (sets) => ({ put: ok, set: { ready: false }, stSets: [setRow()], stPrep: RUNNING, other: { "GET /api/sets": sets } });
test("STOP while a set gets ready reaches the engine, and says so if it can't", async () => {
  const t = await boot(firstSet(async () => [200, { sets: [setRow()], prepare: RUNNING, current: J }]));
  t.hdrs.length = 0; t.q("#prepStop").onclick(); await t.wait(30);
  const post = t.hdrs.find((h) => h[0] === "POST" && h[1] === "/api/prepare/cancel");
  assert.equal(JSON.parse(post[2])["Content-Type"], "application/json");   // the engine refuses any other POST
  const u = await boot({ ...firstSet(async () => [200, { sets: [setRow()], prepare: RUNNING, current: J }]), });
  u.run(`api = async (m, p) => { if (p === "/api/prepare/cancel") throw new Error("it is saving a step"); return { sets: [], prepare: {} }; }`);
  u.q("#prepStop").onclick(); await u.wait(30);
  assert.match(u.q("#setsErr").textContent, /saving a step/);
});
for (const [what, bad] of [["an error from the engine", [500, { error: "x" }]], ["a dropped connection", "__NET__"]]) {
  test(`a first set still opens by itself after ${what} during getting ready`, async () => {
    let n = 0;
    const t = await boot(firstSet(async () => (++n === 2 ? bad : [200, { sets: [setRow()], prepare: n > 2 ? DONE : RUNNING, current: J }])));
    await t.wait(5200);
    assert.ok(n >= 3); assert.ok(t.calls.includes("RELOAD"));
  });
}
test("coming back to the window brings the Sets page up to date", async () => {
  let back = false;
  const row = () => setRow({ preparing: false, ready: true, found: back });
  const t = await boot({ put: ok, set: { ready: false }, stSets: [row()], stPrep: {}, other: { "GET /api/sets": async () => [200, { sets: [row()], prepare: {}, current: J }] } });
  await t.wait(100);
  assert.match(t.q("#setsList").innerHTML, /can't find/);
  back = true;                                   // the drive is plugged in again
  for (const f of t.win.focus || []) await f();
  await t.wait(200);
  assert.doesNotMatch(t.q("#setsList").innerHTML, /can't find/); assert.match(t.q("#setsList").innerHTML, /data-act="open"/);
});
test("a set whose files can't be read says so, with TRY AGAIN, instead of a dead screen", async () => {
  const t = await boot({ put: ok, other: { "GET set/peaks.json": async () => [404, "__HTML__"] } });
  await t.wait(100);
  assert.equal(t.q("#setsSheet").hidden, false); assert.match(t.q("#setsErr").textContent, /couldn't read night's files/);
});
test("the people scan keeps being watched after a failed check", async () => {
  let n = 0;
  const t = await boot({ put: ok, other: { "GET /api/people": async () => (++n === 2 ? [500, {}] : [200, { state: n > 2 ? "done" : "scanning", fraction: 0.37, error: "" }]) } });
  await t.wait(6500);
  assert.equal(t.run("state.people.state"), "done");
});
