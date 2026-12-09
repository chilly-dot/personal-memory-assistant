<template>
  <details class="career-settings">
    <summary><span>⚙ 岗位与排版设置</span><small>{{ store.personalInfo.applicationPosition || '请填写目标岗位' }} · {{ store.career.pageMode === 'single' ? '单页精选' : '多页模式' }}</small></summary>
  <section class="career-panel">
    <div class="career-heading"><b>技术项目整理偏好</b><a-button type="link" size="small" @click="openMaterials">按岗位制作新版本</a-button></div>
    <a-radio-group v-model:value="store.career.direction" button-style="solid"><a-radio-button value="ai-app">AI 应用开发</a-radio-button><a-radio-button value="algorithm">算法工程</a-radio-button></a-radio-group>
    <div class="page-mode"><b>简历页数</b><a-radio-group v-model:value="store.career.pageMode" aria-label="简历页数模式"><a-radio-button value="multi">多页模式</a-radio-button><a-radio-button value="single">单页模式</a-radio-button></a-radio-group></div>
    <div v-if="store.career.pageMode === 'single' || store.resumeSetting.currentTemplate === 'pro-reference'" class="single-appearance">
      <b>强调色与照片</b>
      <div class="accent-options"><button v-for="color in colors" :key="color.value" type="button" :style="{ '--swatch': color.value }" :aria-pressed="accent === color.value" @click="store.resumeSetting.singleAccent = color.value">{{ color.name }}</button><label>自选颜色 <input type="color" aria-label="单页强调色" :value="accent" @input="setAccent" /></label></div>
      <a-checkbox :checked="store.resumeSetting.singleShowAvatar !== false" @update:checked="setAvatarVisible">显示右上角头像</a-checkbox>
      <small>头像在「个人信息」中上传；强调色用于项目名称、章节线条和页边装饰。</small>
    </div>
    <details v-if="!embedded"><summary>岗位职责与要求</summary><a-textarea v-model:value="store.career.jd" :maxlength="16000" :auto-size="{ minRows: 3, maxRows: 6 }" placeholder="粘贴具体岗位职责；岗位版本按职责筛选所有经历板块" aria-label="岗位要求" /></details>
    <div class="career-actions"><a-button @click="openMaterials">分析岗位并选择素材</a-button><a-button v-if="store.projects.length" :loading="ranking" @click="rank">调整技术项目排序</a-button></div>
    <p class="career-help">内容以具体岗位职责为准；学生工作与实验室管理可独立展示，不要求填写技术项目。单页模式优先控制篇幅，内容超页时可调整板块或改用多页。</p>
    <p v-for="gap in store.career.gaps || []" :key="gap" class="career-help">待补充：{{ gap }}</p>
    <p v-if="store.career.pageMode === 'single' && store.projects.length" class="single-selection">本次技术项目：{{ output.projects.map(p => p.projectName).join('、') || '所选技术项目尚需完善；管理经历不受此限制' }}</p>
    <div v-if="recommendations.length" class="recommendations"><div v-for="item in recommendations" :key="item.id"><b>{{ item.title }}</b><small>{{ item.missing?.length ? '待补充：' + item.missing.join('；') : item.reason }}</small></div><a-button size="small" @click="applyRanking">采用排序与精选项目</a-button></div>
  </section>
  </details>
