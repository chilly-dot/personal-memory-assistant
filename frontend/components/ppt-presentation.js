// Presentation layer for the academic wizard. Existing API/state guards remain in ppt.js.
const $ = id => document.getElementById(id);
const icon = name => '<svg class="ppt-icon" aria-hidden="true"><use href="/static/assets/ppt-icons.svg#' + name + '"></use></svg>';
const openedSlides = new Set();

export function initPptPresentation(state, actions) {
  for (const [id, limit] of [['ppt-title',100], ['ppt-note',500]]) {
    const update = () => $(id + '-counter').textContent = $(id).value.length + '/' + limit;
    $(id).addEventListener('input', update); update();
  }
  for (const [dropId, inputId, imageOnly] of [['ppt-paper-drop','ppt-file',false],['ppt-image-drop','ppt-image-files',true]]) {
    const drop = $(dropId), input = $(inputId);
    const upload = files => {
      const list = Array.from(files).filter(f => !imageOnly || /\.(png|jpe?g|webp|gif|bmp)$/i.test(f.name));
      if (list.length) actions.uploadBatch(list,input);
    };
    input.addEventListener('change', () => upload(input.files));
    ['dragenter','dragover'].forEach(type => drop.addEventListener(type, e => {e.preventDefault(); drop.classList.add('drag-over');}));
    ['dragleave','drop'].forEach(type => drop.addEventListener(type, e => {e.preventDefault(); drop.classList.remove('drag-over');}));
    drop.addEventListener('drop', e => upload(e.dataTransfer.files));
  }
  $('ppt-memory-open').addEventListener('click', () => {
    $('ppt-memory-picker').open = true;
    $('ppt-memory-picker').scrollIntoView({block:'nearest',behavior:'smooth'});
    $('ppt-mem-search').focus({preventScroll:true});
    if (!$('ppt-mem-results').children.length) actions.searchMemories();
  });
  $('ppt-section-add').addEventListener('click', () => {
    if (!state.outline || state.generating || state.planning) return;
    let name = '新章节', n = 1;
    while (state.outline.sections.includes(name)) name = '新章节 ' + (++n);
    state.outline.sections.push(name);
    state.outline.slides.push({title:'新页面',core:'',layout:'bullets',section:name});
    actions.outlineEdited(); actions.renderOutline();
  });
  $('ppt-history-all').addEventListener('click', () => {
    const history = $('ppt-history');
    const expanded = history.dataset.expanded !== 'true';
    history.dataset.expanded = String(expanded);
    history.querySelectorAll('.ppt-hist-item').forEach((item,i) => item.hidden = !expanded && i >= 3);
    $('ppt-history-all').textContent = expanded ? '收起作品 ‹' : '查看全部 ›';
    $('ppt-history-all').setAttribute('aria-expanded',String(expanded));
  });
}

export function syncPptPresentation(state) {
  document.body.dataset.pptStep = String(state.step);
  $('ppt-basic-tips').hidden = state.step !== 1;
  $('ppt-outline-tools').hidden = state.step !== 3 || !state.outline;
  $('ppt-title-counter').textContent = $('ppt-title').value.length + '/100';
  $('ppt-note-counter').textContent = $('ppt-note').value.length + '/500';
  $('ppt-section-add').disabled = state.generating || state.planning;
}

export function presentFiles(files) {
  $('ppt-files-list').querySelectorAll('.ppt-file-item').forEach((item,i) => {
    const f=files[i];
    const type=f.kind==='image' ? 'image' : /\.docx$/i.test(f.name) ? 'docx' : 'document';
    item.dataset.kind=type;
    item.querySelector('.ppt-file-kind').textContent=type==='image' ? 'IMG' : type==='docx' ? 'W' : /\.pdf$/i.test(f.name) ? 'PDF' : 'TXT';
    const remove=item.querySelector('button');
    if(remove) {remove.title='删除论文 '+f.name; remove.setAttribute('aria-label',remove.title);}
  });
}

export function presentImages() {
  $('ppt-img-list').querySelectorAll('.ppt-img-thumb').forEach(card => {
    const image=card.querySelector('img');
    const preview=document.createElement('div'); preview.className='ppt-image-preview';
    image.before(preview); preview.append(image);
    const pick=card.querySelector('.ppt-image-pick'); if(pick) preview.append(pick);
    const metadata=card.querySelector('.ppt-image-metadata');
    if(metadata) {
      const details=document.createElement('details'); details.className='ppt-image-metadata';
      const summary=document.createElement('summary'); summary.textContent='标注 / 删除'; details.append(summary);
      details.append(...metadata.childNodes); metadata.replaceWith(details);
    }
  });
}

