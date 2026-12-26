import {api, collection, dialog, esc, toast, totals} from './plugin-workspace.js';

export const heading = r => r.title || r.text.split('\n')[0].slice(0, 48);
export const tagList = s => [...new Set(s.split(/[,，\n]/).map(v=>v.trim()).filter(Boolean))];
export function button(action, row, label) {
  return `<button data-act="${action}" data-id="${row.id}">${label}</button>`;
}
export const textField = (row, label, required=false) =>
  `<label>${label}<textarea name="text" rows="5" maxlength="4000" ${required?'required':''}>${esc(row.text)}</textarea></label>`;

export function cards(view, config) {
  const {id, labels} = config;
  function render(root, data, query) {
    const {items, totals:counts, today} = data;
    root.querySelector('.pw-totals').innerHTML = totals(config.stats.map(key=>[labels[key],counts[key]]));
    root.querySelector('.pw-tools').innerHTML = `<nav aria-label="筛选记录">${Object.entries(labels).map(([key,label])=>
      `<button data-act="filter" data-id="${key}" aria-pressed="${query.bucket===key}">${label}</button>`).join('')}</nav>`;
    root.querySelector('.pw-list').innerHTML = items.map(row=>{
      const title=heading(row);
      return `<article class="pw-doc"><div>
        <small>${esc(row.updated.slice(0,16).replace('T',' '))} 更新</small>
        <h2>${esc(title)}</h2>
        ${config.detail(row,today)}
        ${row.text && row.text!==title?`<p class="r7-body">${esc(row.text)}</p>`:''}
        <div class="r7-tags">${row.tags.map(tag=>`<button data-act="tag" data-id="${esc(tag)}"># ${esc(tag)}</button>`).join('')}</div>
        <footer>${row.archived ? button('restore',row,'恢复')+button('delete',row,'永久删除') :
          config.actions(row)+button('edit',row,'编辑')+button('memory',row,'存入记忆库')+button('archive',row,'归档')}</footer>
      </div></article>`;
    }).join('') || `<div class="r7-empty"><h2>${query.q || query.bucket!=='active'?'没有匹配的记录':config.empty}</h2>
      ${query.q || query.bucket!=='active'?'<button data-act="reset">清除筛选</button>':`<button data-act="primary">${config.create}</button>`}</div>`;
    root.querySelector('.pw-side').innerHTML = `<section class="pw-panel"><h2>${config.tipTitle}</h2>
      <p>${config.tip}</p><div class="r7-info">存入记忆库前可修改内容和分类。保存后两份记录独立，归档或删除这里的记录不会移除记忆。</div></section>`;
  }
  return collection(view,id,{bucket:'active'},render,async(action,key,data,q,load)=>{
    if(action==='filter')return load({bucket:key,offset:0});
    if(action==='tag')return load({q:key,offset:0});
    const row=data.items.find(r=>r.id===key);
    if(action==='primary'||action==='edit'||action==='review'){
      const record=row||{};
      const identity=record.id||crypto.randomUUID().replaceAll('-','');
      const form=dialog(row?action==='review'?'记录复查结果':'编辑记录':config.create,
        `<label>${config.title}<input name="title" maxlength="120" ${config.optional?'':'required'} value="${esc(record.title)}"></label>
        ${config.fields(record)}
        <label>标签<input name="tags" maxlength="220" placeholder="用逗号分隔，最多 8 个" value="${esc(record.tags?.join(', '))}"></label>`,
        '保存',async values=>{
          const tags=tagList(values.tags);
          if(tags.length>8||tags.some(v=>v.length>24))throw Error('最多 8 个标签，每个不超过 24 字');
          if(!config.optional&&!values.title.trim() || config.requireText&&!values.text.trim())throw Error('请填写必填内容');
          await api(id,{...config.values(values,record),id:identity,revision:record.revision||0,
            tags,title:values.title.trim(),text:values.text.trim()});
          await load({bucket:'active',q:'',offset:0});
          toast('已保存');
        });
      form.elements[action==='review'?'outcome':config.optional?'text':'title'].focus();
      return;
    }
    if(!row)return;
    if(action==='memory')return window.openEntryForm(null,{title:heading(row),text:config.memory(row),tags:row.tags});
    const change=async()=>{
      await api(id+'/'+row.id+'/'+action,{revision:row.revision});
      await load();
    };
    if(action==='delete')return dialog('永久删除记录',`<p>确认删除「${esc(heading(row))}」？删除后无法撤销。</p>`,'确认删除',change);
    if(action==='archive'||action==='restore')return change();
    const {updated,archived,...fields}=row;
    const patch=config.toggle?.(action,row);
    if(patch){
      await api(id,{...fields,...patch});
      await load();
    }
  });
}