</template>
<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { message } from 'ant-design-vue';
import { useResumeStore } from '../../../store';
import { getCurrentResumeId } from '../../../store/currentResume';
import { resumeForOutput } from '../../../utils/projectStructure';
import { singleAccent } from '../../../utils/singleAppearance';
const store = useResumeStore();
const embedded = window.parent !== window;
const output = computed(() => resumeForOutput(store.$state));
const colors = [{ name: '深蓝', value: '#1F4E79' }, { name: '墨绿', value: '#23645A' }, { name: '石墨', value: '#46556B' }];
const accent = computed(() => singleAccent(store.resumeSetting.singleAccent));
function setAccent(event: Event) { store.resumeSetting.singleAccent = singleAccent((event.target as HTMLInputElement).value); }
function setAvatarVisible(value: boolean) { store.resumeSetting.singleShowAvatar = value; }
watch(() => [store.resumeSetting.singleAccent, store.resumeSetting.singleShowAvatar], () => store.saveToLocalStorage());
const ranking = ref(false), recommendations = ref<any[]>([]);
let rankingResume = '';
let rankingSnapshot = '';
watch(() => store.career, () => { store.saveToLocalStorage(); recommendations.value = []; }, { deep: true });
watch(() => store.career.direction, direction => { if (['', 'AI 应用开发', '算法工程'].includes(store.personalInfo.applicationPosition)) store.updatePersonalInfo({ applicationPosition: direction === 'algorithm' ? '算法工程' : 'AI 应用开发' }); });
function openMaterials() { window.dispatchEvent(new Event('resume:role-plan')); }
async function rank() {
  ranking.value = true; rankingResume = getCurrentResumeId();
  rankingSnapshot = JSON.stringify({ projects: store.projects, career: store.career });
  try { const r = await fetch('/api/resume/project/recommend', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ projects: store.projects, direction: store.career.direction, jd: store.career.jd }) }); const j = await r.json(); if (!r.ok) throw new Error(); if (rankingResume === getCurrentResumeId() && rankingSnapshot === JSON.stringify({ projects: store.projects, career: store.career })) recommendations.value = j.projects; }
  catch { message.error('推荐失败，请重试'); } finally { ranking.value = false; }
}
function applyRanking() { if (rankingResume !== getCurrentResumeId() || rankingSnapshot !== JSON.stringify({ projects: store.projects, career: store.career })) { recommendations.value = []; message.info('内容已变化，请重新推荐'); return; } const scores = new Map(recommendations.value.map((r, i) => [r.id, i])); store.projects.sort((a, b) => (scores.get(a.id) ?? 999) - (scores.get(b.id) ?? 999)); store.projects.forEach(p => { p.included = recommendations.value.some(r => r.id === p.id && r.selected); }); store.saveToLocalStorage(); message.success('已采用推荐，可随时调整项目顺序与勾选'); }
</script>
<style scoped>
.career-settings { margin: 0 0 10px; border: 1px solid #eee2d0; border-radius: 8px; background: #fffdf7; }
.career-settings > summary { display: flex; align-items: center; justify-content: space-between; gap: 8px; cursor: pointer; padding: 10px 12px; font-size: 14px; font-weight: 600; list-style: none; }
.career-settings > summary::after { content: '⌄'; color: #99846a; }
.career-settings[open] > summary::after { content: '⌃'; }
.career-settings > summary small { margin-left: auto; font-size: 12px; color: #8c7862; font-weight: 400; }
.career-settings .career-panel { margin: 0; border: 0; background: transparent; padding: 12px; }
.career-panel { background:#fff; border:1px solid #e8e5de; border-radius:12px; margin:4px 8px 14px; padding:16px; font-family:'Microsoft YaHei',Arial,sans-serif; }
.career-heading { display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; }
.page-mode { display:flex; align-items:center; gap:12px; margin-top:15px; font-size:12px; }
.single-appearance { margin-top:15px; padding:12px; background:#f5f7fa; border-radius:8px; font-size:12px; }
.accent-options { display:flex; align-items:center; flex-wrap:wrap; gap:8px; margin:10px 0; }
.accent-options button { border:1px solid #d8dfe8; background:white; border-radius:6px; padding:5px 9px; color:var(--swatch); cursor:pointer; }
.accent-options button[aria-pressed="true"] { border-color:var(--swatch); box-shadow:0 0 0 1px var(--swatch); }
.accent-options input { width:30px; height:25px; vertical-align:middle; padding:0; border:0; cursor:pointer; }
.single-appearance small { display:block; margin-top:8px; color:#777; line-height:1.7; }
.single-selection { margin:8px 0 0; color:#555; font-size:12px; line-height:1.7; }
.career-panel details { margin-top:13px; font-size:12px; color:#777; }
.career-panel summary { cursor:pointer; margin-bottom:8px; }
.career-actions { display:flex; gap:8px; margin-top:14px; }
.career-help { font-size:11px; color:#888; margin:10px 0 0; line-height:1.7; }
.recommendations { margin-top:12px; font-size:12px; }
.recommendations small { display:block; color:#777; margin:4px 0 8px; }
.material-group { margin-top:15px; }
.material-group label { display:block; margin-top:8px; }
</style>
