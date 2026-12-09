<template>
  <div class="professional-comparison">
    <p class="comparison-intro">同一份内容比较四种专业排版，参考布局支持多页照片；板块标题、显示设置和补充经历同步生效。</p>
    <div class="comparison-grid">
      <article v-for="t in templates" :key="t.id" class="comparison-card" :class="{ selected: store.resumeSetting.currentTemplate === t.id }">
        <header><b>{{ t.name }}</b><span>{{ t.description }}</span></header>
        <div class="comparison-paper" :ref="el => observe(el as HTMLElement | null, t.id)"><div :style="{ transform: `scale(${scales[t.id] || .3})`, height: `${heights[t.id] || 1123}px` }" class="comparison-inner"><ProfessionalRenderer :variant="t.id.replace('pro-', '')" /></div></div>
        <footer><a-button @click="enlarge = t.id">放大查看</a-button><a-button :type="store.resumeSetting.currentTemplate === t.id ? 'default' : 'primary'" @click="choose(t.id)">{{ store.resumeSetting.currentTemplate === t.id ? '正在使用' : '选择此版式' }}</a-button></footer>
      </article>
    </div>
    <a-modal :open="Boolean(enlarge)" title="完整预览" :width="850" :footer="null" @cancel="enlarge = ''"><div class="enlarged-paper"><ProfessionalRenderer v-if="enlarge" :variant="enlarge.replace('pro-', '')" /></div><a-button type="primary" @click="choose(enlarge); enlarge = ''">选择此版式</a-button></a-modal>
  </div>
</template>
<script setup lang="ts">
import { computed, nextTick, reactive, ref, onBeforeUnmount, watch } from 'vue';
import ProfessionalRenderer from '../../../template/professional/index.vue';
import { useResumeStore } from '../../../store';
import { PROFESSIONAL_TEMPLATES } from '../../../utils/projectStructure';
const store = useResumeStore();
const templates = computed(() => PROFESSIONAL_TEMPLATES);
const emit = defineEmits<{ selected: [] }>();
const scales = reactive<Record<string, number>>({}), heights = reactive<Record<string, number>>({});
const enlarge = ref('');
const nodes = new Map<string, HTMLElement>();
const observer = new ResizeObserver(() => measure());
function measure() { nodes.forEach((el, id) => { const sheet = el.querySelector('.pro-resume') as HTMLElement; heights[id] = sheet?.scrollHeight || 1123; scales[id] = Math.min(((el.parentElement?.clientWidth || 350) - 24) / 794, Math.max(240, innerHeight - 320) / heights[id]); el.style.width = `${794 * scales[id]}px`; el.style.height = `${heights[id] * scales[id]}px`; }); }
function observe(el: HTMLElement | null, id: string) { if (!el || nodes.get(id) === el) return; const old = nodes.get(id); if (old) observer.unobserve(old); nodes.set(id, el); observer.observe(el); const sheet = el.querySelector('.pro-resume'); if (sheet) observer.observe(sheet); measure(); }
watch(() => store.$state, async () => { await nextTick(); measure(); }, { deep: true });
onBeforeUnmount(() => observer.disconnect());
function choose(id: string) { store.updateResumeSetting({ currentTemplate: id }); emit('selected'); }
</script>
<style scoped>
.comparison-intro { font-size:13px; color:#777; margin:0 0 18px; }
.comparison-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:18px; align-items:start; }
.comparison-card { background:#f7f7f5; border:1px solid #e5e5e0; border-radius:10px; padding:12px; min-width:0; }
.comparison-card.selected { border-color:#bd8133; box-shadow:0 0 0 1px #bd8133; }
.comparison-card header b, .comparison-card header span { display:block; }
.comparison-card header b { font-size:14px; color:#333; }
.comparison-card header span { font-size:11px; color:#888; margin:5px 0 12px; }
.comparison-paper { width:100%; margin:0 auto; overflow:hidden; background:white; box-shadow:0 2px 8px #0000000c; }
.comparison-inner { width:794px; transform-origin:top left; }
.comparison-card footer { display:flex; justify-content:space-between; gap:6px; margin-top:14px; flex-wrap:wrap; }
.enlarged-paper { overflow:auto; max-height:70vh; background:#f7f7f7; margin-bottom:16px; }
@media(max-width:900px) { .comparison-grid { gap:9px; } .comparison-card { padding:7px; } }
</style>
