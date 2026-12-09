<template>
  <details class="section-manager">
    <summary>板块与个人信息显示</summary>
    <p>专业版式支持改名、隐藏和排序；空白字段自动隐藏，隐藏内容仍保留。</p>
    <div v-for="(key,i) in store.sectionOrder" :key="key" class="section-row">
      <label><input type="checkbox" :checked="sectionVisible(store.$state,key)" :aria-label="`显示${sectionTitle(store.$state,key)}`" @change="setVisible(key,($event.target as HTMLInputElement).checked)" />显示</label>
      <a-input :value="sectionTitle(store.$state,key)" :aria-label="`${key}板块标题`" :maxlength="40" @update:value="(value:string) => setTitle(key,value)" />
      <button :disabled="i === 0 || key === 'personalInfo'" :aria-label="`上移${sectionTitle(store.$state,key)}`" @click="move(i,-1)">↑</button>
      <button :disabled="i === store.sectionOrder.length-1 || key === 'personalInfo'" :aria-label="`下移${sectionTitle(store.$state,key)}`" @click="move(i,1)">↓</button>
    </div>
    <p>个人信息字段</p>
    <div class="info-options"><label v-for="[key,label] in INFO_FIELDS" :key="key"><input type="checkbox" :checked="!store.resumeSetting.hiddenPersonalFields?.includes(key)" @change="setField(key,($event.target as HTMLInputElement).checked)" />{{ label }}</label></div>
    <hr />
    <p>补充板块可用于校园经历、开源贡献、科研成果、证书等；可同时添加多个板块。</p>
    <a-button block @click="addSection">添加自定义板块</a-button>
    <div v-for="s in store.customSections" :key="s.id" class="custom-section" :data-custom="s.id">
      <div class="custom-heading"><b>{{ sectionTitle(store.$state,`custom:${s.id}`) }}</b><a-button size="small" danger @click="removeSection(s.id)">删除板块</a-button></div>
      <div v-for="(item,i) in s.items" :key="i" class="custom-item">
        <a-input v-model:value="item.title" placeholder="经历、成果或证书名称（可选）" aria-label="补充条目名称" />
        <a-input v-model:value="item.date" placeholder="时间（可选），例如：2025.09" aria-label="补充条目时间" />
        <a-textarea v-model:value="item.description" :rows="3" placeholder="每行一个真实要点" aria-label="补充条目内容" />
        <a-button size="small" @click="s.items.splice(i,1)">删除条目</a-button>
      </div>
      <a-button size="small" @click="s.items.push({title:'',date:'',description:''})">添加条目</a-button>
    </div>
  </details>
</template>
<script setup lang="ts">
import { watch } from 'vue';
import { useResumeStore } from '../../../store';
import { INFO_FIELDS, sectionTitle, sectionVisible } from '../../../utils/referenceLayout';
const store = useResumeStore();
function setTitle(key:string,title:string) { store.sectionConfig[key] = { ...store.sectionConfig[key], title }; }
function setVisible(key:string,visible:boolean) { store.sectionConfig[key] = { ...store.sectionConfig[key], visible }; }
function setField(key:string,visible:boolean) { const hidden = new Set(store.resumeSetting.hiddenPersonalFields || []); visible ? hidden.delete(key) : hidden.add(key); store.resumeSetting.hiddenPersonalFields = [...hidden]; }
function move(index:number,delta:number) { const key = store.sectionOrder[index], other = store.sectionOrder[index+delta]; if (!other || other === 'personalInfo') return; store.moveSection(key,other,delta < 0 ? 'before':'after'); }
function addSection() { const id = crypto.randomUUID(); store.customSections.push({id,title:'补充经历',visible:true,items:[{title:'',date:'',description:''}]}); store.setSectionOrder([...store.sectionOrder,`custom:${id}`]); }
function removeSection(id:string) { store.customSections = store.customSections.filter(s => s.id !== id); delete store.sectionConfig[`custom:${id}`]; store.setSectionOrder(store.sectionOrder.filter(key => key !== `custom:${id}`)); }
watch(() => [store.sectionConfig,store.customSections,store.resumeSetting.hiddenPersonalFields], () => store.saveToLocalStorage(), {deep:true});
</script>
<style scoped>
.section-manager { border:1px solid #e6dfd4; border-radius:10px; padding:12px; margin:10px 0; background:#fffdfa; }
summary { cursor:pointer; font-weight:600; } p { font-size:12px; color:#786b5e; margin:10px 0; }
.section-row { display:flex; align-items:center; gap:7px; margin-top:8px; } .section-row label { white-space:nowrap; font-size:12px; } .section-row button { border:1px solid #ddd; border-radius:5px; background:white; padding:3px 8px; cursor:pointer; } button:disabled { opacity:.4; }
.info-options { display:flex; flex-wrap:wrap; gap:8px 14px; font-size:12px; } hr { border:0; border-top:1px solid #eee; margin-top:16px; }
.custom-section { border-top:1px solid #eee; padding-top:12px; margin-top:12px; } .custom-heading { display:flex; justify-content:space-between; gap:8px; } .custom-item { display:grid; gap:7px; margin:10px 0; }
</style>
