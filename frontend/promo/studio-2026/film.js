import * as THREE from '../three.module.js';

const W=1920,H=1080,canvas=document.querySelector('#film'),c=canvas.getContext('2d',{alpha:false});
const C={cream:'#FFFBF3',ink:'#332B24',muted:'#8B7B6C',orange:'#EB9228',blue:'#1F4E79',line:'#EBDDC6'};
const font='"Microsoft YaHei UI","Microsoft YaHei",sans-serif';
const clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x));
const ease=x=>1-Math.pow(1-clamp(x),3),smooth=x=>{x=clamp(x);return x*x*(3-2*x)};
const lerp=(a,b,p)=>a+(b-a)*p,enter=(t,d=.65)=>ease(t/d);
const images={},textures={};
let MUSIC,SCENES,CUES,RECTS;
const scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(2*Math.atan(H/(2*1600))*180/Math.PI,W/H,1,10000);
camera.position.z=1600;
const renderer=new THREE.WebGLRenderer({alpha:true,antialias:true,preserveDrawingBuffer:true});renderer.setSize(W,H);renderer.setPixelRatio(1);renderer.setClearColor(0,0);renderer.outputColorSpace=THREE.SRGBColorSpace;
const mesh=new THREE.Mesh(new THREE.PlaneGeometry(1632,968),new THREE.MeshBasicMaterial({transparent:true}));scene.add(mesh);
const noise=document.createElement('canvas');noise.width=256;noise.height=256;const nc=noise.getContext('2d');const nd=nc.createImageData(256,256);let seed=6149;for(let i=0;i<nd.data.length;i+=4){seed=(seed*1664525+1013904223)>>>0;nd.data[i]=nd.data[i+1]=nd.data[i+2]=seed%256;nd.data[i+3]=9}nc.putImageData(nd,0,0);

