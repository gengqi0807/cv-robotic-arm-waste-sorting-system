const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function make(send){const window={};vm.runInNewContext(fs.readFileSync('frontend/static/js/gesture-control.js','utf8'),{window});return new window.GestureControl(send,()=>{});}
test('explicit enable; held fist once; palm stops while start pending',async()=>{
 const calls=[];let done;const c=make((index,command)=>{calls.push(command);return command==='start'?new Promise(r=>done=r):Promise.resolve();});
 await c.accept('start');assert.equal(calls.length,0);c.enabled=true;await c.accept(null);const running=c.accept('start');await c.accept('start');await c.accept('stop');assert.deepEqual(calls,['start','stop']);done();await running;
});
test('expression follows voice and navigation wraps both directions',async()=>{const c=make(async()=>{});await c.accept('previous_feature');assert.equal(c.index,5);assert.equal(c.features[5],'表情互动');assert.equal(c.features[4],'语音识别');await c.accept('next_feature');assert.equal(c.index,0);});
