import {cards, button, textField} from './plugin-cards.js';

export function mount(view){
  return cards(view,{
    id:'quicknotes',create:'写速记',empty:'把刚刚想到的事记下来',title:'标题（可选）',optional:true,requireText:true,
    labels:{active:'全部速记',pinned:'已置顶',normal:'未置顶',archived:'已归档'},stats:['active','pinned','archived'],
    tipTitle:'下次从标签找起',tip:'随手记一句话就能保存。用项目名或地点做标签，点击标签可快速搜索。置顶内容优先显示。',
    fields:r=>textField(r,'想法或片段',true),values:(v,r)=>({pinned:r.pinned||false}),
    detail:r=>r.pinned?'<b>已置顶</b>':'',
    actions:r=>button('pin',r,r.pinned?'取消置顶':'置顶'),
    toggle:(a,r)=>a==='pin'?{pinned:!r.pinned}:null,
    memory:r=>r.text
  });
}
