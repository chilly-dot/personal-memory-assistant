<template>
  <article ref="paper" class="pro-resume" :class="[`pro-${variant}`, { 'pro-single': single }]" :style="single || reference ? { '--pro-accent': accent } : undefined" :data-variant="variant">
    <header v-if="reference" class="ref-header">
      <div class="ref-name"><h1>{{ data.personalInfo.name || '姓名' }}</h1></div>
      <div class="ref-details" :class="{'ref-has-avatar': avatar}"><div class="ref-info"><template v-if="fields.length && sectionVisible(data,'personalInfo')"><h2><span>{{ sectionTitle(data,'personalInfo') }}</span></h2><div class="ref-info-grid"><p v-for="field in fields" :key="field.key" :data-field="field.key"><b>{{ field.label }}：</b>{{ field.value }}</p></div></template></div><img v-if="avatar" class="pro-avatar" :src="avatar" alt="简历头像" @load="measure" /></div>
    </header>
    <header v-else class="pro-header">
      <div class="pro-identity"><h1>{{ data.personalInfo.name || '姓名' }}</h1>
        <p class="pro-position">{{ data.personalInfo.applicationPosition || (data.career?.direction === 'algorithm' ? '算法工程' : 'AI 应用开发') }}</p>
      </div>
      <div class="pro-contact"><span v-for="value in contacts" :key="value"><a v-if="contactUrl(value)" :href="contactUrl(value)" target="_blank" rel="noopener noreferrer">{{ value }}</a><template v-else>{{ value }}</template></span></div>
      <img v-if="avatar" class="pro-avatar" :src="avatar" alt="简历头像" @load="measure" />
    </header>
    <section v-for="key in sections" :key="key" class="pro-section" :data-section="key">
      <h2><span>{{ sectionTitle(data,key) }}</span></h2>
      <template v-if="key === 'projects'">
        <div v-for="p in data.projects.filter(p => p.included !== false && p.projectName.trim())" :key="p.id" class="pro-project pro-entry" :data-project="p.id" @click="emit('edit', p.id)">
          <div class="pro-entry-head"><h3>{{ p.projectName }}<span v-if="p.role" class="pro-role">{{ p.role }}</span></h3><time>{{ dateRange(p) }}</time></div>
          <div v-for="block in (reference ? referenceBlocks(p) : projectBlocks(p)).filter(b => b.visible && b.text.trim())" :key="block.key" class="pro-block" :class="`pro-block-${block.key}`">
            <template v-if="block.key === 'intro' || block.key === 'stack' || reference && block.key === 'results'">
              <p><b class="pro-label">{{ block.label }}：</b>{{ block.text }}</p>
            </template>
            <template v-else>
              <h4>{{ block.label }}{{ reference ? '：' : '' }}</h4>
              <ul><li v-for="(line, i) in lines(block.text)" :key="i"><template v-for="(part, j) in emphasis(line)" :key="j"><strong v-if="part.bold">{{ part.text }}</strong><template v-else>{{ part.text }}</template></template></li></ul>
            </template>
          </div>
        </div>
      </template>
      <template v-else-if="key === 'education'">
        <div v-for="e in data.education.filter(e => e.school.trim())" :key="e.id" class="pro-entry">
          <div class="pro-entry-head"><h3>{{ e.school }}<span class="pro-role">{{ [e.degree, e.major].filter(Boolean).join(' · ') }}</span></h3><time>{{ dateRange(e) }}</time></div>
          <ul v-if="e.description"><li v-for="(line,i) in lines(e.description)" :key="i">{{ line }}</li></ul>
        </div>
      </template>
      <template v-else-if="key === 'workExperience'">
        <div v-for="w in data.workExperience.filter(w => w.company.trim())" :key="w.id" class="pro-entry">
          <div class="pro-entry-head"><h3>{{ w.company }}<span class="pro-role">{{ w.position }}</span></h3><time>{{ dateRange(w) }}</time></div>
          <ul><li v-for="(line, i) in lines(w.description)" :key="i">{{ line }}</li></ul>
        </div>
      </template>
      <ul v-else-if="key === 'skills'" class="pro-skills"><li v-for="s in data.skills.filter(s => s.skillName.trim())" :key="s.id">{{ s.skillName }}</li></ul>
      <template v-else-if="key === 'honors'">
        <div v-for="h in data.honors.filter(h => h.honorName.trim())" :key="h.id" class="pro-entry"><div class="pro-entry-head"><h3>{{ h.honorName }}</h3><time>{{ month(h.date) }}</time></div><ul v-if="reference && h.description"><li v-for="(line,i) in lines(h.description)" :key="i">{{ line }}</li></ul><p v-else-if="h.description">{{ h.description }}</p></div>
      </template>
      <p v-else-if="key === 'summary'">{{ data.summary }}</p>
      <template v-else-if="key.startsWith('custom:')"><div v-for="(item,i) in customItems(key)" :key="i" class="pro-entry"><div v-if="item.title || item.date" class="pro-entry-head"><h3>{{ item.title }}</h3><time>{{ month(item.date) }}</time></div><ul v-if="item.description"><li v-for="(line,j) in lines(item.description)" :key="j">{{ line }}</li></ul></div></template>
    </section>
  </article>
