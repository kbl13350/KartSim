// Recheck only road (or moving-obstacle, or visual-only movable) blockers, preserving unrelated audits and catalog entries.
// node webclone/bench/refresh-road-admission.mjs RESOURCE_ROOT [--obstacles|--visual] [--apply]
import {execFileSync} from 'node:child_process';
import {copyFileSync, mkdirSync, readFileSync, writeFileSync, renameSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

const here=path.dirname(fileURLToPath(import.meta.url)),root=path.resolve(here,'../..');
const [resourceArg,...args]=process.argv.slice(2);
const modes=['--obstacles','--visual'].filter(mode=>args.includes(mode));
if(!resourceArg||args.some(arg=>arg!=='--apply'&&arg!=='--obstacles'&&arg!=='--visual')||modes.length>1)
  throw Error('Expected RESOURCE_ROOT [--obstacles|--visual] [--apply]');
const obstacles=args.includes('--obstacles'),visual=args.includes('--visual');
const source=path.resolve(resourceArg),client=path.join(source,'webclone/KartSim-src/client');
const output=path.join(root,'.cache/stationary-road-training');
if(source.toLowerCase()!==root.toLowerCase()&&output.toLowerCase().startsWith(`${source.toLowerCase()}${path.sep}`))
  throw Error('Outputs must not be placed in the read-only source installation');
mkdirSync(output,{recursive:true});
const catalog=path.join(root,'webclone/rl/maps.json');
const candidate=path.join(output,obstacles?'maps-obstacles.json':visual?'maps-visual.json':'maps-stationary.json');
const run=argv=>execFileSync(process.execPath,argv,{cwd:root,windowsHide:true,stdio:'inherit',timeout:600000,
  env:{...process.env,KART_RESOURCE_ROOT:source}});
run([path.join(here,'build-research.mjs'),client,path.join(here,'track-info.ts'),path.join(output,'track-info.mjs')]);
const before=JSON.parse(readFileSync(catalog,'utf8'));
run([path.join(output,'track-info.mjs'),obstacles?'--recheck-obstacles':visual?'--recheck-visual':'--recheck-roads',catalog,candidate]);
const after=JSON.parse(readFileSync(candidate,'utf8'));
if(after.length!==before.length||after.some((row,i)=>row.track!==before[i].track))throw Error('Recheck changed catalog identity/order');
const changes=[];
for(let i=0;i<before.length;i++){
  const old=before[i],row=after[i];
  const relaxed=obstacles?old.blockers.filter(b=>b.includes('moving obstacles the page runs'))
    :visual?old.blockers.filter(b=>b.startsWith('runtime-object:')&&!row.blockers.includes(b))
    :old.blockers.filter(b=>b==='moving-road'||b==='road-descriptor'||b==='special-surface');
  if(!relaxed.length){
    if(JSON.stringify(old)!==JSON.stringify(row))throw Error(`Unrelated row changed: ${row.track}`);
  }
  for(const blocker of old.blockers.filter(b=>!relaxed.includes(b)))
    if(!row.blockers.includes(blocker))throw Error(`Unrelated blocker removed: ${row.track} ${blocker}`);
  if(JSON.stringify(old.blockers)!==JSON.stringify(row.blockers))changes.push({track:row.track,name:row.name,
    wasTrainable:old.trainable,trainable:row.trainable,before:old.blockers,after:row.blockers,roadAdmission:row.roadAdmission});
}
const report={admission:obstacles?'obstacles-v1':visual?'visual-movable-v1':'stationary-v1',total:after.length,rechecked:after.filter(r=>r.roadAdmission).length,
  trainableBefore:before.filter(r=>r.trainable).length,trainableAfter:after.filter(r=>r.trainable).length,
  unlocked:changes.filter(r=>!r.wasTrainable&&r.trainable),changes,applied:false};
const reportFile=path.join(output,obstacles?'catalog-obstacle-report.json':visual?'catalog-visual-report.json':'catalog-admission-report.json');
writeFileSync(reportFile,JSON.stringify(report,null,2));
copyFileSync(path.join(client,'kart-profiles.json'),path.join(output,'kart-profiles.json'));
for(const entry of ['check-road-admission','env-server'])
  run([path.join(here,'build-research.mjs'),client,path.join(here,`${entry}.ts`),path.join(output,`${entry}.mjs`)]);
run([path.join(output,'check-road-admission.mjs'),source,catalog,candidate,output]);
report.smokeVerified=true;
if(args.includes('--apply')){
  const temporary=`${catalog}.stationary.tmp`;
  writeFileSync(temporary,JSON.stringify(after));renameSync(temporary,catalog);
  report.applied=true;
}
writeFileSync(reportFile,JSON.stringify(report,null,2));
console.log(JSON.stringify({rechecked:report.rechecked,unlocked:report.unlocked.map(r=>r.track),
  trainableBefore:report.trainableBefore,trainableAfter:report.trainableAfter,applied:report.applied}));
