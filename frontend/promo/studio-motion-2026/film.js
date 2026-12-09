import * as THREE from '../three.module.js';
import {createPptMotion} from './ppt-motion.js';

const W=1920,H=1080,canvas=document.querySelector('#film'),c=canvas.getContext('2d',{alpha:false});
const FONT='"Microsoft YaHei UI","Microsoft YaHei",sans-serif';
const COL={ink:'#302B27',orange:'#EE9C36',blue:'#224D73',cream:'#FFFAF0',dark:'#071522',white:'#F9FAFC',muted:'#827567'};
const images={},plates={},tex={};let MUSIC,SCENES,PP,ENC,DURATION=73.4,CUES;
const clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x));
const mix=(a,b,p)=>a+(b-a)*p;
const smooth=x=>{x=clamp(x);return x*x*(3-2*x)};
const out=x=>1-Math.pow(1-clamp(x),4);
const tween=(t,a,b)=>smooth((t-a)/(b-a));
const vec=(a,b,p)=>Object.fromEntries(Object.keys(a).map(k=>[k,mix(a[k],b[k]??a[k],p)]));
const uiScene=new THREE.Scene(),uiCamera=new THREE.PerspectiveCamera(2*Math.atan(H/3200)*180/Math.PI,W/H,1,10000);uiCamera.position.z=1600;
const uiRenderer=new THREE.WebGLRenderer({alpha:true,antialias:true,preserveDrawingBuffer:true});uiRenderer.setSize(W,H);uiRenderer.outputColorSpace=THREE.SRGBColorSpace;uiRenderer.setClearColor(0,0);
const uiMesh=new THREE.Mesh(new THREE.PlaneGeometry(1632,968),new THREE.MeshBasicMaterial({transparent:true}));uiScene.add(uiMesh);
const layer=document.createElement('canvas');layer.width=1632;layer.height=968;const lc=layer.getContext('2d');const liveTex=new THREE.CanvasTexture(layer);liveTex.colorSpace=THREE.SRGBColorSpace;liveTex.minFilter=THREE.LinearFilter;