</template>
<script setup lang="ts">
import { computed, ref, watch, nextTick, onMounted, onBeforeUnmount } from 'vue';
import { useResumeStore } from '../../store';
import type { ResumeState, SectionKey } from '../../types/resume';
import { dateRange, month, projectBlocks, lines, resumeForOutput } from '../../utils/projectStructure';
import { singleAccent, safeAvatar } from '../../utils/singleAppearance';
import { personalFields, sectionTitle, sectionVisible, referenceBlocks } from '../../utils/referenceLayout';
const props = defineProps<{ variant?: string; resume?: ResumeState }>();
const emit = defineEmits<{ edit: [id: number]; fit: [count: number] }>();
const store = useResumeStore();
const paper = ref<HTMLElement>();
const count = ref(4);
const source = computed(() => props.resume || store.$state);
const single = computed(() => source.value.career?.pageMode === 'single');
const accent = computed(() => singleAccent(source.value.resumeSetting.singleAccent));
const avatar = computed(() => (single.value || reference.value) && source.value.resumeSetting.singleShowAvatar !== false ? safeAvatar(source.value.personalInfo.avatar) : '');
const data = computed(() => resumeForOutput(source.value, count.value));
const variant = computed(() => props.variant || String(data.value.resumeSetting.currentTemplate).replace('pro-', '') || 'standard');
const reference = computed(() => variant.value === 'reference');
const fields = computed(() => personalFields(data.value));
let disposed = false, revision = 0;
async function measure() {
  const current = ++revision;
  await nextTick();
  await document.fonts.ready;
  if (disposed || current !== revision || !paper.value || !single.value) return;
  const root = paper.value, last = root.lastElementChild as HTMLElement;
  const box = root.getBoundingClientRect(), scale = box.width / 794;
  if (!scale || !last) return;
  const used = (last.getBoundingClientRect().bottom - box.top) / scale;
  // Reserve breathing room for Word's line wrapping and the lower accent band.
  const available = 1123 - parseFloat(getComputedStyle(root).paddingBottom) - 28;
  if (used > available && count.value > 2 && data.value.projects.length > 2) {
    count.value = Math.max(2, data.value.projects.length - 1);
    await measure();
  } else emit('fit', Math.min(count.value, Math.max(2, data.value.projects.length)));
}
watch(() => {
  const { singleProjectCount: _count, ...career } = source.value.career;
  return JSON.stringify({ ...source.value, career, variant: variant.value });
}, () => { count.value = 4; void measure(); }, { immediate: true });
onMounted(measure);
onBeforeUnmount(() => { disposed = true; revision++; });
defineExpose({ settle: async () => { await measure(); await nextTick(); await measure(); } });
const contacts = computed(() => [data.value.personalInfo.phone, data.value.personalInfo.email, data.value.personalInfo.website,
  [data.value.personalInfo.university, data.value.personalInfo.major].filter(Boolean).join(' · ')].filter(Boolean));
function customItems(key:string) { return data.value.customSections?.find(s => `custom:${s.id}` === key)?.items.filter(i => i.title.trim() || i.description.trim()) || []; }
const sections = computed(() => data.value.sectionOrder.filter(key => {
  const d = data.value;
  if (!sectionVisible(d,key)) return false;
  if (key === 'personalInfo') return false;
  if (key.startsWith('custom:')) return customItems(key).length > 0;
  if (key === 'summary') return Boolean(d.summary?.trim());
  const field: Record<string, string> = { education: 'school', projects: 'projectName', workExperience: 'company', skills: 'skillName', honors: 'honorName' };
  return ((d as unknown as Record<string, any[]>)[key] || []).some(x => String(x[field[key]] || '').trim() && (key !== 'projects' || x.included !== false));
}) as SectionKey[]);
function emphasis(text: string) {
  return text.split(/(\d+(?:\.\d+)?(?:%|％|ms|秒|个|条|倍|万|GB|MB)?)/g).filter(Boolean).map(t => ({ text: t, bold: /^\d/.test(t) }));
}
function contactUrl(value: string) { if (/^https?:\/\//i.test(value)) return value; if (value === data.value.personalInfo.email && value.includes('@')) return `mailto:${encodeURIComponent(value)}`; return undefined; }
</script>
<style src="../../../../frontend/assets/resume-professional.css"></style>
