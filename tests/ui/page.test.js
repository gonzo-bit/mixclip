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