function round(x,y,w,h,r=20,ctx=c){ctx.beginPath();ctx.roundRect(x,y,w,h,r)}
function alpha(a,fn){c.save();c.globalAlpha*=clamp(a);fn();c.restore()}
function text(s,x,y,size=36,color=COL.ink,weight=600,align='left',ctx=c){ctx.fillStyle=color;ctx.font=`${weight} ${size}px ${FONT}`;ctx.textAlign=align;ctx.textBaseline='middle';ctx.fillText(s,x,y)}
function card(x,y,w,h,{r=22,color='#fff',glow=false}={}){c.save();c.shadowColor=glow?'#F4A13650':'#5742252B';c.shadowBlur=glow?75:38;c.shadowOffsetY=14;round(x,y,w,h,r);c.fillStyle=color;c.fill();c.restore()}
function line(x1,y1,x2,y2,color=COL.orange,width=3){c.strokeStyle=color;c.lineWidth=width;c.beginPath();c.moveTo(x1,y1);c.lineTo(x2,y2);c.stroke()}
function pill(s,x,y,{size=26,color=COL.blue,bg='white'}={}){c.font=`600 ${size}px ${FONT}`;const w=c.measureText(s).width+44;round(x,y,w,size+28,30);c.fillStyle=bg;c.fill();text(s,x+22,y+(size+28)/2,size,color);return w}
function wrap(s,width,size=28){c.font=`500 ${size}px ${FONT}`;const rows=[];let row='';for(const ch of Array.from(s)){if(c.measureText(row+ch).width>width){rows.push(row);row=''}row+=ch}if(row)rows.push(row);return rows}
function para(s,x,y,width,size=28,color=COL.ink,leading=1.6){wrap(s,width,size).forEach((v,i)=>text(v,x,y+i*size*leading,size,color,500))}
function kinetic(words,x,y,t,{size=80,color=COL.ink,gap=.17,align='center'}={}){
 words.forEach((s,i)=>{const p=out((t-i*gap)/.55);alpha(p,()=>{c.save();c.translate(x+(1-p)*(i%2?70:-70),y+i*size*1.18+40*(1-p));c.scale(mix(.88,1,p),mix(.88,1,p));text(s,0,0,size,color,700,align);c.restore()})})
}
function bg(t,dark=false){
 const g=c.createLinearGradient(0,0,W,H);g.addColorStop(0,dark?'#04101C':'#FFFDF8');g.addColorStop(1,dark?'#102B40':'#FBE8C9');c.fillStyle=g;c.fillRect(0,0,W,H);
 const rg=c.createRadialGradient(1000+Math.sin(t*.5)*350,620+Math.cos(t*.4)*140,0,960,610,dark?1020:1050);rg.addColorStop(0,dark?'#ED9A3225':'#FFDA9750');rg.addColorStop(1,'#EE9A3200');c.fillStyle=rg;c.fillRect(0,0,W,H);
 c.save();c.strokeStyle=dark?'#51728A20':'#C99C5520';c.lineWidth=1;for(let i=-4;i<8;i++){c.beginPath();c.moveTo(i*270+Math.sin(t*.3)*70,200);c.lineTo(i*380-800,1080);c.stroke()}c.restore();
}
function hud(dark=false){c.drawImage(images.logo,65,34,39,39);text('个人记忆助手',117,55,23,dark?COL.white:COL.ink);text('演示数据',1855,55,20,dark?'#AEBFCD':COL.muted,500,'right')}
function heading(s,t,{y=132,size=66,color=COL.ink,sub='',align='center',x=960,backdrop=false}={}){const p=out(t/.55);if(backdrop){const gr=c.createLinearGradient(0,0,0,260);gr.addColorStop(0,'#FFFCF7');gr.addColorStop(.7,'#FFFCF7');gr.addColorStop(1,'#FFFCF700');c.fillStyle=gr;c.fillRect(0,0,W,260)}alpha(p,()=>{text(s,x,y+(1-p)*35,size,color,700,align);if(sub)text(sub,x,y+62+(1-p)*30,25,color===COL.white?'#A9BDC9':COL.muted,500,align)})}
function bottom(s,dark=false){const gr=c.createLinearGradient(0,935,0,1080);gr.addColorStop(0,dark?'#06142000':'#FFF8EC00');gr.addColorStop(1,dark?'#061420F5':'#FFF8ECF5');c.fillStyle=gr;c.fillRect(0,935,W,145);text(s,960,1010,29,dark?COL.white:COL.ink,600,'center')}
function paper(key,x,y,w,{angle=0,opacity=1}={}){const im=images[key],h=w*im.height/im.width;alpha(opacity,()=>{c.save();c.translate(x,y);c.rotate(angle);card(-w/2,-h/2,w,h);round(-w/2,-h/2,w,h);c.clip();c.drawImage(im,-w/2,-h/2,w,h);c.restore()});return {x,y,w,h}}
function imageCrop(key,sx,sy,sw,sh,x,y,w,h){card(x,y,w,h);c.save();round(x,y,w,h);c.clip();c.drawImage(images[key],sx,sy,sw,sh,x,y,w,h);c.restore()}
function note(x,y,w,h,t,{scale=1,angle=0,title='个人知识工作台',dark=false}={}){
 c.save();c.translate(x,y);c.rotate(angle);c.scale(scale,scale);card(-w/2,-h/2,w,h,{color:dark?'#173349':'#FFFFFF'});
 text('项目笔记',-w/2+42,-h/2+42,22,dark?'#B9CBD6':COL.muted);text(title,-w/2+42,-h/2+105,42,dark?COL.white:COL.ink,700);
 const s='本人独立开发个人知识工作台，使用Python、FastAPI和Vue，完成记忆检索、账号隔离、文档导入、简历编辑与PPT导出；模型服务不可用时保留关键词检索，并通过来源核对组织内容。';
 const visible=s.slice(0,Math.floor(out(t/1.9)*s.length));para(visible,-w/2+42,-h/2+192,w-84,27,dark?'#CFDCE5':COL.muted,1.75);
 line(-w/2+42,h/2-66,w/2-42,h/2-66,dark?'#426174':'#E8DDCE',1);text('合成演示资料',-w/2+42,h/2-34,19,dark?'#92AABC':COL.muted,500);c.restore()
}
function windowUI(key,pose,{live=null,opacity=1}={}){
 const {x=960,y=570,w=1500,ry=0,rx=0,rz=0}=pose;
 uiMesh.material.map=live?liveTex:tex[key];uiMesh.material.opacity=opacity;uiMesh.material.needsUpdate=true;uiMesh.scale.setScalar(w/1632);uiMesh.position.set(x-960,540-y,0);uiMesh.rotation.set(rx,ry,rz);uiMesh.updateMatrixWorld(true);
 uiRenderer.render(uiScene,uiCamera);c.drawImage(uiRenderer.domElement,0,0);
 return (px,py)=>{const v=new THREE.Vector3(px+16-816,484-(py+52),0);v.applyMatrix4(uiMesh.matrixWorld).project(uiCamera);return {x:(v.x+1)*W/2,y:(1-v.y)*H/2}}
}
function focusPose(px,py,w,{x=960,y=575,ry=0,rz=0}={}){return {x:x-(px+16-816)*w/1632,y:y-(py+52-484)*w/1632,w,ry,rx:0,rz}}
function pointer(x,y,t,at,{dx=240,dy=170}={}){
 if(t<at-.7||t>at+.85)return;const p=out((t-at+.7)/.66),q=1-p;const xx=x+q*q*q*dx+3*q*q*p*dx*.25-3*q*p*p*30,yy=y+q*q*q*dy+3*q*q*p*dy*.8+3*q*p*p*20;
 const hit=clamp((t-at)/.4),press=Math.max(0,1-Math.abs(t-at-.05)/.11);
 if(t>=at){alpha(1-hit,()=>{c.beginPath();c.arc(x,y,14+hit*78,0,Math.PI*2);c.lineWidth=5*(1-hit)+1;c.strokeStyle=COL.orange;c.stroke()})}
 alpha(Math.min(1,p*4)*smooth((at+.85-t)/.25),()=>{c.save();c.translate(xx,yy);c.scale(1-.18*press,1-.18*press);c.shadowColor='#00121B66';c.shadowBlur=13;c.beginPath();c.moveTo(0,0);c.lineTo(2,39);c.lineTo(13,29);c.lineTo(23,49);c.lineTo(32,44);c.lineTo(22,25);c.lineTo(36,23);c.closePath();c.fillStyle='white';c.fill();c.shadowColor='transparent';c.strokeStyle='#304256';c.lineWidth=2;c.stroke();c.restore()})
}
function typed(ctx,s,x,y,size,t,delay=0,duration=1.5,color=COL.ink){const n=Math.floor(clamp((t-delay)/duration)*s.length);text(s.slice(0,n),x,y,size,color,500,'left',ctx);if(t>delay&&t<delay+duration+.25&&Math.floor(t*5)%2===0){ctx.font=`500 ${size}px ${FONT}`;const xx=x+ctx.measureText(s.slice(0,n)).width;ctx.fillStyle=COL.orange;ctx.fillRect(xx+3,y-size*.45,2,size)}}
function livePlate(key,paint){lc.clearRect(0,0,1632,968);lc.drawImage(plates[key],0,0);lc.save();lc.translate(16,52);paint(lc);lc.restore();liveTex.needsUpdate=true}
function plateTextRect(ctx,x,y,w,h,color='#fff'){ctx.fillStyle=color;ctx.fillRect(x,y,w,h)}
function clickTime(key){const s=SCENES.find(s=>s.key===key);return CUES.find(v=>v.scene===key&&v.type==='click')?.time-s.start}