function rr(x,y,w,h,r=18){c.beginPath();c.roundRect(x,y,w,h,r)}
function text(s,x,y,size=32,color=C.ink,weight=500,align='left'){c.fillStyle=color;c.font=`${weight} ${size}px ${font}`;c.textAlign=align;c.textBaseline='middle';c.fillText(s,x,y)}
function paragraph(lines,x,y,size=78,color=C.ink,gap=1.29,weight=700){lines.forEach((s,i)=>text(s,x,y+i*size*gap,size,color,weight))}
function opacity(a,fn){c.save();c.globalAlpha*=clamp(a);fn();c.restore()}
function pill(s,x,y,{size=24,bg='#FFFFFF',color=C.ink,pad=23}={}){c.font=`600 ${size}px ${font}`;const w=c.measureText(s).width+pad*2;rr(x,y,w,size+28,Math.round((size+28)/2));c.fillStyle=bg;c.fill();text(s,x+pad,y+(size+28)/2,size,color,600);return w}
function shadowCard(x,y,w,h,r=22,color='white'){c.save();c.shadowColor='#64461924';c.shadowBlur=52;c.shadowOffsetY=22;rr(x,y,w,h,r);c.fillStyle=color;c.fill();c.restore()}
function base(t,key){
 const grad=c.createLinearGradient(0,0,W,H);grad.addColorStop(0,'#FFFDF8');grad.addColorStop(.55,'#FFF9ED');grad.addColorStop(1,'#FBEBD1');c.fillStyle=grad;c.fillRect(0,0,W,H);
 let g=c.createRadialGradient(1450+Math.sin(t*.18)*80,500,0,1450,550,820);g.addColorStop(0,'#FFE9BC88');g.addColorStop(1,'#FFF9EC00');c.fillStyle=g;c.fillRect(0,0,W,H);
 c.save();c.globalAlpha=.36;c.fillStyle=c.createPattern(noise,'repeat');c.fillRect(0,0,W,H);c.restore();
 c.strokeStyle='#D9B47724';c.lineWidth=1;for(let i=0;i<3;i++){c.beginPath();c.ellipse(1580+Math.sin(t*.15+i)*13,470,800+i*130,560+i*75,-.15,0,Math.PI*2);c.stroke()}
 if(key!=='intro'&&key!=='outro'){
  c.drawImage(images.logo,72,45,43,43);text('个人记忆助手',132,67,21,C.ink,600);text('演示数据',W-85,67,19,C.muted,500,'right');
 }
}
function copy(kicker,lines,sub,t,{x=82,y=330,size=77}={}){
 const p=enter(t,.7);opacity(p,()=>{const dy=(1-p)*35;text(kicker,x,y-93+dy,22,C.orange,700);paragraph(lines,x,y+dy,size);if(sub)text(sub,x,y+lines.length*size*1.29+22+dy,25,C.muted,500)})
}
function screen(key,t,{x=1200,y=550,w=1280,ry=-.055,rx=.015,rz=-.009,alpha=1,move=true,crop=false}={}){
 const p=enter(t,.85);mesh.material.map=textures[key];mesh.material.opacity=alpha;mesh.material.needsUpdate=true;
 mesh.scale.setScalar(w/1632*lerp(.90,1,p));mesh.position.set(x-960+(move?Math.sin(t*.38)*7:0),540-y-(1-p)*55,0);
 mesh.rotation.set(rx*(1-p*.65),ry*(1-p*.2),rz);mesh.updateMatrixWorld(true);
 c.save();c.fillStyle='#97653218';c.filter='blur(35px)';c.beginPath();c.ellipse(x,y+w*.30,w*.40,38,0,0,Math.PI*2);c.fill();c.restore();
 renderer.render(scene,camera);opacity(p,()=>{if(crop){c.beginPath();c.rect(715,100,1205,950);c.clip()}c.drawImage(renderer.domElement,0,0)});
 return function(pixelX,pixelY){const uv=new THREE.Vector3((pixelX+16-816),(484-(pixelY+52)),0);uv.applyMatrix4(mesh.matrixWorld).project(camera);return {x:(uv.x+1)*W/2,y:(1-uv.y)*H/2}}
}
function cursor(x,y,time,at){
 const p=ease((time-(at-.9))/.8);if(time<at-.9||time>at+1.05)return;
 const q=1-p;const xx=x+q*q*q*160+3*q*q*p*55+3*q*p*p*(-15),yy=y+q*q*q*110+3*q*q*p*145+3*q*p*p*30;const click=clamp((time-at)/.32);let press=Math.max(0,1-Math.abs(time-at-.03)/.1);
 if(time>=at){opacity(1-click,()=>{c.beginPath();c.arc(x,y,12+click*65,0,Math.PI*2);c.strokeStyle=C.orange;c.lineWidth=4*(1-click)+1;c.stroke()})}
 opacity(Math.min(1,p*3)*smooth((at+1.05-time)/.3),()=>{c.save();c.translate(xx,yy);c.scale(1-.12*press,1-.12*press);c.shadowColor='#30231455';c.shadowBlur=14;c.shadowOffsetY=5;c.beginPath();c.moveTo(0,0);c.lineTo(2,43);c.lineTo(13,33);c.lineTo(24,54);c.lineTo(33,49);c.lineTo(23,29);c.lineTo(39,26);c.closePath();c.fillStyle='white';c.fill();c.shadowColor='transparent';c.strokeStyle='#4F4236';c.lineWidth=2.1;c.stroke();c.restore()})
}
function clickOn(map,x,y,t,at){const p=map(x,y);cursor(p.x,p.y,t,at)}
function paperImage(key,x,y,w,h,rot=0,alpha=1){opacity(alpha,()=>{c.save();c.translate(x,y);c.rotate(rot);shadowCard(-w/2,-h/2,w,h,13);rr(-w/2,-h/2,w,h,13);c.clip();c.drawImage(images[key],-w/2,-h/2,w,h);c.restore()})}
function floatCard(label,sub,x,y,t,at,{w=360,angle=0}={}){const p=enter(t-at,.5);opacity(p,()=>{c.save();c.translate(x,y+30*(1-p));c.rotate(angle);shadowCard(0,0,w,146,24);rr(24,27,44,44,13);c.fillStyle='#FFF0CD';c.fill();text('✦',46,50,25,C.orange,500,'center');text(label,90,48,29,C.ink,600);text(sub,28,106,22,C.muted);c.restore()})}
function microTag(s,x,y,t,at){opacity(enter(t-at,.45),()=>pill(s,x,y,{size:23,bg:'#FFF0D5',color:'#986221'}))}
function slideFan(t){
 c.save();
 const p=enter(t,1),focus=smooth((t-1.6)/1.7);const ds=[{k:'slide-2',x:1250,y:405,w:860,r:-.08,a:.84},{k:'slide-3',x:1320,y:550,w:lerp(1000,1060,focus),r:lerp(.035,0,focus),a:1},{k:'slide-4',x:1510,y:lerp(785,865,focus),w:lerp(710,670,focus),r:lerp(.07,.035,focus),a:.96}];
 ds.forEach((d,i)=>{const pp=enter(t-i*.16,.75);paperImage(d.k,d.x+(1-pp)*(120-i*60),d.y+(1-pp)*80,d.w,d.w*9/16,d.r*(1.2-.2*p),d.a*pp)});
 c.restore();
}
function intro(t){
 const p=enter(t,.9);const iconSize=lerp(440,340,p);const ix=1420+Math.sin(t*.6)*12,iy=480+Math.cos(t*.7)*10;
 opacity(p,()=>{c.save();c.translate(ix,iy);c.rotate((1-p)*-.16);c.shadowColor='#D9993550';c.shadowBlur=85;c.shadowOffsetY=30;c.drawImage(images.logo,-iconSize/2,-iconSize/2,iconSize,iconSize);c.restore()});
 opacity(enter(t-.3,.65),()=>{text('PERSONAL MEMORY',86,220,23,C.orange,650);paragraph(['让每一段经历，','都有下一步。'],82,358,90);text('个人记忆助手',89,625,36,C.muted,500)});
 floatCard('项目经历','记下每一次解决问题',1090,737,t,.70,{w:385,angle:-.07});floatCard('研究笔记','把资料变成表达',1490,185,t,1.46,{w:335,angle:.075});
}
function chat(t){
 const at=CUES.chat;copy('01 / 从一次对话开始',['你说过的，','都能找回。'],'对话记忆 · 自动整理',t,{y:350});
 const zoom=1+.12*smooth((t-at+.2)/1.3);const map=screen(t<at+.12?'chat-before':'chat-after',t,{x:1250,y:570,w:1220*zoom,ry:-.07});
 const r=RECTS.chatSend;clickOn(map,r.x+r.width/2,r.y+r.height/2,t,at);microTag('项目职责已记录',1120,899,t,at+.4);
}
function memory(t){
 copy('02 / 建立你的个人档案',['经历，','有序积累。'],'项目 · 技能 · 荣誉 · 资料',t,{y:355});
 screen('memory',t,{x:1240,y:545,w:1210,ry:.065,rz:.009});
 floatCard('个人知识工作台','本人负责 · 技术方法 · 交付成果',855,730,t,.65,{w:550,angle:-.02});
 microTag('继续编辑，持续补充',1460,879,t,1.46);
}
function resumeEnter(t){
 copy('03 / AI简历',['从记忆，','到一页简历。'],'已有经历，成为求职表达',t,{y:340,size:75});
 const map=screen('resume',t,{x:1280,y:552,w:1250+60*smooth(t/4),ry:-.095});clickOn(map,145,411,t,CUES.resume);
 microTag('AI应用开发 · 单页精选',980,895,t,1.15);
}
function resumeEdit(t){
 copy('写清楚个人贡献',['你负责什么？','你解决了什么？'],'项目简介 / 主要工作 / 技术难题 / 成果',t,{x:80,y:345,size:67});
 const focus=smooth((t-1.5)/1.5);const map=screen(focus>.5?'resume-work':'resume-editor',t,{x:lerp(1250,1620,focus),y:lerp(530,-30,focus),w:lerp(1190,2320,focus),ry:lerp(-.05,-.018,focus),rz:0,crop:true});
 const r=RECTS.work;clickOn(map,r.x+r.width*.52,r.y+r.height*.5,t,CUES.edit);
 opacity(enter(t-3.6),()=>{pill('本人搭建…',89,765,{size:26,bg:'#FFF0D5',color:'#A96A21'});pill('本人实现…',89,843,{size:26,bg:'white',color:C.blue})});
}
function resumeResult(t){
 copy('把重要经历放在前面',['让优势，','一眼可见。'],'单页精选 · 专业排版 · 分项编辑',t,{y:348,size:80});
 const p=enter(t,.9);paperImage('resume-paper',1340,550,615,868,.024*(1-p)+.009,p);
 opacity(enter(t-.55),()=>{pill('PDF',84,760,{size:29,color:C.blue});pill('Word',219,760,{size:29,color:C.blue});pill('可继续编辑',387,760,{size:26,bg:'#FFF0D5',color:'#936222'})});
 opacity(enter(t-1.2),()=>{c.fillStyle=C.orange;rr(85,876,110,4,2);c.fill()});
}
function pptMaterials(t){
 copy('04 / 学术PPT',['论文原图，','也在场。'],'论文素材 · 手动截图 · 概念配图',t,{y:347,size:77});
 const map=screen(t<CUES.figure+.7?'ppt-materials':'ppt-figures',t,{x:1250,y:563,w:1250,ry:-.065,rz:-.005});
 const r=RECTS.importImage;clickOn(map,r.x+r.width/2,r.y+r.height/2,t,CUES.figure);
 paperImage('figure',1170,752,710,296,-.025,enter(t-CUES.figure-.3));
 microTag('图和内容，一起组织',1025,918,t,2.6);
}
function pptFlow(t){
 copy('先核对，再生成',['大纲可控，','表达有据。'],'保留关键内容与图示，继续编辑成果',t,{y:350,size:74});
 const key=t>CUES.outline+.65?'ppt-outline':'ppt-ready';const map=screen(key,t,{x:1250,y:550,w:1240+150*smooth((t-2)/4),ry:.07,rz:.005});const r=RECTS.outline;clickOn(map,r.x+r.width/2,r.y+r.height/2,t,CUES.outline);
 const labels=['整理素材','核对大纲','生成PPTX'];labels.forEach((s,i)=>{opacity(enter(t-1.1-i*1.1),()=>{const x=790+i*315,y=850;shadowCard(x,y,285,98,20,i===2?'#E99A31':'white');text(s,x+143,y+48,27,i===2?'white':C.ink,600,'center');if(i<2){text('→',x+302,y+48,30,C.orange,500,'center')}})});
}
function pptResult(t){copy('从研究资料到汇报',['你的研究，','值得好好呈现。'],'可编辑PPTX · 原图与方法流程',t,{y:340,size:71});slideFan(t)}
function todos(t){
 copy('05 / 日常工作也有条理',['下一件事，','心中有数。'],'待办事项 · 截止时间 · 附件记录',t,{y:360,size:76});const map=screen(t>CUES.todo+.1?'todos-complete':'todos',t,{x:1265,y:553,w:1240,ry:-.055});const r=RECTS.todo;clickOn(map,r.x+r.width/2,r.y+r.height/2,t,CUES.todo);
 microTag('把计划接回行动',1165,904,t,1.4);
}
function accounts(t){
 copy('06 / 独立的个人空间',['一台设备，','各自的记忆。'],'本地账号 · 独立资料 · 备份与恢复',t,{y:359,size:72});screen('accounts',t,{x:1280,y:548,w:1210,ry:.075,rz:.009});
}
function outro(t){
 const p=enter(t,.8),icon=lerp(196,170,p);opacity(p,()=>{c.save();c.shadowColor='#BD832C34';c.shadowBlur=55;c.shadowOffsetY=22;c.drawImage(images.logo,960-icon/2,166,icon,icon);c.restore()});
 opacity(enter(t-.22,.75),()=>{text('个人记忆助手',960,440,83,C.ink,700,'center');text('让记忆成为更好的自己',960,575,43,C.muted,500,'center')});
 opacity(enter(t-.75),()=>{const words=['个人记忆','AI简历','学术PPT'];c.font=`600 28px ${font}`;let x=(W-words.reduce((n,w)=>n+c.measureText(w).width+70,0)-48)/2;for(const word of words)x+=pill(word,x,698,{size:28,bg:'#FFFFFF',color:C.blue,pad:35})+24});
 c.fillStyle=C.orange;rr(906,844,108,5,2);c.fill();
}
const DRAW={intro,chat,memory,'resume-enter':resumeEnter,'resume-edit':resumeEdit,'resume-result':resumeResult,'ppt-materials':pptMaterials,'ppt-flow':pptFlow,'ppt-result':pptResult,todos,accounts,outro};
function frame(time){
 time=clamp(Number(time)||0,0,59.999);const s=SCENES.find(s=>time>=s.start&&time<s.end)||SCENES.at(-1);const local=time-s.start;base(time,s.key);DRAW[s.key](local);
 // Transitions brighten at actual detected transients; retain readable brand hold at the end.
 const startFlash=s.start?Math.max(0,1-local/.18):0;opacity(startFlash*.60,()=>{c.fillStyle='#FFFDF7';c.fillRect(0,0,W,H)});
}
function snap(t,max=.18){const a=MUSIC.bass_onsets.reduce((best,v)=>Math.abs(v-t)<Math.abs(best-t)?v:best,t+999);return Math.abs(a-t)<max?a:t}
async function load(){
 MUSIC=await fetch('./music.json').then(r=>r.json());
 RECTS=(await fetch('./assets/capture-manifest.json').then(r=>r.json())).rects;
 const defs=[['intro',0],['chat',3.822],['memory',8.408],['resume-enter',12.994],['resume-edit',17.580],['resume-result',25.223],['ppt-materials',29.809],['ppt-flow',35.924],['ppt-result',43.567],['todos',48.153],['accounts',52.739],['outro',55.796]];
 SCENES=defs.map(([key,start],i)=>({key,start:i?snap(start):0,end:i<defs.length-1?snap(defs[i+1][1]):60}));
 CUES={};for(const [key,sceneKey,offset] of [['chat','chat',1.95],['resume','resume-enter',1.2],['edit','resume-edit',2.32],['figure','ppt-materials',2.3],['outline','ppt-flow',1.25],['todo','todos',1.0]]){const s=SCENES.find(s=>s.key===sceneKey);CUES[key]=snap(s.start+offset,.45)-s.start}
 const keys=['chat-before','chat-after','memory','resume','resume-editor','resume-work','resume-paper','ppt','ppt-materials','ppt-figures','ppt-ready','ppt-outline','todos','todos-complete','accounts','slide-1','slide-2','slide-3','slide-4','slide-5','slide-6','figure'];
 for(const k of keys){const img=new Image();img.src=`./assets/${k}.png`;await img.decode();images[k]=img;if(!k.startsWith('slide-')&&!['resume-paper','figure'].includes(k)){const plate=document.createElement('canvas');plate.width=1632;plate.height=968;const p=plate.getContext('2d');p.beginPath();p.roundRect(0,0,1632,968,25);p.fillStyle='#FFFFFF';p.fill();p.save();p.clip();p.fillStyle='#FFFCF7';p.fillRect(0,0,1632,52);p.font=`500 20px ${font}`;p.fillStyle='#857362';p.textAlign='center';p.fillText('个人记忆助手',816,34);p.fillStyle='#C3B5A0';p.fillRect(1500,25,16,2);p.strokeStyle='#C3B5A0';p.strokeRect(1544,20,13,13);p.beginPath();p.moveTo(1590,20);p.lineTo(1603,33);p.moveTo(1603,20);p.lineTo(1590,33);p.stroke();p.drawImage(img,16,52,1600,900);p.restore();const tx=new THREE.CanvasTexture(plate);tx.colorSpace=THREE.SRGBColorSpace;tx.minFilter=THREE.LinearFilter;textures[k]=tx}}
 const logo=new Image();logo.src='../../assets/desktop-icon.png';await logo.decode();images.logo=logo;
 await document.fonts.ready;
 window.__seek=frame;window.__timeline={scenes:SCENES,cues:CUES,music_start:MUSIC.music_start};window.__promoReady=true;
 const qs=new URLSearchParams(location.search);if(qs.has('t')){document.querySelector('#play').remove();frame(Number(qs.get('t')));return}
 frame(0);document.querySelector('#play').onclick=async()=>{document.querySelector('#play').remove();const audio=document.querySelector('#music');audio.currentTime=MUSIC.music_start;await audio.play();function tick(){const t=audio.currentTime-MUSIC.music_start;frame(t);if(t<60)requestAnimationFrame(tick);else audio.pause()}requestAnimationFrame(tick)};
}
let ENC;
window.__encodeInit=async(fps=30)=>{
 const cfg={codec:'avc1.640028',width:W,height:H,bitrate:15_000_000,framerate:fps,latencyMode:'quality'};if(!(await VideoEncoder.isConfigSupported(cfg)).supported)throw Error('1080p H264 encoder unavailable');
 const target=new Mp4Muxer.ArrayBufferTarget(),muxer=new Mp4Muxer.Muxer({target,video:{codec:'avc',width:W,height:H,frameRate:fps},fastStart:'in-memory'});
 ENC={fps,muxer,target,error:null,frame:0};ENC.encoder=new VideoEncoder({output:(chunk,meta)=>muxer.addVideoChunk(chunk,meta),error:e=>ENC.error=String(e)});ENC.encoder.configure(cfg);
};
window.__encodeChunk=async(a,b)=>{for(let i=a;i<b;i++){frame(i/ENC.fps);const vf=new VideoFrame(canvas,{timestamp:Math.round(i*1e6/ENC.fps),duration:Math.round(1e6/ENC.fps)});ENC.encoder.encode(vf,{keyFrame:i%90===0});vf.close();while(ENC.encoder.encodeQueueSize>5)await new Promise(r=>setTimeout(r,1));ENC.frame=i+1}return {encoded:ENC.frame,error:ENC.error}};
window.__encodeFinish=async()=>{await ENC.encoder.flush();ENC.muxer.finalize();const bytes=new Uint8Array(ENC.target.buffer);window.__b64chunks=[];for(let i=0;i<bytes.length;i+=1<<20){let b='';for(let j=i;j<Math.min(i+(1<<20),bytes.length);j+=32768)b+=String.fromCharCode(...bytes.subarray(j,Math.min(j+32768,i+(1<<20),bytes.length)));window.__b64chunks.push(btoa(b))}return {bytes:bytes.length,chunks:window.__b64chunks.length,error:ENC.error}};
load().catch(e=>{window.__promoError=String(e);console.error(e)});
