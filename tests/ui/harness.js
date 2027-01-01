const fs=require("fs"),vm=require("vm");
// A stand-in page and engine for the review screen's real code: boot() loads ui/voice.js and ui/app.js on a set with
// three moments and returns handles to run code in it, fire events and see what it saved (written for the 2026-12-14 audit).
const P=require("path").join(__dirname,"..","..","/");
function mk(sel){const cls=new Set();const L={};const e={_sel:sel,style:{setProperty(){}},dataset:{},hidden:/Sheet|keysheet/.test(sel),children:[],options:[],value:"",textContent:"",innerHTML:"",clientWidth:270,clientHeight:480,offsetWidth:270,offsetHeight:20,offsetTop:0,paused:true,currentTime:0,readyState:0,volume:1,
 classList:{add:c=>cls.add(c),remove:c=>cls.delete(c),toggle:(c,f)=>f?cls.add(c):cls.delete(c),contains:c=>cls.has(c)},
 addEventListener(t,f){(L[t]??=[]).push(f)},fire(t,ev={}){(L[t]||[]).forEach(f=>f({target:e,preventDefault(){},stopPropagation(){},pointerId:1,...ev}))},
 append(){},prepend(){},after(){},remove(){},focus(){},blur(){},click(){},setAttribute(){},getAttribute(){return null},insertAdjacentHTML(){},setPointerCapture(){},scrollIntoView(){},scrollTo(){},
 querySelector:()=>null,querySelectorAll:()=>[],closest:()=>null,matches:()=>false,pause(){},play(){return Promise.resolve()},getContext:()=>new Proxy({},{get:()=>()=>{},set:()=>true}),
 getBoundingClientRect:()=>({left:0,top:0,width:270,height:480,bottom:480,right:270})};return e}
module.exports=async function boot({review=null,local={},put,other={},moments,bars,settings={},set={},stSets,stPrep}={}){
 const docL={};const hdrs=[];const els={},store={...local},toasts=[],calls=[],win={};const g={};
 const q=s=>els[s]??=mk(s);
 const doc={querySelector:q,querySelectorAll:()=>[],addEventListener:(t,f)=>{(docL[t]??=[]).push(f)},createElement:t=>{const e=mk(t);return e},documentElement:{},head:mk("head"),body:mk("body"),activeElement:null,fonts:null};
 const M=moments||[{type:"drop",time:40,bpm:120,bar:20,in_bar:12,out_bar:36,score:1,frame:"x"},{type:"crowd",time:80,bpm:120,bar:40,in_bar:32,out_bar:48,score:1,frame:"x",hands:3,visual_only:true},{type:"drop",time:120,bpm:120,bar:60,in_bar:52,out_bar:76,score:1,frame:"x"}];
 const B=bars||Array.from({length:200},(_,i)=>i*2);
 const job="J:/night.mixclip",S=JSON.parse(JSON.stringify({export:{width:1080,height:1920,quality:"high",encoder:"auto",fade_beats:1,loudness:true,lufs:-14,true_peak:-1.5,folder:"",end_card:false,brand_corner:"tl",brand_size:"m",auto_name:true,raw_copy:false},clips:{before:8,after:16,follow:"calm"},screen:{show:{drop:true,rewind:true,blend:true,crowd:true},hover_preview:true,advance_after_decide:true},people:{auto:true},songs:{auto:true}}));
 Object.assign(S.screen.show,settings.show||{});
 const R=(s,o)=>({ok:s<400,status:s,statusText:"x",json:async()=>{if(o==="__HTML__")throw new SyntaxError("Unexpected token <");return JSON.parse(JSON.stringify(o))}});
 const ctx={console,setTimeout,clearTimeout,setInterval:()=>0,requestAnimationFrame:()=>1,cancelAnimationFrame(){},performance,URLSearchParams,URL,Blob,location:{protocol:"http:",search:"",reload(){calls.push("RELOAD")}},crypto,document:doc,
  localStorage:{getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=String(v)},removeItem:k=>{delete store[k]}},getComputedStyle:()=>({getPropertyValue:()=>"#ff0000",rowGap:"0",paddingTop:"0",paddingBottom:"0",marginTop:"0"}),matchMedia:()=>({matches:false}),
  addEventListener:(t,f)=>{(win[t]??=[]).push(f)},innerWidth:1600,devicePixelRatio:1,ResizeObserver:class{observe(){}},navigator:{},HTMLMediaElement:class{},confirm:()=>true,prompt:()=>"",FileReader:class{},
  fetch:async(path,o={})=>{const m=o.method||"GET";calls.push(m+" "+path);hdrs.push([m,path,JSON.stringify(o.headers||{})]);if(other[m+" "+path]&&path!=="/api/review"){const r=await other[m+" "+path](o.body&&JSON.parse(o.body));if(r==="__NET__")throw new TypeError("Failed to fetch");return R(r[0],r[1])}
   if(path==="/api/state"&&!other["GET /api/state"])return R(200,{settings:S,review,export:{running:false,next:{named:1,plain:1}},people:{state:"done"},set:{job,name:"night",ready:true,source:"J:/night.mp4",review_copy:true,review_stamp:"s1",...set},sets:stSets||[],prepare:stPrep||{},logos:other.logos||[]});
   if(path==="set/peaks.json")return R(200,{duration:400,low:[1],mid:[1],high:[1]});
   if(path==="set/moments.json")return R(200,{moments:M}); if(path==="set/bars.json")return R(200,{starts:B}); if(path==="set/songs.json")return R(200,{songs:[]});
   if(path==="/api/sets"&&!other["GET /api/sets"])return R(200,{sets:[],prepare:{},current:job});
   if(path==="/api/people")return R(200,{state:"done"});
   if(path==="/api/review"){const r=await put(JSON.parse(o.body));return R(r[0],r[1])}
   if(other[m+" "+path]){const r=await other[m+" "+path](o.body&&JSON.parse(o.body));return R(r[0],r[1])}
   return R(200,{settings:S,fonts:[]});}};
 ctx.window=ctx;ctx.globalThis=ctx;vm.createContext(ctx);
 vm.runInContext(fs.readFileSync(P+"ui/voice.js","utf8"),ctx);vm.runInContext(fs.readFileSync(P+"ui/app.js","utf8"),ctx);
 await new Promise(r=>setTimeout(r,60));
 vm.runInContext("globalThis.__T=[];toast=(m)=>__T.push(m);",ctx);
 return {hdrs,ctx,doc:docL,run:s=>vm.runInContext(s,ctx),els,q,store,calls,win,toasts:ctx.__T,wait:ms=>new Promise(r=>setTimeout(r,ms))};
};
