const test=require('node:test'), assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
function create(send){const window={};vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../frontend/static/js/gesture-control.js'),'utf8'),{window});let now=100;const c=new window.GestureControl(send,()=>{},()=>now);return {c,advance:()=>now+=11000};}
test('start requires explicit enable and fresh confirmation; held fist cannot repeat',async()=>{
 let calls=0;const {c}=create(async()=>calls++);
 await c.accept('start');assert.equal(calls,0);
 c.enabled=true;await c.accept('confirm');await c.accept('start');assert.equal(calls,1);
 await c.accept('start');assert.equal(calls,1);
 await c.accept(null);await c.accept('start');assert.equal(calls,1);
});
test('feature change and confirmation expiry invalidate start',async()=>{
 let calls=0;const {c,advance}=create(async()=>calls++);c.enabled=true;
 await c.accept('confirm');await c.accept('next_feature');await c.accept('start');assert.equal(calls,0);
 assert.equal(c.index,1);
 await c.accept('confirm');advance();await c.accept('start');assert.equal(calls,0);
});
