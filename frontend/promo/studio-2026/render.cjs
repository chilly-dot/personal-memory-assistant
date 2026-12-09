// Deterministic Canvas/WebGL product film: --qa, --export, --sample.
const fs=require('node:fs'),http=require('node:http'),path=require('node:path'),{execFileSync}=require('node:child_process');
const root=path.resolve(__dirname,'../../..'),frontend=path.join(root,'frontend'),out=path.join(root,'build/promo-studio');fs.mkdirSync(out,{recursive:true});
const args=new Set(process.argv.slice(2));if(!args.size)args.add('--qa');
function playwright(){try{return require('playwright-core')}catch{return require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core'))}}
function python(){if(process.env.PYTHON_BIN)return process.env.PYTHON_BIN;const local=path.join(root,'backend/.venv/Scripts/python.exe');return fs.existsSync(local)?local:'python'}
function ffmpeg(){if(process.env.FFMPEG_BIN)return process.env.FFMPEG_BIN;try{execFileSync('ffmpeg',['-version'],{stdio:'ignore',windowsHide:true});return 'ffmpeg'}catch{}const installed='E:/E_Software/anaconda3/python.exe';return execFileSync(fs.existsSync(installed)?installed:python(),['-c','import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'],{encoding:'utf8',windowsHide:true}).trim()}
async function main(){
 const server=http.createServer((req,res)=>{const route=decodeURIComponent(new URL(req.url,'http://localhost').pathname);if(route==='/favicon.ico'){res.writeHead(204).end();return}const full=path.resolve(frontend,'.'+route);if(!full.startsWith(frontend+path.sep)){res.writeHead(403).end();return}fs.readFile(full,(e,data)=>{if(e){res.writeHead(404).end();return}const type={'.html':'text/html; charset=utf-8','.js':'text/javascript','.json':'application/json','.png':'image/png','.mp3':'audio/mpeg'}[path.extname(full)]||'application/octet-stream';res.writeHead(200,{'Content-Type':type});res.end(data)})});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=await playwright().chromium.launch({headless:true,executablePath:process.env.CHROME_BIN||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',args:['--enable-webgl','--use-angle=swiftshader','--disable-gpu-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});page.setDefaultTimeout(120000);const errors=[];
  page.on('pageerror',e=>errors.push(String(e)));page.on('console',m=>{if(m.type()==='error')errors.push(m.text())});
  await page.goto(`http://127.0.0.1:${server.address().port}/promo/studio-2026/index.html?t=0`,{waitUntil:'load'});
  await page.waitForFunction(()=>window.__promoReady||window.__promoError);const error=await page.evaluate(()=>window.__promoError);if(error)throw Error(error);
  const timeline=await page.evaluate(()=>window.__timeline);fs.writeFileSync(path.join(out,'timeline.json'),JSON.stringify(timeline,null,2));
  if(args.has('--qa')){
   const qa=path.join(out,'qa');fs.mkdirSync(qa,{recursive:true});const times=[.8,2.7,6.4,10.4,15.5,19.3,22.3,26.9,32.4,38,40.9,45.7,50.3,54.1,57.8,59.9];
   for(const t of times){await page.evaluate(t=>window.__seek(t),t);await page.locator('#film').screenshot({path:path.join(qa,`frame-${t}.png`)});console.log('QA',t)}
  }
  if(args.has('--export')||args.has('--sample')){
   await page.evaluate(()=>window.__encodeInit(30));const frames=args.has('--sample')?360:1800;
   for(let a=0;a<frames;a+=30){const result=await page.evaluate(([a,b])=>window.__encodeChunk(a,b),[a,Math.min(a+30,frames)]);if(result.error)throw Error(result.error);if(a%150===0||a+30>=frames)console.log('Encoded',result.encoded,'/',frames)}
   const result=await page.evaluate(()=>window.__encodeFinish());if(result.error)throw Error(result.error);const chunks=[];for(let i=0;i<result.chunks;i++)chunks.push(Buffer.from(await page.evaluate(i=>window.__b64chunks[i],i),'base64'));
   const silent=path.join(out,args.has('--sample')?'sample-silent.mp4':'silent.mp4');fs.writeFileSync(silent,Buffer.concat(chunks));
   const music=JSON.parse(fs.readFileSync(path.join(__dirname,'music.json'),'utf8'));const duration=frames/30;
   const output=args.has('--sample')?path.join(out,'style-sample.mp4'):path.join(frontend,'promo/personal-memory-product-film-2026.mp4');
   const clicks=path.join(out,'clicks.wav');execFileSync(python(),[path.join(__dirname,'synthesize_clicks.py'),path.join(out,'timeline.json'),clicks],{stdio:'inherit',windowsHide:true});
   execFileSync(ffmpeg(),['-y','-v','warning','-i',silent,'-ss',String(music.music_start),'-i',path.join(frontend,'promo/3-strikes.mp3'),'-i',clicks,'-t',String(duration),'-filter_complex',`[1:a]aformat=channel_layouts=stereo,volume=0.65,afade=t=in:d=0.07,afade=t=out:st=${duration-.7}:d=0.7[music];[2:a]pan=stereo|c0=c0|c1=c0[clicks];[music][clicks]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.85:level=0:latency=1,volume=0.8[audio]`,'-map','0:v:0','-map','[audio]','-c:v','copy','-c:a','aac','-b:a','192k','-movflags','+faststart',output],{stdio:'inherit',windowsHide:true});
   console.log('Final:',output);fs.writeFileSync(path.join(out,'render-report.json'),JSON.stringify({output,frames,width:1920,height:1080,fps:30,modelCalls:0,syntheticDemo:true,timeline,errors},null,2));
  }
  if(errors.length)throw Error(errors.join('\n'));
 }finally{await browser.close();await new Promise(r=>server.close(r))}
}
main().catch(e=>{console.error(e);process.exitCode=1});
