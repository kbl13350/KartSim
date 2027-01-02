const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require(path.resolve(__dirname, '../KartSim-src/client/node_modules/esbuild'));
const parser = { exports: {} };
vm.runInNewContext(transformSync(fs.readFileSync(path.join(__dirname, '../live/live-trajectory.ts'), 'utf8'), {
  loader: 'ts', format: 'cjs', target: 'es2022',
}).code, { module: parser, exports: parser.exports });
const source = transformSync(fs.readFileSync(path.join(__dirname, 'trajectory-to-ksv.ts'), 'utf8'), {
  loader: 'ts', format: 'cjs', target: 'es2022',
}).code;
const keys = {up:true,down:false,left:false,right:false,drift:false,boost:false,exceed:false};
function convert(edges, finished = true, physicsVersion) {
  const steps = [], dispatched = [], captures = [];
  const fixture = {format:'kart-ai-live-trajectory-v1',physicsVersion,race:{trackId:'village_R01',kart:{itemId:1587},laps:2,
    raceMs:16,ticks:2,flyingPet:{equipped:false,itemId:null}},timing:{tickMs:16,repeat:1,actionGranularity:'per-physics-tick'},
    start:Array(11).fill(0),ticks:[0,1].map(i=>({tick:i,timeMs:i*16,action:3,keys:{...keys},state:Array(11).fill(0),
      ...(edges ? {edges:i ? [] : [{action:2,down:true},{action:5,down:true},{action:5,down:false}]} : {})}))};
  let written;
  class Env {
    constructor(options) { assert.equal(options.physicsVersion, physicsVersion ?? 1); assert.equal(options.kartItemId,1587); this.v={}; this.now=0; this.startAt=0; this.raceMs=32;
      // The race the file names: the solo 国服 standard race for this export older than the standard.
      assert.deepEqual([options.speedGrade,options.version,options.booster,options.kartBuild],[7,'国服',false,undefined]);
      this.rescues=0; this.acc={dispatch: batch=>dispatched.push(JSON.parse(JSON.stringify(batch)))}; }
    reset() {}
    applyKeys() {}
    route() {}
    step(keys) { this.applyKeys(keys); steps.push({...keys}); this.now+=16;
      this.done = steps.length===2 ? (finished ? 'finished' : 'fell') : ''; return {done:this.done}; }
  }
  class Recorder { capture(v,t) { captures.push(t); } file() { return Buffer.from('record'); } }
  const deps = {'node:fs':{readFileSync: file=>file==='input' ? JSON.stringify(fixture) : Buffer.from('host'),
    writeFileSync:(file,data)=>{written=data;}}, './kartenv':{KartEnv:Env}, './ksv':{GhostRecorder:Recorder},
    './live-trajectory':parser.exports};
  vm.runInNewContext(source,{require:name=>deps[name],process:{argv:['node','converter','input','host','track','output']},
    console:{log(){}},Buffer,Uint8Array});
  assert.equal(written.toString(),'record');
  assert.equal(steps.length,2);
  assert.equal(captures.length,3);
  return {steps,dispatched};
}
assert.equal(convert(false).steps[0].up,true,'held-key exports must work without edges');
assert.equal(convert(true).dispatched[0].length,3,'same-tick nitro pulse must stay ordered');
convert(true,true,2);
assert.throws(()=>convert(true,true,3), /physicsVersion/);
assert.throws(()=>convert(false,false),/没有跑完/);
console.log('PASS KSV converter auto-detects held keys and ordered edges and rejects unfinished recordings');
