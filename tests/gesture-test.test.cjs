const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const tick = () => new Promise(resolve => setImmediate(resolve));

async function setup(fetch) {
  const ids = ['gesture-camera','gesture-camera-placeholder','gesture-camera-start',
    'gesture-camera-stop','gesture-camera-state','gesture-test-error','gesture-result-name',
    'gesture-result-confidence','gesture-result-intent','gesture-landmarks'];
  const elements = Object.fromEntries(ids.map(id => [id, {disabled:false, hidden:false,
    textContent:'', handlers:{}, addEventListener(name, fn) {this.handlers[name]=fn;}}]));
  let arcs = 0; let lines = 0;
  elements['gesture-landmarks'].getContext = () => ({clearRect(){},beginPath(){},moveTo(){},lineTo(){lines++;},stroke(){},arc(){arcs++;},fill(){}});
  const video = elements['gesture-camera'];
  video.videoWidth=640; video.videoHeight=480; video.play=async()=>{};
  const timers = new Map(); let timerId=0; let stopped=0; let cameraCalls=0;
  const track={stop(){stopped++;},addEventListener(){}};
  const window={addEventListener(){}};
  const document={hidden:false, getElementById:id=>elements[id],addEventListener(){},
    createElement:()=>({getContext:()=>({drawImage(){}}),toBlob:fn=>fn({size:20})})};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../frontend/static/js/gesture-test.js'),'utf8'),{
    document, window, AbortController,
    navigator:{mediaDevices:{getUserMedia:async()=>{cameraCalls++;return {getTracks:()=>[track],getVideoTracks:()=>[track]};}}},
    fetch, setTimeout(fn,delay){const id=++timerId;timers.set(id,{fn,delay});return id;},clearTimeout(id){timers.delete(id);},
  });
  await tick();
  return {elements,timers,arcs:()=>arcs,lines:()=>lines,stopped:()=>stopped,cameraCalls:()=>cameraCalls,
    async run(delay){const entry=[...timers].find(([,v])=>v.delay===delay);assert.ok(entry);timers.delete(entry[0]);entry[1].fn();await tick();}};
}
const result=(gesture,intent)=>({ok:true,json:async()=>({gesture,intent,gesture_name:gesture,
  confidence:.94,hands:1,inference_ms:10,actions_bound:false})});

test('stable gestures display intents; changing pose clears stale intent and never calls task API',async()=>{
  const calls=[];const outputs=[result('fist','start'),result('fist','start'),result('palm','confirm')];
  const env=await setup(async(url)=>{calls.push(url);return outputs.shift();});
  assert.equal(env.cameraCalls(),1);
  assert.equal(env.elements['gesture-result-intent'].textContent,'—');
  await env.run(500);
  assert.equal(env.elements['gesture-result-intent'].textContent,'启动（测试映射）');
  await env.run(500);
  assert.equal(env.elements['gesture-result-intent'].textContent,'—');
  assert.ok(calls.every(url=>url==='/api/gesture/recognize'));
});

test('stopping cancels request and ignores late success',async()=>{
  let finish;
  const env=await setup(()=>new Promise(resolve=>{finish=resolve;}));
  env.elements['gesture-camera-stop'].handlers.click();
  finish(result('fist','start'));await tick();
  assert.equal(env.stopped(),1);
  assert.equal(env.elements['gesture-result-intent'].textContent,'—');
  assert.equal(env.timers.size,0);
});

test('service failure stops camera and reports error',async()=>{
  const env=await setup(async()=>({ok:false,json:async()=>({error:'模型不可用'})}));
  assert.equal(env.stopped(),1);
  assert.equal(env.elements['gesture-test-error'].textContent,'模型不可用');
  assert.equal(env.elements['gesture-camera-start'].disabled,false);
});


test('hand joints and connections appear and are cleared when no hand remains', async()=>{
  let frame = 0;
  const env = await setup(async()=>({ok:true,json:async()=>({gesture:'unknown',hands:frame++ ? 0:1,landmarks:frame===1 ? [Array.from({length:21},()=>[.5,.5,0])] : []})}));
  assert.equal(env.arcs(),21);
  assert.equal(env.lines(),21);
  assert.equal(env.elements['gesture-landmarks'].hidden,false);
  await env.run(500);
  assert.equal(env.elements['gesture-landmarks'].hidden,true);
});
