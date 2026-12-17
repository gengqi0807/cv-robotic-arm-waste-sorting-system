const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const tick = () => new Promise(resolve => setImmediate(resolve));

async function setup(fetch, canControlDevice = false) {
  const ids = ['gesture-camera','gesture-camera-placeholder','gesture-camera-start',
    'gesture-camera-stop','gesture-camera-state','gesture-test-error','gesture-result-name',
    'gesture-result-confidence','gesture-result-intent','gesture-landmarks',
    'gesture-selected-feature','gesture-control-message',
    'gesture-expression-panel','gesture-expression-status'];
  const elements = Object.fromEntries(ids.map(id => [id, {disabled:false, hidden:false,
    textContent:'', handlers:{}, addEventListener(name, fn) {this.handlers[name]=fn;}}]));
  let arcs = 0; let lines = 0;
  elements['gesture-landmarks'].getContext = () => ({clearRect(){},beginPath(){},moveTo(){},lineTo(){lines++;},stroke(){},arc(){arcs++;},fill(){}});
  const video = elements['gesture-camera'];
  video.videoWidth=640; video.videoHeight=480; video.play=async()=>{};
  const timers = new Map(); let timerId=0; let stopped=0; let cameraCalls=0;
  const track={stop(){stopped++;},addEventListener(){}};
  const window={addEventListener(){}};
  const document={hidden:false, body:{dataset:{deviceControl:String(canControlDevice)}},
    getElementById:id=>elements[id],addEventListener(){},
    createElement:()=>({getContext:()=>({drawImage(){}}),toBlob:fn=>fn({size:20})})};
  const context = vm.createContext({
    document, window, AbortController,
    navigator:{mediaDevices:{getUserMedia:async()=>{cameraCalls++;return {getTracks:()=>[track],getVideoTracks:()=>[track]};}}},
    fetch, setTimeout(fn,delay){const id=++timerId;timers.set(id,{fn,delay});return id;},clearTimeout(id){timers.delete(id);},
  });
  for (const file of ['gesture-control.js', 'gesture-test.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../frontend/static/js', file), 'utf8'), context);
  }
  await tick();
  return {elements,timers,arcs:()=>arcs,lines:()=>lines,stopped:()=>stopped,cameraCalls:()=>cameraCalls,
    async run(delay){const entry=[...timers].find(([,v])=>v.delay===delay);assert.ok(entry);timers.delete(entry[0]);entry[1].fn();await tick();}};
}
const result=(gesture,intent)=>({ok:true,json:async()=>({gesture,intent,gesture_name:gesture,
  confidence:.94,hands:1,inference_ms:10,actions_bound:false})});

test('stable gestures display intents; changing pose clears stale intent and never calls task API',async()=>{
  const calls=[];const outputs=[result('fist','start'),result('fist','start'),result('palm','stop'),result('palm','stop')];
  const env=await setup(async(url)=>{calls.push(url);return outputs.shift();});
  assert.equal(env.cameraCalls(),1);
  assert.equal(env.elements['gesture-result-intent'].textContent,'—');
  await env.run(500);
  assert.equal(env.elements['gesture-result-intent'].textContent,'启动（测试映射）');
  await env.run(500);
  assert.equal(env.elements['gesture-result-intent'].textContent,'—');
  await env.run(500);
  assert.equal(env.elements['gesture-result-intent'].textContent,'停止');
  assert.ok(calls.every(url=>url==='/api/gesture/recognize'));
});

test('authorized page starts sorting after a stable fist without an enable switch', async () => {
  const commands = [];
  const env = await setup(async (url, options) => {
    if (url === '/api/gesture/recognize') return result('fist', 'start');
    if (url === '/api/tasks/state') {
      return {ok: true, json: async () => ({device_online: true, task_state: 'idle', robot_state: 'idle'})};
    }
    assert.equal(url, '/api/tasks/control');
    commands.push(JSON.parse(options.body));
    return {ok: true, json: async () => ({accepted: true})};
  }, true);
  assert.equal(commands.length, 0);
  await env.run(500);
  await env.run(500);
  assert.equal(commands.length, 1);
  assert.equal(commands[0].command, 'start');
  assert.equal(commands[0].task_mode, 'continuous');
});

test('stable palm sends a valid finish without waiting for speech and triggers once', async () => {
  const commands = [];
  let rejectSpeech;
  const speechStop = new Promise((_, reject) => { rejectSpeech = reject; });
  const env = await setup(async (url, options) => {
    if (url === '/api/gesture/recognize') return result('palm', 'stop');
    if (url === '/api/speech/stop') return speechStop;
    assert.equal(url, '/api/tasks/control');
    commands.push(JSON.parse(options.body));
    return {ok: true, json: async () => ({accepted: true})};
  }, true);
  await env.run(500);
  assert.equal(commands.length, 1);
  assert.equal(commands[0].command, 'finish');
  assert.equal(commands[0].task_mode, 'continuous');
  assert.equal(commands[0].return_to_initial, true);
  assert.ok(commands[0].request_id);
  assert.match(env.elements['gesture-control-message'].textContent, /已发送停止请求/);
  rejectSpeech(new Error('speech unavailable'));
  await env.run(500);
  assert.equal(commands.length, 1);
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

test('expression reuses the gesture JPEG and triggers once even with a fist in view', async () => {
  const frames = [result('thumb_up', 'previous_feature'), result('thumb_up', 'previous_feature'),
    result('fist', 'start'), result('fist', 'start'), result('fist', 'start'), result('fist', 'start'),
    result('thumb_down', 'next_feature'), result('thumb_down', 'next_feature'),
    result('thumb_up', 'previous_feature'), result('thumb_up', 'previous_feature')];
  let latestGestureFrame;
  let expressionCalls = 0;
  const landmarks = [[.4, .3], [.6, .3], [.5, .4], [.45, .5], [.55, .5]];
  const env = await setup(async (url, options) => {
    if (url === '/api/tasks/state') {
      return {ok: true, json: async () => ({device_online: true, task_state: 'idle', robot_state: 'idle'})};
    }
    if (url === '/api/gesture/recognize') {
      latestGestureFrame = options.body;
      return frames.shift();
    }
    assert.equal(url, '/api/expression/recognize');
    assert.equal(options.body, latestGestureFrame);
    expressionCalls++;
    return {ok: true, json: async () => ({triggered: true, action_id: 'smile_nod', command_seq: 42, landmarks})};
  }, true);
  for (let frame = 1; frame < 6; frame++) await env.run(500);
  assert.equal(env.cameraCalls(), 1);
  assert.equal(expressionCalls, 1);
  assert.equal(env.elements['gesture-expression-panel'].hidden, false);
  assert.match(env.elements['gesture-expression-status'].textContent, /已识别到微笑.*点头.*#42/);
  assert.ok(env.arcs() >= 5);
  assert.equal(env.elements['gesture-landmarks'].hidden, false);
  await env.run(1500);
  assert.equal(env.elements['gesture-landmarks'].hidden, true);
  await env.run(500);
  await env.run(500);
  assert.equal(env.elements['gesture-selected-feature'].textContent, '连续分拣');
  assert.equal(env.elements['gesture-expression-panel'].hidden, true);
  assert.equal(env.elements['gesture-expression-status'].textContent, '');
  await env.run(500);
  await env.run(500);
  assert.equal(env.elements['gesture-expression-panel'].hidden, false);
  assert.equal(env.elements['gesture-expression-status'].textContent, '');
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
