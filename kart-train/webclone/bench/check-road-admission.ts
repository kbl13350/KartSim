// Automatically exercise newly admitted tracks through the actual server protocol.
import assert from "node:assert/strict";
import {closeSync, fstatSync, openSync, readFileSync, readSync, writeFileSync} from "node:fs";
import {spawnSync} from "node:child_process";
import path from "node:path";
import {inflateSync} from "node:zlib";
import {RhoReader} from "./src/codecs/rho";
import {Rho5Reader} from "./src/codecs/rho5";

const [resourceRoot, beforeFile, afterFile, output] = process.argv.slice(2);
if (!resourceRoot || !beforeFile || !afterFile || !output) throw Error("Expected RESOURCE_ROOT BEFORE AFTER OUTPUT");
const mirror = path.join(resourceRoot, "webclone/site"),
  index = JSON.parse(inflateSync(readFileSync(path.join(mirror, "__p3553/archive-index"))).toString("utf8"));
const before = new Map(JSON.parse(readFileSync(beforeFile, "utf8")).map((row: any) => [row.track, row]));
const candidates = JSON.parse(readFileSync(afterFile, "utf8")).filter((row: any) => row.trainable && !(before.get(row.track) as any)?.trainable);
function fileSource(name: string) {
  const file = path.join(mirror, "p3553", name), fd = openSync(file, "r");
  let size: number;
  try { size = fstatSync(fd).size; } finally { closeSync(fd); }
  const read = (start = 0, end = size): ArrayBuffer => {
    const handle = openSync(file, "r"), bytes = new Uint8Array(end-start);
    try {
      let offset=0;
      while (offset < bytes.length) {
        const n=readSync(handle,bytes,offset,bytes.length-offset,start+offset);
        if (!n) throw Error(`Unexpected end of ${name}`);
        offset+=n;
      }
      return bytes.buffer;
    } finally { closeSync(handle); }
  };
  return {name, size, arrayBuffer: async () => read(),
    slice: (start = 0, end = size) => ({arrayBuffer: async () => read(start,end)})};
}
async function extract(track: string) {
  const reverse=/_rvs$/i.test(track), base=reverse?track.slice(0,-4):track, file=reverse?"track_rvs.1s":"track.1s";
  const rho=index.rho.find((r: any)=>r.name.toLowerCase()===`track_${base}.rho`.toLowerCase());
  if (rho) return new Uint8Array(await new RhoReader(fileSource(rho.name) as any,rho).read(file));
  const wanted=`track_/${base}/${file}`.toLowerCase();
  const pack=index.rho5?.find((p: any)=>p.files.some((f: any)=>f.path.toLowerCase()===wanted));
  if (!pack) throw Error(`Missing archive for ${track}`);
  const parts=[...pack.parts].sort((a,b)=>a.id-b.id).map(p=>fileSource(p.name));
  return new Uint8Array(await new Rho5Reader(pack,parts as any).read(pack.files.find((f: any)=>f.path.toLowerCase()===wanted).path));
}
const results: any[]=[];
for (const row of candidates) {
  try {
    const trackFile=path.join(output,`${row.track}-track.1s`);
    writeFileSync(trackFile,await extract(row.track));
    const commands=[0x52];
    for (let i=0;i<8;i++) commands.push(0x53,1,1);
    commands.push(0x51);
    const result=spawnSync(process.execPath,[path.join(output,"env-server.mjs"),trackFile,"unused","2","7","train","2","1000","1",String(row.laps)],
      {cwd:output,windowsHide:true,timeout:30000,input:Buffer.from(commands),maxBuffer:1024*1024,
        env:{...process.env,KART_EXPERIMENTAL_OBSTACLES:"",KART_EXPERIMENTAL_STATIONARY_ROADS:"",KART_KSV:""}});
    assert.equal(result.status,0,result.error?.message??result.stderr?.toString());
    assert.equal(result.stdout.subarray(0,4).toString(),"KRL1");
    assert.equal(result.stdout.readInt32LE(4),2);
    assert.equal(result.stdout.readInt32LE(8),82);
    assert.equal(result.stdout.length,20+2*82*4+8*2*(2*82+6)*4);
    for(let i=20;i<result.stdout.length;i+=4)assert.ok(Number.isFinite(result.stdout.readFloatLE(i)));
    results.push({track:row.track,passed:true,environments:2,decisionsPerEnvironment:8});
    console.log(`RESULT admission smoke ${row.track}: passed`);
  } catch(error) {results.push({track:row.track,passed:false,error:String((error as Error).message??error)});}
}
writeFileSync(path.join(output,"catalog-admission-smoke.json"),JSON.stringify({scope:"default server reset + eight decisions, not complete laps or learned driving",results},null,2));
if(results.some(row=>!row.passed))throw Error(`Admission smoke failed: ${JSON.stringify(results.filter(row=>!row.passed))}`);
