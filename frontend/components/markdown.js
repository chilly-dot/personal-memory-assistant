// markdown.js · 零依赖轻量 Markdown 渲染器（UI v5 · Phase 10）
//
// 为什么不引 marked.js：AGENTS.md 规定前端不得引入运行时依赖。
// 安全策略：先整体 HTML 转义，再匹配语法（匹配到的内容都已是转义实体），
//          链接只放行 http(s) 白名单，从根上杜绝 XSS / 属性注入。
//
// 支持范围（覆盖 LLM 回复的常见输出）：
//   块级：标题（# ~ ####）/ 无序列表（- * •）/ 有序列表（1. 或 1)）/
//        引用（>）/ 分隔线（---）/ 围栏代码块（```）/ 段落（单换行 = <br>）
//   行内：粗体 **x** / 斜体 *x* / 删除线 ~~x~~ / 行内代码 `x` / 链接 [t](http…)

import { esc } from './ui.js';

/** Markdown → HTML（输入可为任意不可信文本，输出可安全用于 innerHTML） */
export function mdToHtml(src) {
  const codeBlocks = [];
  const inlineCodes = [];
  let s = esc(String(src ?? '').replace(/\u0000/g, ''));

  // 1) 围栏代码块 → 占位符（内容不再参与后续任何匹配）
  s = s.replace(/```[\w-]*\n?([\s\S]*?)```/g, (_, code) => {
    codeBlocks.push(`<pre class="md-pre"><code>${code.replace(/\n$/, '')}</code></pre>`);
    return `\u0000B${codeBlocks.length - 1}\u0000`;
  });

  // 2) 行内代码 → 占位符
  s = s.replace(/`([^`\n]+?)`/g, (_, code) => {
    inlineCodes.push(`<code class="md-code">${code}</code>`);
    return `\u0000I${inlineCodes.length - 1}\u0000`;
  });

  // 3) 块级解析（逐行状态机）
  const out = [];
  let listType = null; // 'ul' | 'ol'
  let quoteBuf = [];
  let paraBuf = [];

  const flushPara = () => {
    if (paraBuf.length) { out.push(`<p>${paraBuf.map(inline).join('<br>')}</p>`); paraBuf = []; }
  };
  const flushList = () => { if (listType) { out.push(`</${listType}>`); listType = null; } };
  const flushQuote = () => {
    if (quoteBuf.length) {
      out.push(`<blockquote class="md-quote">${quoteBuf.map(inline).join('<br>')}</blockquote>`);
      quoteBuf = [];
    }
  };
  const flushAll = () => { flushPara(); flushList(); flushQuote(); };

  const lines = s.split(/\r?\n/);
  for (let lineIndex=0; lineIndex<lines.length; lineIndex++) {
    const raw=lines[lineIndex];
    const header=tableCells(raw), separator=tableCells(lines[lineIndex+1] || '');
    if(header.length>1 && separator.length===header.length && separator.every(c=>/^:?-{3,}:?$/.test(c.trim()))) {
      flushAll(); lineIndex+=1;
      const align=separator.map(c=>c.startsWith(':')&&c.endsWith(':')?'center':c.endsWith(':')?'right':'left');
      let html='<div class="md-table-scroll" tabindex="0" role="region" aria-label="回复表格，可横向滚动"><table class="md-table"><thead><tr>'+header.map((c,i)=>`<th scope="col" style="text-align:${align[i]}">${inline(c)}</th>`).join('')+'</tr></thead><tbody>';
      while(lineIndex+1<lines.length && lines[lineIndex+1].includes('|') && lines[lineIndex+1].trim()) {
        const cells=tableCells(lines[++lineIndex]);
        html+='<tr>'+header.map((_,i)=>`<td style="text-align:${align[i]}">${inline(cells[i]||'')}</td>`).join('')+'</tr>';
      }
      out.push(html+'</tbody></table></div>');continue;
    }
    const t = raw.trimEnd().trim();

    if (/^\u0000B\d+\u0000$/.test(t)) { flushAll(); out.push(t); continue; } // 代码块占位独占一行
    if (!t) { flushAll(); continue; }                                        // 空行 = 块分隔

    const h = t.match(/^(#{1,4})\s+(.+)$/);
    if (h) {
      flushAll();
      const lvl = h[1].length + 2; // # → h3，气泡内不抢层级
      out.push(`<h${lvl} class="md-h">${inline(h[2])}</h${lvl}>`);
      continue;
    }

    if (/^(-{3,}|\*{3,})$/.test(t)) { flushAll(); out.push('<hr class="md-hr">'); continue; }

    const ul = t.match(/^[-*•]\s+(.+)$/);
    if (ul) {
      flushPara(); flushQuote();
      if (listType !== 'ul') { flushList(); out.push('<ul class="md-ul">'); listType = 'ul'; }
      out.push(`<li>${inline(ul[1])}</li>`);
      continue;
    }

    const ol = t.match(/^\d+[.)]\s+(.+)$/);
    if (ol) {
      flushPara(); flushQuote();
      if (listType !== 'ol') { flushList(); out.push('<ol class="md-ol">'); listType = 'ol'; }
      out.push(`<li>${inline(ol[1])}</li>`);
      continue;
    }

    const q = t.match(/^&gt;\s?(.*)$/); // '>' 已被转义为 &gt;
    if (q) { flushPara(); flushList(); quoteBuf.push(q[1]); continue; }

    flushList(); flushQuote();
    paraBuf.push(t);
  }
  flushAll();

  s = out.join('\n');

  // 4) 还原占位符
  s = s.replace(/\u0000B(\d+)\u0000/g, (_, i) => codeBlocks[+i]);
  s = s.replace(/\u0000I(\d+)\u0000/g, (_, i) => inlineCodes[+i]);
  return s;
}

/** 行内语法：粗体 / 斜体 / 删除线 / 链接（仅 http(s) 白名单） */
function inline(t) {
  return t
    // Only account-authorized thumbnail endpoints may render inline images.
    .replace(/!\[([^\]\n]*)\]\((\/api\/file-resources\/[a-f0-9]{32}\/thumbnail\?version=\d+)\)/g,
      '<img class="file-reply-thumbnail" src="$2" alt="$1" loading="lazy" decoding="async">')
    .replace(/\[([^\]\n]+)\]\((\/api\/(?:file-resources\/[a-f0-9]{32}\/download\?version=\d+|attachments\/[a-f0-9]{8,32}))\)/g,
      '<a class="md-a file-original-link" href="$2" download>$1</a>')
    .replace(/\*\*([^*]+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*\n]+?)\*/g, '<em>$1</em>')
    .replace(/~~([^~]+?)~~/g, '<del>$1</del>')
    .replace(/\[([^\]]+?)\]\((https?:\/\/[^)\s]+?)\)/g,
      '<a class="md-a" href="$2" target="_blank" rel="noopener">$1</a>');
}

function tableCells(line) {
  let value=line.trim();
  if(value.startsWith('|'))value=value.slice(1);
  if(value.endsWith('|')&&!value.endsWith('\\|'))value=value.slice(0,-1);
  const cells=[];let cell='';
  for(let i=0;i<value.length;i++) {
    if(value[i]==='\\'&&value[i+1]==='|'){cell+='|';i++;}
    else if(value[i]==='|'){cells.push(cell.trim());cell='';}
    else cell+=value[i];
  }
  cells.push(cell.trim());return cells;
}

/** Only verified, account-local IDs turn a material name into a download. */
export async function linkMaterialTables(root) {
  const requests=[];
  for(const table of root.querySelectorAll('.md-table')) {
    const headers=[...table.querySelectorAll('thead th')].map(n=>n.textContent.replace(/\s/g,'').toLowerCase());
    const idColumn=headers.findIndex(t=>/^(文件id|附件id|fileid|file_id)$/.test(t));
    const nameColumn=headers.findIndex(t=>/^(书名|名称|文件名|材料名称|材料|附件名称|文档名称)$/.test(t));
    if(idColumn<0||nameColumn<0)continue;
    for(const row of table.querySelectorAll('tbody tr')) {
      const id=row.cells[idColumn]?.textContent.trim(),cell=row.cells[nameColumn];
      if(!cell||cell.dataset.materialChecked)continue;
      cell.dataset.materialChecked='pending';
      // File ID remains plain text, even if the model supplied a link.
      row.cells[idColumn].textContent=id;
      cell.textContent=cell.textContent;
      if(!/^[a-f0-9]{8,32}$/.test(id||'')) {cell.dataset.materialChecked='true';cell.append(document.createTextNode('（文件不可下载）'));continue;}
      requests.push({id,cell});
    }
  }
  for(let start=0;start<requests.length;start+=100) {
    const batch=requests.slice(start,start+100);
    let files={};
    try {
      const response=await fetch('/api/attachments/resolve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({file_ids:[...new Set(batch.map(r=>r.id))]})});
      if(response.ok)files=(await response.json()).files||{};
    }catch {/* Plain text remains usable if verification is unavailable. */}
    for(const {id,cell} of batch) {
      if(!root.contains(cell))continue;
      cell.dataset.materialChecked='true';
      if(files[id]) {
        const link=document.createElement('a');link.className='md-a md-material-download';
        link.textContent=cell.textContent;link.href='/api/attachments/'+encodeURIComponent(id);
        link.download=files[id].filename;link.title='下载 '+files[id].filename;
        cell.replaceChildren(link);
      } else {
        const note=document.createElement('span');note.className='md-file-unavailable';note.textContent='（文件不存在或无权访问）';cell.append(note);
      }
    }
  }
}
