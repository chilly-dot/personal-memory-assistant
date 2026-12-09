// Capture actual project UI with isolated synthetic accounts; no real data or model calls.
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),net=require('node:net');
const {spawn}=require('node:child_process');
const ROOT=path.resolve(__dirname,'../../..'),OUT=path.join(__dirname,'assets');
const pw=()=>{try{return require('playwright-core')}catch{return require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core'))}};
const delay=ms=>new Promise(r=>setTimeout(r,ms));
const edge='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const memories=[
 {category:'project',title:'个人知识工作台',text:'本人独立搭建FastAPI与Vue应用，完成三层记忆检索、账号隔离、结构化简历及学术PPT工作流，支持PDF、Word和PPTX导出。',tags:['AI应用','FastAPI','Vue'],event_time:'2026.01–2026.09'},
 {category:'project',title:'文档检索与问答',text:'本人实现文档解析、向量检索与关键词降级；通过原文引用支持回答核对。',tags:['RAG','Python'],event_time:'2026.03–2026.06'},
 {category:'skill',title:'AI应用开发',text:'Python、FastAPI、Vue3、TypeScript、NumPy、RAG、SSE。',tags:['工程开发']},
 {category:'honor',title:'项目展示记录',text:'完成软件工程课程项目展示与技术文档交接。',tags:['课程项目']},
 {category:'work',title:'研究资料整理',text:'本人整理研究笔记，完成方法流程图与组会汇报，保留原文依据。',tags:['学术汇报']},
 {category:'info',title:'求职方向',text:'姓名：林小橙；目标岗位：AI应用开发工程师；邮箱：demo@example.com。',tags:['演示资料']},
];
const block=(key,label,text)=>({key,label,text,visible:true,locked:false});
const resume={career:{direction:'ai-app',jd:'AI应用开发：Python、FastAPI、RAG与前端工程。',pageMode:'single',singleProjectCount:2},personalInfo:{name:'林小橙',applicationPosition:'AI应用开发工程师',phone:'13800000000',email:'demo@example.com',university:'示例大学',major:'软件工程',gender:'',politicalStatus:'',website:'',avatar:'',age:''},education:[{id:1,school:'示例大学',degree:'本科',major:'软件工程',startDate:'2022-09-01',endDate:'2026-06-30'}],projects:[{id:1,projectName:'个人知识工作台',role:'独立开发',startDate:'2026-01-01',endDate:'2026-09-30',briefIntroduction:'把分散的个人经历与研究资料转化为可检索、可编辑的成果。',description:'',included:true,blocks:[block('intro','项目简介','面向个人经历与研究资料的AI工作台，整合记忆检索、简历与学术汇报。'),block('work','主要工作','本人搭建FastAPI后端与Vue简历界面，完成三层记忆与账号隔离。\n本人实现文件导入、SSE进度、结构化简历编辑及PPT导出。'),block('challenge','技术难点','本人使用账号作用域隔离并发任务，通过可核对的来源组织文档生成流程。'),block('results','成果亮点','交付3层记忆、2种简历导出格式与可编辑PPTX；配置和资料按账号保存在本机。'),block('stack','技术栈','Python · FastAPI · Vue 3 · TypeScript · NumPy · RAG · SSE')]},{id:2,projectName:'文档检索与问答',role:'独立开发',startDate:'2026-03-01',endDate:'2026-06-01',included:true,briefIntroduction:'将项目资料组织为可搜索的知识库。',description:'',blocks:[block('intro','项目简介','面向项目笔记的文档导入与检索工具。'),block('work','主要工作','本人实现文档解析、向量检索与关键词降级，提供原文引用。'),block('challenge','技术难点','本人为模型服务不可用时保留关键词检索路径。'),block('results','成果亮点','实现2条检索路径，并支持来源核对。'),block('stack','技术栈','Python · NumPy · 文档解析 · RAG')]}],skills:[{id:1,skillName:'AI应用：RAG、提示词设计、OpenAI兼容接口、来源核对'},{id:2,skillName:'后端工程：Python、FastAPI、异步任务、SSE、账号作用域'},{id:3,skillName:'前端与交付：Vue 3、TypeScript、PDF/Word/PPTX、Windows打包'}],workExperience:[],honors:[],summary:'',sectionOrder:['personalInfo','education','projects','skills','workExperience','honors','summary'],resumeSetting:{singleAccent:'#1F4E79',singleShowAvatar:false,themeColor1:'#1F4E79',themeColor2:'#EAF0F7',fontSize:13,sectionSpacing:1,paragraphSpacing:0,currentTemplate:'pro-standard',padding_top_bottom:4,padding_left_right:15}};

async function main(){
 fs.mkdirSync(OUT,{recursive:true});
 const data=fs.mkdtempSync(path.join(os.tmpdir(),'pm-promo-demo-'));
 const port=await new Promise(resolve=>{const s=net.createServer();s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p))})});
 const child=spawn(path.join(ROOT,'backend/.venv/Scripts/python.exe'),['-m','uvicorn','backend.main:app','--host','127.0.0.1','--port',String(port)],{cwd:ROOT,env:{...process.env,PM_DATA_DIR:data},windowsHide:true,stdio:['ignore','pipe','pipe']});
 let logs='';child.stdout.on('data',d=>logs+=d);child.stderr.on('data',d=>logs+=d);
 const url=`http://127.0.0.1:${port}`;
 let browser;
 try{
  for(let i=0;i<100;i++){try{if((await fetch(url+'/health')).ok)break}catch{}await delay(200);if(i===99)throw Error('isolated backend unavailable: '+logs.slice(-1000))}
  browser=await pw().chromium.launch({headless:true,executablePath:edge,args:['--disable-gpu-sandbox']});
  const context=await browser.newContext({viewport:{width:1600,height:900},deviceScaleFactor:1});
  const api=context.request;
  let r=await api.post(url+'/api/auth/register',{data:{username:'演示用户',password:'synthetic-demo-2026'}});if(!r.ok())throw Error(await r.text());
  for(const m of memories){r=await api.post(url+'/api/memory/entry',{data:m});if(!r.ok())throw Error(await r.text())}
  for(const title of ['整理项目成果，更新AI应用开发简历','核对论文图表，准备下一次组会汇报','完成技术文档与本地数据备份'])await api.post(url+'/api/todos',{data:{title,priority:title.includes('简历')?'high':'normal'}});
  resume.projects[0].blocks.find(b=>b.key==='results').text='交付3个记忆层级、2种简历导出格式与可编辑PPTX；配置和资料按账号保存在本机。';
  r=await api.put(url+'/api/resume/data',{data:{name:'AI应用开发 · 演示简历',data:resume}});if(!r.ok())throw Error(await r.text());
  const page=await context.newPage(); const errors=[];page.on('pageerror',e=>errors.push(String(e)));
  await page.route('https://**/*',route=>route.abort());
  let chatAnswered=false;
  await page.route('**/api/chat/history',route=>route.fulfill({json:chatAnswered?[{text:'记住：本人独立完成了个人知识工作台，负责记忆检索、账号隔离和简历导出。',metadata:{role:'user'},created_at:1791597600000},{text:'已记下你的项目职责与成果。\n\n**个人知识工作台**\n- 本人负责：记忆检索、账号隔离、简历导出。\n- 技术栈：Python、FastAPI、Vue。\n\n你可以在记忆库核对并继续补充。',metadata:{role:'assistant'},created_at:1791597602000}]:[]}));
  const rects={};
  async function snap(name){
   if(name.startsWith('ppt-'))await delay(5500);
   await page.addStyleTag({content:'*{animation:none!important;transition:none!important}#threeui-bg{display:none!important}.status-bar{visibility:hidden!important}'});
   await page.evaluate(()=>{const c=document.querySelector('#clock-time');if(c)c.textContent='09:41:00';const d=document.querySelector('#clock-date');if(d)d.textContent='2026年10月10日 · 演示'});
   await page.screenshot({path:path.join(OUT,name+'.png')});
   console.log('captured',name);
  }
  await page.goto(url,{waitUntil:'domcontentloaded'});await page.waitForFunction(()=>window.pmAccount);await delay(1000);
  await page.locator('#chat-input').fill('记住：本人独立完成个人知识工作台，负责记忆检索、账号隔离和简历导出。');
  rects.chatSend=await page.locator('#chat-send').boundingBox();
  await snap('chat-before');chatAnswered=true;await page.reload({waitUntil:'domcontentloaded'});await delay(750);await snap('chat-after');
  await page.locator('button[data-view="library"]').click();await delay(600);await snap('memory');
  await page.locator('button[data-view="resume"]').click();await page.frameLocator('#resume-frame').locator('.resume-preview-workbench').waitFor({timeout:30000});await delay(900);
  const frame=page.frames().find(f=>f.url().includes('/resume/'));
  rects.resumeTab=await page.locator('button[data-view="resume"]').boundingBox();
  await snap('resume');
  const preview=frame.locator('.resume-preview-workbench');await preview.screenshot({path:path.join(OUT,'resume-panel.png')});
  const candidates=await frame.locator('[class*="professional"],[class*="resume-page"],[class*="a4"],#resume').evaluateAll(nodes=>nodes.map(n=>({cls:n.className,id:n.id,width:n.getBoundingClientRect().width,height:n.getBoundingClientRect().height})));console.log('preview selectors',JSON.stringify(candidates).slice(0,1800));
  const toggle=frame.locator('.project-section-toggle');if(await toggle.getAttribute('aria-expanded')==='false')await toggle.click();await snap('resume-editor');
  const work=frame.locator('.project-card').first().locator('.block-editor').nth(1);await work.scrollIntoViewIfNeeded();await delay(200);await work.locator('textarea').click();rects.work=await work.locator('textarea').boundingBox();await snap('resume-work');
  await page.setViewportSize({width:2000,height:1500});
  await frame.addStyleTag({content:'.professional-canvas{overflow:visible!important}.paper-stage{height:1200px!important;min-width:830px!important}.paper-stage>.resume-content{transform:translateX(-50%) scale(1)!important}'});await delay(300);
  await frame.locator('.paper-stage>.resume-content').screenshot({path:path.join(OUT,'resume-paper.png')});
  await page.setViewportSize({width:1600,height:900});
  await page.locator('button[data-view="ppt"]').click();await delay(600);await page.locator('#ppt-title').fill('检索增强生成：从资料到可靠回答');
  await snap('ppt');rects.pptTab=await page.locator('button[data-view="ppt"]').boundingBox();
  if(fs.existsSync(path.join(ROOT,'build/promo-demo-paper.pdf'))){
   await page.locator('#ppt-file').setInputFiles(path.join(ROOT,'build/promo-demo-paper.pdf'));
   await page.locator('#ppt-upload-btn').click();await page.waitForFunction(()=>document.querySelector('#ppt-files-list')?.textContent.includes('promo-demo-paper'));await page.waitForFunction(()=>document.querySelector('#ppt-upload-btn')?.disabled===false,{},{timeout:30000});await delay(400);
   await page.locator('#ppt-image-files').setInputFiles(path.join(OUT,'figure.png'));await page.locator('#ppt-image-import').scrollIntoViewIfNeeded();rects.importImage=await page.locator('#ppt-image-import').boundingBox();await snap('ppt-materials');
   await page.locator('#ppt-image-import').click();await page.locator('#ppt-img-list [data-meta="caption"]').first().waitFor();await page.waitForFunction(()=>document.querySelector('#ppt-image-import')?.disabled===false);
   await page.locator('#ppt-img-list [data-meta="caption"]').first().fill('检索增强生成方法流程：资料导入、检索、组织上下文与回答核对。');
   await page.locator('#ppt-img-list [data-meta="source_document"]').first().selectOption({index:1});await page.locator('#ppt-img-list [data-meta="page"]').first().fill('1');await page.locator('#ppt-img-list [data-save]').first().click();await delay(350);
   await page.locator('#ppt-img-list').scrollIntoViewIfNeeded();await delay(200);await snap('ppt-figures');
   await page.route('**/api/ppt/outline',async route=>{
    const request=route.request().postDataJSON();const assets=await api.get(url+'/api/ppt/upload_assets/'+request.upload_id);const materials=await assets.json();
    const deck=JSON.parse(fs.readFileSync(path.join(__dirname,'demo-deck.json'),'utf8'));
    const selected=materials.extracted_images||[];const slides=deck.slides.slice(1,-1).map(s=>({...s,figure:s.figure?selected[0]?.file:undefined,core:s.emphasis||s.bullets?.join('\n')||s.cards?.map(c=>c.head+'：'+c.body).join('\n')||s.conclusions?.join('\n')}));
    await route.fulfill({json:{outline_id:'synthetic-outline',outline:{...deck,slides,scenario:'literature',page_target:'short',illustration_mode:'off',illustration_limit:0,sections:['方法设计','原图与资料','工作流','总结']},selected_images:selected,available_images:selected}});
   });
   await page.locator('#ppt-illustrations').selectOption('0');await page.locator('#ppt-outline-btn').scrollIntoViewIfNeeded();rects.outline=await page.locator('#ppt-outline-btn').boundingBox();await snap('ppt-ready');await page.locator('#ppt-outline-btn').click();await page.locator('#ppt-outline-list .ppt-outline-row').first().waitFor();await delay(350);await page.locator('#ppt-outline-list').scrollIntoViewIfNeeded();await snap('ppt-outline');
  }
  await page.locator('button[data-view="todos"]').click();await delay(400);await snap('todos');const complete=page.locator('[data-action="complete"]').first();rects.todo=await complete.boundingBox();await complete.click();await delay(350);await snap('todos-complete');
  await page.locator('button[data-view="settings"]').click();await delay(500);await snap('settings');
  await api.post(url+'/api/auth/logout');await page.reload({waitUntil:'domcontentloaded'});await delay(500);await snap('accounts');
  fs.writeFileSync(path.join(OUT,'capture-manifest.json'),JSON.stringify({version:'1.0.13',viewport:{width:1600,height:900},synthetic:true,modelCalls:0,rects,errors},null,2));
  fs.writeFileSync(path.join(ROOT,'build/promo-capture-log.txt'),logs);
 }finally{if(browser)await browser.close();child.kill()}
}
main().catch(e=>{console.error(e);process.exitCode=1});