function intro(t,d){
 const reveal=tween(t,1.25,2.45);bg(t);alpha(reveal,()=>bg(t,true));
 alpha(1-reveal*1.65,()=>{kinetic(['把经历，'],960,360,t,{size:132});kinetic(['变成作品。'],960,540,t-.38,{size:132,color:COL.orange});text('记忆 · 简历 · 学术汇报',960,760,30,COL.muted,500,'center')});
 alpha(reveal,()=>{c.drawImage(images.logo,mix(1390,818,reveal),mix(310,280,reveal),mix(230,284,reveal),mix(230,284,reveal));text('个人记忆助手',960,675,83,COL.white,700,'center')});
 const cards=[['项目经历',270,260,-.1],['研究资料',1370,690,.09],['个人技能',250,760,.055]];cards.forEach(([s,x,y,a],i)=>{const p=out((t-.55-i*.29)/.6),fly=tween(t,1.35,2.35);alpha(p*(1-fly),()=>{c.save();c.translate(mix(x,960,fly),mix(y,440,fly)+(1-p)*140);c.rotate(a);card(-165,-56,330,112);text(s,0,0,32,COL.ink,600,'center');c.restore()})});
}
function chat(t,d){
 bg(t);const at=clickTime('chat');
 livePlate(t<at+.12?'chat-before':'chat-after',ctx=>{
  if(t<at+.12){plateTextRect(ctx,400,792,610,44);typed(ctx,'记住：本人独立完成个人知识工作台，负责记忆检索、账号隔离和简历导出。',408,814,13,t,.4,1.7)}
  else{plateTextRect(ctx,385,488,275,130);typed(ctx,'已记下你的项目职责与成果。',386,496,13,t,at+.12,.5);typed(ctx,'个人知识工作台',386,525,14,t,at+.42,.35,'#C98120');typed(ctx,'• 本人负责：记忆检索、账号隔离、简历导出。',386,552,12,t,at+.75,.7);typed(ctx,'• 技术栈：Python、FastAPI、Vue。',386,578,12,t,at+1.2,.6)}
 });
 const fit={x:960,y:605,w:1420,ry:.08,rx:.01,rz:0},focus=focusPose(775,803,2770,{x:970,y:600,ry:-.025}),reply=focusPose(715,507,2040,{x:970,y:575,ry:.025});
 const a=tween(t,.4,1.2),b=tween(t,at+.3,at+1.2);const pose=vec(vec(fit,focus,a),reply,b);const map=windowUI('chat-before',pose,{live:true});const p=map(1080,815);pointer(p.x,p.y,t,at);
 heading('说出来，记下来。',t,{size:64,backdrop:true});bottom(t<at?'一次对话，记录本人做过的工作':'职责、技术和成果，逐步形成个人档案');
}
function memory(t,d){
 bg(t);const p=out(t/.8),exit=tween(t,d-.6,d);windowUI('memory',{x:mix(1880,960,p)-exit*550,y:610,w:mix(1180,1440,p),ry:mix(-.28,.08,p),rz:-.025});
 const labels=['本人负责','技术难点','交付成果'];labels.forEach((s,i)=>{const a=out((t-.65-i*.22)/.5);alpha(a*(1-exit),()=>{const x=350+i*610;c.save();c.translate(x,770+(1-a)*120);c.rotate((i-1)*.05);card(-210,-64,420,128,{glow:i===1});text(s,0,0,38,COL.ink,700,'center');c.restore()})});heading('经历，不再散落。',t,{size:67});
}
function resumeBefore(t,d){
 bg(t,true);const p=out(t/.7),focus=tween(t,1.1,d-.5);
 note(mix(820,715,focus),610,740,625,t,{scale:mix(.9,1.03,p),angle:mix(-.06,-.025,focus),dark:true});
 const labels=['我做了什么？','难点怎么解决？','成果在哪里？'];labels.forEach((s,i)=>alpha(out((t-.85-i*.45)/.55),()=>{const x=1395+(1-out((t-.85-i*.45)/.55))*180,y=370+i*175;card(x-245,y-62,490,124,{color:'#FAF9F5',glow:i===1});text(s,x,y,35,COL.ink,700,'center')}));
 heading('经历很多，优势在哪？',t,{color:COL.white,size:69});bottom('从原始项目笔记，整理出个人贡献',true)
}
function resumeEdit(t,d){
 bg(t);const at=clickTime('resume-edit');livePlate('resume-work',ctx=>{plateTextRect(ctx,365,835,495,44);typed(ctx,'本人搭建FastAPI后端与Vue简历界面，完成三层记忆与账号隔离。',367,844,13,t,at+.08,1.1);typed(ctx,'本人实现文件导入、SSE进度、结构化简历编辑及PPT导出。',367,866,13,t,at+.7,1.1)});
 const fit={x:960,y:590,w:1600,ry:-.08,rx:0,rz:0},focused=focusPose(600,777,2950,{x:990,y:565,ry:.018});
 const preview=focusPose(1230,597,2440,{x:970,y:575,ry:-.025});const pan=tween(t,3.7,d-.6),pose=vec(vec(fit,focused,tween(t,.35,1.8)),preview,pan);const map=windowUI('resume-work',pose,{live:true});const pt=map(580,852);pointer(pt.x,pt.y,t,at);
 heading('写清楚：本人负责了什么。',t,{size:61,backdrop:true});
 alpha(out((t-3)/.55)*(1-pan),()=>{pill('本人搭建',122,890,{bg:'#FFF0CC',color:'#AA6D25'});pill('本人实现',365,890,{bg:'#EAF1F8',color:COL.blue})});bottom(pan>.7?'分项编辑，实时查看简历预览':'项目简介 → 主要工作 → 技术难题 → 成果亮点');
}
function resumeTransform(t,d){
 bg(t);const p=tween(t,.45,2.2),settle=tween(t,2.25,d-.4);
 note(mix(500,300,p),570,600,555,t,{scale:mix(1,.65,p),angle:mix(-.065,-.14,p)});
 paper('resume-paper',mix(1450,1150,p),590,mix(290,555,p),{angle:mix(.13,.008,p),opacity:out(t/.7)});
 const chunks=[['主要工作','本人搭建后端与简历界面'],['技术难点','账号隔离与来源核对'],['成果亮点','PDF / Word / PPTX']];
 chunks.forEach(([s,sub],i)=>{const flight=tween(t,.75+i*.4,2.65+i*.3);const x=mix(600,1140,flight),y=mix(430+i*150,400+i*118,flight);alpha(Math.sin(Math.PI*clamp(flight))*.9,()=>{card(x-230,y-64,460,128,{glow:true});text(s,x-195,y-22,27,COL.orange,700);text(sub,x-195,y+24,23,COL.ink,500)})});
 alpha(settle,()=>{c.save();c.translate(1540,465);card(-220,-100,440,260);text('分项表达',-175,-42,35,COL.ink,700);para('让面试官看到你的职责、方法与交付。',-175,25,345,26,COL.muted);c.restore()});heading('从项目笔记，到专业简历。',t,{size:63});
}
function resumeResult(t,d){
 bg(t);const move=tween(t,0,1.3),close=tween(t,1.8,3.1);
 paper('resume-paper',mix(1135,790,move),590,mix(555,575,move),{angle:mix(.03,-.012,move)});
 alpha(close,()=>{imageCrop('resume-paper',55,298,665,412,1160,302,610,380);text('本人负责 · 技术难题 · 成果',1465,257,26,COL.orange,600,'center')});
 alpha(out((t-.55)/.6),()=>{let x=1175;for(const s of ['PDF','Word'])x+=pill(s,x,775,{size:32})+25;text('可继续编辑',1175,880,33,COL.blue,600)});
 heading('让优势，一眼可见。',t,{size:70});
}
function pptSource(t,d){
 bg(t,true);const at=clickTime('ppt-source'),p=tween(t,.4,1.65);
 windowUI('ppt-materials',{x:mix(1140,1380,p),y:590,w:mix(1390,1120,p),ry:mix(-.10,-.17,p),rz:.025});
 paper('research-paper',mix(-160,525,out(t/.8)),580,750,{angle:mix(-.13,-.035,p)});
 const g=out((t-at-.1)/.75);paper('figure',mix(520,960,g),mix(670,700,g),mix(300,1040,g),{angle:mix(-.02,.01,g),opacity:g});
 const map=windowUI('ppt-materials',{x:1380,y:590,w:1120,ry:-.17,rz:.025},{opacity:.8});const point=map(378,483);pointer(point.x,point.y,t,at);
 // Source document and illustration form the hero while the real import UI remains behind.
 paper('research-paper',525,570,600,{angle:-.045,opacity:1-g*.5});paper('figure',960,705,mix(420,1040,g),{angle:.006,opacity:g});
 heading('原文、原图，一起进入汇报。',t,{size:62,color:COL.white});bottom('论文原图 · 手动截图 · 配图说明',true)
}
function pptBuild(t,d){
 bg(t,true);const at=clickTime('ppt-build'),p=out(t/.85);const pose={x:mix(1450,1320,p),y:540,w:mix(850,1110,p),ry:mix(-.3,-.1,p),rz:.018};const map=windowUI(t>at+.65?'ppt-outline':'ppt-ready',pose);
 const pt=map(352,867);pointer(pt.x,pt.y,t,at);
 const steps=[['整理素材','论文、原图和说明'],['核对大纲','逐页调整重点与配图'],['生成成果','可编辑PPTX']];
 steps.forEach(([label,sub],i)=>{const a=out((t-.5-i*.7)/.65),active=t>at+i*.55;alpha(a,()=>{const x=145+(1-a)*-260,y=290+i*192;card(x,y,585,157,{color:active?'#F7F8FA':'#163349',glow:active&&i===2});text(String(i+1).padStart(2,'0'),x+32,y+49,31,COL.orange);text(label,x+113,y+47,37,active?COL.ink:COL.white,700);text(sub,x+113,y+109,24,active?COL.muted:'#A9C0D1',500);line(x+32,y+149,x+32+(520*tween(t,at+i*.55,at+i*.55+.8)),y+149,COL.orange,4)})});
 heading('确认大纲，让表达可控。',t,{size:62,color:COL.white});bottom('资料 → 内容 → 配图 → 可编辑成果',true)
}
function workbench(t,d){
 bg(t);const p=tween(t,.4,1.8),at=clickTime('workbench');windowUI(t<at+.1?'todos':'todos-complete',{x:mix(840,455,p),y:600,w:mix(1380,1080,p),ry:mix(.02,.12,p),rz:-.045});
 alpha(p,()=>windowUI('accounts',{x:1450,y:620,w:1030,ry:-.14,rz:.035}));
 if(t<at+.8){const pose={x:mix(840,455,p),y:600,w:mix(1380,1080,p),ry:mix(.02,.12,p),rz:-.045};const mp=windowUI(t<at+.1?'todos':'todos-complete',pose);const q=mp(704,335);pointer(q.x,q.y,t,at)}
 heading('把计划接回行动。',t,{size:67});bottom('待办事项 · 独立账号 · 本地备份');
}
function hero(t,d){
 bg(t,true);const p=out(t/.8),fly=tween(t,1.3,d-.25);
 const windows=[['chat-after',420,390,850,-.12],['resume',1480,400,900,.09],['ppt-outline',1060,780,940,.04]];
 windows.forEach(([key,x,y,w,angle],i)=>{const a=out((t-i*.13)/.7);alpha(a*clamp(1-fly*1.9),()=>windowUI(key,{x:mix(x,960,fly)+(1-a)*(i-1)*300,y:mix(y,500,fly),w:w*(1-fly*.45),ry:(i-1)*.13,rz:angle*(1-fly)}))});
 alpha(p,()=>{const size=mix(170,310,fly);c.save();c.shadowColor='#FAA83D88';c.shadowBlur=75;c.drawImage(images.logo,960-size/2,480-size/2,size,size);c.restore()});
 alpha(out((fly-.55)/.35),()=>{text('记住经历，表达价值。',960,780,75,COL.white,700,'center')});
}
function outro(t,d){
 bg(t,true);const p=out(t/.6);c.save();c.translate(960,350);c.rotate((1-p)*-.12);const sz=mix(220,190,p);c.shadowColor='#F0A34766';c.shadowBlur=70;c.drawImage(images.logo,-sz/2,-sz/2,sz,sz);c.restore();
 kinetic(['个人记忆助手'],960,570,t-.15,{size:87,color:COL.white});alpha(out((t-.55)/.65),()=>text('让记忆成为更好的自己',960,711,41,'#C3CFD8',500,'center'));
 alpha(out((t-.9)/.6),()=>{const words=['个人记忆','AI简历','学术PPT'];c.font=`600 27px ${FONT}`;let x=(W-words.reduce((n,s)=>n+c.measureText(s).width+44,0)-44)/2;for(const s of words)x+=pill(s,x,840,{size:27,bg:'#17354A',color:'#E9F0F5'})+22})
}
const DRAW={intro,chat,memory,'resume-before':resumeBefore,'resume-edit':resumeEdit,'resume-transform':resumeTransform,'resume-result':resumeResult,'ppt-source':pptSource,'ppt-build':pptBuild,workbench,hero,outro};
function frame(time){
 const s=SCENES.find(s=>time>=s.start&&time<s.end)||SCENES.at(-1);const t=clamp(time-s.start,0,s.end-s.start),d=s.end-s.start;
 if(s.key.startsWith('ppt-')&&['ppt-orbit','ppt-focus','ppt-wall'].includes(s.key))PP.draw(c,s.key,t,d);else DRAW[s.key](t,d);
 if(!['intro','outro'].includes(s.key))hud(s.dark);
 // Fast directional shutter on selected beats, with a short accent rather than a long white flash.
 if(s.start>0&&t<.2){const p=t/.2;c.fillStyle=s.dark?'#071522':'#FFF9EE';const gap=mix(390,0,p);for(let i=0;i<6;i++)c.fillRect(i*320+(i%2?320*p:-320*p),0,gap,H);c.fillStyle=COL.orange;c.fillRect(W*p,0,5*(1-p),H)}
}
function snap(t,max=.18){const a=MUSIC.bass_onsets.reduce((b,v)=>Math.abs(v-t)<Math.abs(b-t)?v:b,t+1000);return Math.abs(a-t)<=max?a:t}
async function load(){
 MUSIC=await fetch('./music.json').then(r=>r.json());DURATION=MUSIC.duration;
 const defs=[['intro',0,true],['chat',4.586,false],['memory',9.172,false],['resume-before',12.229,true],['resume-edit',16.815,false],['resume-transform',23.694,false],['resume-result',29.809,false],['ppt-source',33.632,true],['ppt-build',39.747,true],['ppt-orbit',45.862,true],['ppt-focus',51.977,true],['ppt-wall',58.092,true],['workbench',62.678,false],['hero',66.118,true],['outro',69.940,true]];
 SCENES=defs.map(([key,start,dark],i)=>({key,start:i?snap(start):0,end:i<defs.length-1?snap(defs[i+1][1]):DURATION,dark}));
 CUES=[];for(const [key,offset] of [['chat',2.35],['resume-edit',1.7],['ppt-source',2.25],['ppt-build',1.65],['workbench',1.3]]){const s=SCENES.find(s=>s.key===key);CUES.push({scene:key,time:snap(s.start+offset,.42),type:'click',gain:1})}
 for(const s of SCENES.slice(1)){if(!['memory','resume-result','workbench','outro'].includes(s.key))CUES.push({scene:s.key,time:s.start,type:'whoosh',gain:.42,duration:.38})}
 CUES.push({time:SCENES.find(s=>s.key==='ppt-orbit').start+.12,type:'impact',gain:.35});
 const keys=['chat-before','chat-after','memory','resume','resume-editor','resume-work','resume-paper','ppt-materials','ppt-figures','ppt-ready','ppt-outline','todos','todos-complete','accounts','figure','slide-1','slide-2','slide-3','slide-4','slide-5','slide-6'];
 for(const key of keys){const im=new Image();im.src=`../studio-2026/assets/${key}.png`;await im.decode();images[key]=im;if(!key.startsWith('slide-')&&!['resume-paper','figure'].includes(key)){
  const plate=document.createElement('canvas');plate.width=1632;plate.height=968;const p=plate.getContext('2d');p.beginPath();p.roundRect(0,0,1632,968,24);p.fillStyle='#fff';p.fill();p.save();p.clip();p.fillStyle='#FFFCF7';p.fillRect(0,0,1632,52);p.font=`500 19px ${FONT}`;p.textAlign='center';p.fillStyle='#776A5B';p.fillText('个人记忆助手',816,33);p.fillStyle='#C1B49F';p.fillRect(1501,25,16,2);p.strokeStyle='#C1B49F';p.strokeRect(1544,20,13,13);p.beginPath();p.moveTo(1588,20);p.lineTo(1600,32);p.moveTo(1600,20);p.lineTo(1588,32);p.stroke();p.drawImage(im,16,52,1600,900);p.restore();plates[key]=plate;const tx=new THREE.CanvasTexture(plate);tx.colorSpace=THREE.SRGBColorSpace;tx.minFilter=THREE.LinearFilter;tex[key]=tx
 }}
 const logo=new Image();logo.src='../../assets/desktop-icon.png';await logo.decode();images.logo=logo;
 const paper=new Image();paper.src='./assets/research-paper.png';await paper.decode();images['research-paper']=paper;
 await document.fonts.ready;PP=createPptMotion(images,W,H);
 window.__seek=frame;window.__timeline={duration:DURATION,music_start:MUSIC.music_start,scenes:SCENES,cues:CUES,version:'motion-2026'};window.__promoReady=true;
 const q=new URLSearchParams(location.search);if(q.has('t')){document.querySelector('#play').remove();frame(Number(q.get('t')));return}frame(0);
 document.querySelector('#play').onclick=async()=>{document.querySelector('#play').remove();const music=document.querySelector('#music');music.currentTime=MUSIC.music_start;await music.play();const tick=()=>{const t=music.currentTime-MUSIC.music_start;frame(Math.min(t,DURATION-.001));if(t<DURATION)requestAnimationFrame(tick);else music.pause()};requestAnimationFrame(tick)}
}
window.__encodeInit=async(fps=30,start=0)=>{
 const cfg={codec:'avc1.640028',width:W,height:H,bitrate:18_000_000,framerate:fps,latencyMode:'quality'};if(!(await VideoEncoder.isConfigSupported(cfg)).supported)throw Error('1080p H264 unavailable');const target=new Mp4Muxer.ArrayBufferTarget(),muxer=new Mp4Muxer.Muxer({target,video:{codec:'avc',width:W,height:H,frameRate:fps},fastStart:'in-memory'});ENC={fps,start,target,muxer,error:null,frame:0};ENC.encoder=new VideoEncoder({output:(ch,meta)=>muxer.addVideoChunk(ch,meta),error:e=>ENC.error=String(e)});ENC.encoder.configure(cfg)
};
window.__encodeChunk=async(a,b)=>{for(let i=a;i<b;i++){frame(i/ENC.fps+ENC.start);const vf=new VideoFrame(canvas,{timestamp:Math.round(i*1e6/ENC.fps),duration:Math.round(1e6/ENC.fps)});ENC.encoder.encode(vf,{keyFrame:i%90===0});vf.close();while(ENC.encoder.encodeQueueSize>5)await new Promise(r=>setTimeout(r,1));ENC.frame=i+1}return {encoded:ENC.frame,error:ENC.error}};
window.__encodeFinish=async()=>{await ENC.encoder.flush();ENC.muxer.finalize();const data=new Uint8Array(ENC.target.buffer);window.__b64chunks=[];for(let i=0;i<data.length;i+=1<<20){let s='';for(let j=i;j<Math.min(i+(1<<20),data.length);j+=32768)s+=String.fromCharCode(...data.subarray(j,Math.min(j+32768,i+(1<<20),data.length)));window.__b64chunks.push(btoa(s))}return {bytes:data.length,chunks:window.__b64chunks.length,error:ENC.error}};
load().catch(e=>{window.__promoError=String(e);console.error(e)});
