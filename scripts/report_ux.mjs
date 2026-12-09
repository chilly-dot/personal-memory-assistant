import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const root=new URL('../build/ux-optimization/',import.meta.url),json=async name=>JSON.parse(await readFile(new URL(name,root),'utf8'));
const tap=await readFile(new URL('frontend-all.tap',root),'utf8');
const tests=Number(tap.match(/^# tests (\d+)/m)?.[1]),failures=Number(tap.match(/^# fail (\d+)/m)?.[1]);assert.ok(tests>=64);assert.equal(failures,0);
const backend=await readFile(new URL('diet-backend.log',root),'utf8');assert.match(backend,/Ran 25 tests/);assert.match(backend,/\bOK\s*$/);
const geometry=await json('browser-geometry.json');assert.equal(geometry.length,12);assert.ok(geometry.every(r=>!r.overflow));
for(const size of new Set(geometry.map(r=>r.size.join('x')))){const rows=geometry.filter(r=>r.size.join('x')===size);assert.ok(rows.every(r=>JSON.stringify(r.rects)===JSON.stringify(rows[0].rects)));}
const functional=await json('browser-functional.json'),fault=await json('browser-fault.json'),timings=await json('browser-timings.json');
assert.equal(functional.halfPortionKcal,216);assert.equal(functional.dialogFieldsRestored.kcal,321);assert.equal(functional.consoleErrors.length,0);assert.ok(fault.journalVisible&&fault.libraryStillVisible&&fault.recoveredOnRegionRetry&&!fault.wholePageError);
const fingerprints=await json('source-fingerprints.json');for(const [file,expected] of Object.entries(fingerprints)){const actual=createHash('sha256').update(await readFile(new URL('../'+file,import.meta.url))).digest('hex');assert.equal(actual,expected,`Stale validation fingerprint: ${file}`);}
const report={generatedAt:new Date().toISOString(),frontend:{tests,failures},backend:{tests:25,failures:0,context:'normal Windows user; isolated synthetic account data'},rounds:await Promise.all([1,2,3,4].map(i=>json(`round${i}-metrics.json`))),browser:{observations:12,overflowFailures:0,maxShellDeltaCssPx:0,functional,fault,timings},modelCalls:0,modelAccuracyEvaluated:false,sourceFingerprintsVerified:Object.keys(fingerprints).length,limitations:['Search-request baseline is the previous four-request code path, not a concurrent real-user A/B experiment.','Browser timing includes automation overhead; ten local synthetic searches do not establish population performance.','Drafts and saved meal groups live in account-scoped browser storage and are not included in server backup.','Full packaging and cross-computer release gates were not run.']};
await writeFile(new URL('final-report.json',root),JSON.stringify(report,null,2));console.log(JSON.stringify({frontend:report.frontend,backend:report.backend,geometry:report.browser.observations,sourceFingerprintsVerified:report.sourceFingerprintsVerified,p95:timings.p95},null,2));
