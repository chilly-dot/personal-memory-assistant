// Deterministic product-film export. Sample defaults to the full-screen PPT segment.
const fs=require('node:fs'),http=require('node:http'),path=require('node:path'),{execFileSync}=require('node:child_process');
const root=path.resolve(__dirname,'../../..'),frontend=path.join(root,'frontend'),out=path.join(root,'build/promo-motion');fs.mkdirSync(out,{recursive:true});
const argv=process.argv.slice(2),args=new Set(argv);if(!args.size)args.add('--qa');
function pw(){try{return require('playwright-core')}catch{return require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core'))}}
function py(){if(process.env.PYTHON_BIN)return process.env.PYTHON_BIN;const v=path.join(root,'backend/.venv/Scripts/python.exe');return fs.existsSync(v)?v:'python'}
function ff(){if(process.env.FFMPEG_BIN)return process.env.FFMPEG_BIN;try{execFileSync('ffmpeg',['-version'],{stdio:'ignore',windowsHide:true});return 'ffmpeg'}catch{}const v='E:/E_Software/anaconda3/python.exe';return execFileSync(fs.existsSync(v)?v:py(),['-c','import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())'],{encoding:'utf8',windowsHide:true}).trim()}
function arg(name,fallback){const i=argv.indexOf(name);return i>=0?Number(argv[i+1]):fallback}
async function main(){
 const server=http.createServer((req,res)=>{const route=decodeURIComponent(new URL(req.url,'http://localhost').pathname);if(route==='/favicon.ico'){res.writeHead(204).end();return}const full=path.resolve(frontend,'.'+route);if(!full.startsWith(frontend+path.sep)){res.writeHead(403).end();return}fs.readFile(full,(e,b)=>{if(e){res.writeHead(404).end();return}const type={'.html':'text/html; charset=utf-8','.js':'text/javascript','.json':'application/json','.png':'image/png','.mp3':'audio/mpeg'}[path.extname(full)]||'application/octet-stream';res.writeHead(200,{'Content-Type':type}).end(b)})});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const browser=await pw().chromium.launch({headless:true,executablePath:process.env.CHROME_BIN||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',args:['--enable-webgl','--use-angle=swiftshader','--disable-gpu-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});page.setDefaultTimeout(120000);const errors=[];page.on('pageerror',e=>errors.push(String(e)));page.on('console',m=>{if(m.type()==='error')errors.push(m.text())});
  await page.goto(`http://127.0.0.1:${server.address().port}/promo/studio-motion-2026/index.html?t=0`);await page.waitForFunction(()=>window.__promoReady||window.__promoError);const error=await page.evaluate(()=>window.__promoError);if(error)throw Error(error);
  const timeline=await page.evaluate(()=>window.__timeline);fs.writeFileSync(path.join(out,'timeline.json'),JSON.stringify(timeline,null,2));
  if(args.has('--qa')){
   const qa=path.join(out,'qa');fs.mkdirSync(qa,{recursive:true});const times=[.8,2.8,5.8,7.4,10.6,14.1,18.8,21.5,25.8,31.5,35.8,37.8,41.7,44.2,46.4,48.5,50.8,52.5,55.5,57.3,58.7,60.9,63.9,68.1,71.8,timeline.duration-.2];
   for(const t of times.filter(t=>t<timeline.duration)){await page.evaluate(t=>window.__seek(t),t);await page.locator('#film').screenshot({path:path.join(qa,`frame-${t}.png`)});console.log('QA',t)}
   const probe=[];for(const s of timeline.scenes){if(['outro'].includes(s.key))continue;for(const dt of [.6,1.8,2.8]){const t=Math.min(s.start+dt,s.end-.2);probe.push({scene:s.key,t,signature:await page.evaluate(t=>{window.__seek(t);const c=document.querySelector('#film'),a=document.createElement('canvas');a.width=96;a.height=54;const q=a.getContext('2d');q.drawImage(c,0,0,96,54);return Array.from(q.getImageData(0,0,96,54).data)},t)})}}fs.writeFileSync(path.join(out,'motion-probe.json'),JSON.stringify(probe));
  }
  if(args.has('--sample')||args.has('--export')){
   const sample=args.has('--sample'),start=sample?arg('--sample-start',timeline.scenes.find(s=>s.key==='ppt-orbit').start):0,duration=sample?Math.min(arg('--sample-duration',15),timeline.duration-start):timeline.duration,frames=Math.round(duration*30);
   await page.evaluate(start=>window.__encodeInit(30,start),start);
   for(let a=0;a<frames;a+=30){const r=await page.evaluate(([a,b])=>window.__encodeChunk(a,b),[a,Math.min(a+30,frames)]);if(r.error)throw Error(r.error);if(a%150===0||a+30>=frames)console.log('Encoded',r.encoded,'/',frames)}
   const encoded=await page.evaluate(()=>window.__encodeFinish());if(encoded.error)throw Error(encoded.error);const chunks=[];for(let i=0;i<encoded.chunks;i++)chunks.push(Buffer.from(await page.evaluate(i=>window.__b64chunks[i],i),'base64'));
   const silent=path.join(out,sample?'sample-silent.mp4':'silent.mp4');fs.writeFileSync(silent,Buffer.concat(chunks));const sfx=path.join(out,'sound-effects.wav');execFileSync(py(),[path.join(__dirname,'synthesize_sfx.py'),path.join(out,'timeline.json'),sfx],{stdio:'inherit',windowsHide:true});
   const output=sample?path.join(out,'ppt-motion-sample.mp4'):path.join(frontend,'promo/personal-memory-product-film-motion-2026.mp4');
   execFileSync(ff(),['-y','-v','warning','-i',silent,'-ss',String(timeline.music_start+start),'-i',path.join(frontend,'promo/3-strikes.mp3'),'-ss',String(start),'-i',sfx,'-t',String(duration),'-filter_complex',`[1:a]aformat=channel_layouts=stereo,volume=0.62,afade=t=in:d=0.05,afade=t=out:st=${duration-.8}:d=0.8[music];[2:a]volume=0.95[sfx];[music][sfx]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.85:level=0:latency=1,volume=0.85[audio]`,'-map','0:v:0','-map','[audio]','-c:v','copy','-c:a','aac','-b:a','192k','-movflags','+faststart',output],{stdio:'inherit',windowsHide:true});
   const report={output,start,duration,frames,fps:30,width:1920,height:1080,syntheticDemo:true,modelCalls:0,timeline,errors};fs.writeFileSync(path.join(out,sample?'sample-report.json':'render-report.json'),JSON.stringify(report,null,2));console.log('Final:',output)
  }
  if(errors.length)throw Error(errors.join('\n'))
 }finally{await browser.close();await new Promise(r=>server.close(r))}
}
main().catch(e=>{console.error(e);process.exitCode=1});
