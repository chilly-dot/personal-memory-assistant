import {esc,toast} from './ui.js';
export const examples=[
 {title:'从通知创建待办',text:'请读取我附上的通知，分别创建报名和参加活动两项待办，保留各自的截止及开始时间；缺少信息请询问。',tip:'先在对话中附上通知；完成后核对两项待办的时间。'},
 {title:'找到依据，再回答',text:'请读取我附上的文件，回答其中的关键安排，并给出文件名、原文位置和逐字依据；资料没有说明就明确告知。',tip:'点击回答依据查看原文；扫描件需要先提供可识别文字。'},
 {title:'交付一份Word',text:'请生成标题为“工作核对清单”的Word文档，正文包含检查数据、复核图表、核对引用三项，并提供下载。',tip:'点击实际文件下载入口，不依赖回复中的路径。'}
];
export function configSummary(settings){const c=settings.llm||{};return c.base_url&&c.model&&c.api_key?'文字模型已填写配置；这不代表接口已连通。':'文字模型尚未配齐；可先使用手动记忆、待办和文件管理。';}
export function fillExample(input,text){if(input.disabled||input.value.trim())return false;input.value=text;input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();return true;}
export function initHelpCenter(){
 const box=document.getElementById('help-content');if(!box)return;
 box.innerHTML=`<section class="help-start"><h3>从一份通知，到可核对的结果</h3><p>先完成配置，再交给助手一件具体的事；清单、原文和下载入口帮你检查结果。</p><p id="help-config-state" role="status">点击检查可查看当前账号的配置状态，不会调用模型。</p><div class="agent-actions"><button type="button" class="sb-btn primary" data-help-config>检查配置</button><button type="button" class="sb-btn" data-help-view="settings">配置模型</button></div></section>
 <div class="help-steps"><article class="help-step"><b>1</b><div><strong>提供目标和资料</strong><span>上传文件，说明要查什么、创建几项、交付什么格式。</span></div></article><article class="help-step"><b>2</b><div><strong>核对执行结果</strong><span>查看任务清单、待办时间、文件版本和逐字依据；过程默认折叠。</span></div></article><article class="help-step"><b>3</b><div><strong>保存与反馈</strong><span>下载原件或成果；发现错误点“反馈问题”，可手动确认后导出测试样例。</span></div></article></div>
 <h3 class="help-h3">选一个任务开始</h3><p>以下按钮只填写草稿，不会自动发送或产生模型费用；已有草稿会保留。</p><div class="help-grid">${examples.map((item,i)=>`<article class="help-card"><strong>${esc(item.title)}</strong><p>${esc(item.tip)}</p><button type="button" class="sb-btn" data-help-example="${i}">带到对话中</button></article>`).join('')}</div>
 <h3 class="help-h3">遇到问题，下一步怎么做</h3><div class="help-faq">${[
 ['模型没配置，可以先用吗？','可以手动录入记忆、管理待办和已有文件；AI对话与生成需要你配置可用模型。检查配置只检查是否填写；连通性测试可能调用接口。'],
 ['任务暂停了，结果会丢吗？','先核对已保存的待办和文件，再在任务下方补充要求并继续。相同错误重复出现会暂停；结果不明的写入需先检查。不要直接反复创建。'],
 ['有引文，就一定回答正确吗？','引文会核对来源、位置及部分直接事实；复杂语义和适用条件仍需审阅。不同版本资料会提示冲突。'],
 ['资料和密钥存在哪里？','个人资料按账号保存于运行应用的电脑；局域网版保存在服务电脑。调用模型时会发送相关文字，联网搜索会发送查询；不会因打开帮助页自动调用模型。'],
 ['如何备份和排查？','设置中有备份恢复与运行诊断。团队备份由管理员手动执行，恢复为新团队，不自动恢复成员权限。导出诊断前仍应检查内容。'],
 ['扫描件或大文件怎么处理？','原件保存、下载和正文解析是不同能力。通用解析上限20 MiB；没有可提取文字的扫描件需要补充文字，本功能不自动进行OCR。'],
 ['如何管理团队登录？','局域网版右上角“登录会话”可撤销当前账号的浏览器会话；撤销不保证取消此前已批准的后台任务。个人资料不会自动共享到团队。']
 ].map(([q,a])=>`<details class="help-qa"><summary>${esc(q)}</summary><p>${esc(a)}</p></details>`).join('')}</div><div class="agent-actions"><button class="sb-btn" type="button" data-help-view="library">手动管理记忆</button><button class="sb-btn" type="button" data-help-view="todos">查看待办</button><button class="sb-btn" type="button" data-help-diagnostics>打开运行诊断</button></div><p class="help-foot">本页对应持续改进中的源码。已有1.0.26安装包不自动包含后续修改；部署与测试证据以项目文档记录为准。</p>`;
 box.addEventListener('click',async event=>{
  const b=event.target.closest('button');if(!b)return;
  if(b.hasAttribute('data-help-config')){b.disabled=true;try{const r=await fetch('/api/settings');if(!r.ok)throw new Error('读取配置失败，请重新登录或检查后台');document.getElementById('help-config-state').textContent=configSummary(await r.json());}catch(e){document.getElementById('help-config-state').textContent=e.message;}finally{b.disabled=false;}}
  if(b.dataset.helpView){window.switchView?.(b.dataset.helpView);if(b.dataset.helpView==='settings')document.querySelector('[data-sblock="api"]')?.click();}
  if(b.hasAttribute('data-help-diagnostics')){window.switchView?.('settings');document.querySelector('[data-sblock="diagnostics"]')?.click();}
  if(b.hasAttribute('data-help-example')){const input=document.getElementById('chat-input');const sample=examples[Number(b.dataset.helpExample)];if(!input||!sample)return;if(input.disabled){toast('当前正在执行，请稍后再选择示例','warn');return;}if(input.value.trim()){toast('已保留当前草稿，请先发送或清空后再选择示例','warn');return;}window.switchView?.('chat');fillExample(input,sample.text);}
 });
}
