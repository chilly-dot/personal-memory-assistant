// Decode the delivered MP4 in a browser; export actual encoded frames for visual review.
const fs=require('node:fs'),http=require('node:http'),path=require('node:path');
const root=path.resolve(__dirname,'../../..'),frontend=path.join(root,'frontend'),out=path.join(root,'build/promo-studio');
const movie=path.join(frontend,'promo/personal-memory-product-film-2026.mp4');
const pw=()=>{try{return require('playwright-core')}catch{return require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core'))}};
async function main(){
 const bytes=fs.readFileSync(movie);
 const server=http.createServer((req,res)=>{
  if(req.url==='/film.mp4'){
   const range=/bytes=(\d+)-(\d*)/.exec(req.headers.range||'');
   if(range){const start=Number(range[1]),end=range[2]?Math.min(Number(range[2]),bytes.length-1):bytes.length-1;if(start>=bytes.length){res.writeHead(416,{'Content-Range':`bytes */${bytes.length}`}).end();return}res.writeHead(206,{'Content-Type':'video/mp4','Content-Length':end-start+1,'Content-Range':`bytes ${start}-${end}/${bytes.length}`,'Accept-Ranges':'bytes'}).end(bytes.subarray(start,end+1));return}
   res.writeHead(200,{'Content-Type':'video/mp4','Content-Length':bytes.length,'Accept-Ranges':'bytes'}).end(bytes);return
  }
  if(req.url==='/favicon.ico'){res.writeHead(204).end();return}
  res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'}).end('<style>*{margin:0}video{width:1920px;height:1080px}</style><video id="video" preload="auto" src="/film.mp4"></video>');
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=await pw().chromium.launch({headless:true,executablePath:process.env.CHROME_BIN||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',args:['--autoplay-policy=no-user-gesture-required']});
 try{
  const page=await browser.newPage({viewport:{width:1920,height:1080}});const errors=[];page.on('pageerror',e=>errors.push(String(e)));await page.goto(`http://127.0.0.1:${server.address().port}/`);await page.waitForFunction(()=>document.querySelector('video').readyState>=2);
  const metadata=await page.evaluate(()=>{const v=document.querySelector('video');return {duration:v.duration,width:v.videoWidth,height:v.videoHeight,error:v.error?.message||null}});
  if(metadata.width!==1920||metadata.height!==1080||Math.abs(metadata.duration-60)>.05||metadata.error)throw Error(JSON.stringify(metadata));
  const dir=path.join(out,'decoded');fs.mkdirSync(dir,{recursive:true});
  for(const t of [.8,2.7,6.4,10.4,15.5,19.3,22.3,26.9,32.4,34.5,38,40.9,45.7,50.3,54.1,57.8,59.9]){
   await page.evaluate(t=>{document.querySelector('video').currentTime=t},t);
   await page.waitForFunction(t=>{const v=document.querySelector('video');return !v.seeking&&v.readyState>=2&&Math.abs(v.currentTime-t)<.04},t).catch(async e=>{throw Error(e+' '+JSON.stringify(await page.evaluate(()=>{const v=document.querySelector('video');return {currentTime:v.currentTime,seeking:v.seeking,readyState:v.readyState,error:v.error?.message,networkState:v.networkState}})))});
   await page.locator('video').screenshot({path:path.join(dir,`frame-${t}.png`)});
   console.log('Decoded keyframe',t);
  }
  await page.evaluate(async()=>{const v=document.querySelector('video');v.currentTime=0;v.playbackRate=4;v.muted=true;await v.play()});await page.waitForFunction(()=>document.querySelector('video').ended,{},{timeout:30000});
  const playback=await page.evaluate(()=>{const v=document.querySelector('video');return {ended:v.ended,time:v.currentTime,quality:v.getVideoPlaybackQuality().totalVideoFrames,error:v.error?.message||null}});
  if(errors.length||playback.error||!playback.ended)throw Error(JSON.stringify({playback,errors}));
  const report={metadata,playback,decodedKeyframes:17,errors,bytes:bytes.length};fs.writeFileSync(path.join(out,'browser-verification.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
 }finally{await browser.close();await new Promise(r=>server.close(r))}
}
main().catch(e=>{console.error(e);process.exitCode=1});