export function presentOutline(state, actions) {
  const box=$('ppt-outline-list'), outline=state.outline;
  if(!outline) return;
  const rows=Array.from(box.querySelectorAll('.ppt-outline-row'));
  const chapters=Array.from(new Set([...(outline.sections || []), ...outline.slides.map(s => s.section || '未分组')]));
  $('ppt-outline-stats').replaceChildren();
  [outline.slides.length+' 页', chapters.length+' 个章节','预计汇报 '+Math.max(5,Math.round(outline.slides.length*.8))+'–'+Math.max(8,outline.slides.length)+' 分钟'].forEach(value => {
    const badge=document.createElement('span'); badge.innerHTML=icon('document'); badge.append(document.createTextNode(value)); $('ppt-outline-stats').append(badge);
  });
  const extras=document.createElement('details'); extras.className='ppt-outline-extra';
  const summary=document.createElement('summary'); summary.textContent='配图安排与大纲详情'; extras.append(summary);
  Array.from(box.children).filter(el => !el.matches('.ppt-outline-row')).forEach(el => {
    if(el.matches('.ppt-err')) return;
    extras.append(el);
  });
  const error=box.querySelector('.ppt-err'); box.replaceChildren();
  chapters.forEach((name,chapterIndex) => {
    const pages=outline.slides.map((s,i) => ({s,i})).filter(({s}) => (s.section || '未分组')===name);
    const chapter=document.createElement('section'); chapter.className='ppt-chapter';
    const head=document.createElement('div'); head.className='ppt-chapter-head';
    const number=document.createElement('span'); number.className='ppt-chapter-no'; number.textContent=String(chapterIndex+1);
    const copy=document.createElement('div'); copy.className='ppt-chapter-copy';
    const title=document.createElement('h4'); title.append(document.createTextNode(name));
    const count=document.createElement('small'); count.textContent=pages.length+' 页'; title.append(count);
    const description=document.createElement('p'); description.textContent=pages[0]?.s.core || '点击页面填写本章的核心内容。';
    copy.append(title,description);
    const tools=document.createElement('div'); tools.className='ppt-chapter-actions';
    const edit=document.createElement('button'); edit.type='button'; edit.title='编辑章节名称'; edit.setAttribute('aria-label',edit.title); edit.innerHTML=icon('pencil');
    edit.disabled=state.generating;
    edit.addEventListener('click', () => {
      const value=prompt('章节名称',name)?.trim();
      if(!value || value===name) return;
      if(chapters.includes(value)) {alert('已有同名章节，请使用不同的名称。');return;}
      outline.sections=(outline.sections || []).map(v => v===name ? value : v);
      if(!outline.sections.includes(value)) outline.sections.push(value);
      pages.forEach(({s}) => s.section=value);
      actions.outlineEdited(); actions.renderOutline();
    });
    const collapse=document.createElement('button'); collapse.type='button'; collapse.title='收起 / 展开章节'; collapse.setAttribute('aria-label',collapse.title); collapse.setAttribute('aria-expanded','true'); collapse.innerHTML=icon('chevron'); collapse.style.transform='rotate(180deg)';
    const remove=document.createElement('button'); remove.type='button'; remove.title='删除章节'; remove.setAttribute('aria-label',remove.title); remove.innerHTML=icon('trash'); remove.disabled=state.generating;
    remove.addEventListener('click', () => {
      if(!confirm('删除章节“'+name+'”及其 '+pages.length+' 个页面？')) return;
      outline.sections=(outline.sections || []).filter(v => v!==name);
      outline.slides=outline.slides.filter(s => (s.section || '未分组')!==name);
      actions.outlineEdited(); actions.renderOutline();
    });
    tools.append(edit,collapse,remove); head.append(number,copy,tools);
    const pageList=document.createElement('div'); pageList.className='ppt-chapter-pages';
    pageList.style.setProperty('--page-columns',Math.min(4,Math.max(1,pages.length)));
    pages.forEach(({s,i},pageIndex) => {
      const details=document.createElement('details'); details.className='ppt-slide-chip'; details.open=openedSlides.has(i);
      const label=document.createElement('summary'); label.innerHTML=icon('document');
      const text=document.createElement('span'); text.textContent=(chapterIndex+1)+'.'+(pageIndex+1)+' '+s.title; text.title=text.textContent; label.append(text); label.insertAdjacentHTML('beforeend',icon('pencil'));
      details.append(label,rows[i]);
      details.addEventListener('toggle', () => details.open ? openedSlides.add(i) : openedSlides.delete(i));
      pageList.append(details);
    });
    collapse.addEventListener('click', () => {pageList.hidden=!pageList.hidden; collapse.setAttribute('aria-expanded',String(!pageList.hidden)); collapse.style.transform=pageList.hidden ? '' : 'rotate(180deg)';});
    chapter.append(head,pageList); box.append(chapter);
  });
  if(error) box.append(error);
  box.append(extras);
}
