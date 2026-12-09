<template>
  <div class="custom-resume" :class="{ 'is-double': isDouble }" :style="tplStyle">
    <!-- 单栏：顶部个人信息 -->
    <section v-if="!isDouble && order.includes('personalInfo')" class="sec sec-personal">
      <div class="personal-head">
        <div class="personal-text">
          <div class="p-name" v-if="resume.personalInfo.name">{{ resume.personalInfo.name }}</div>
          <div class="p-intent" v-if="resume.personalInfo.applicationPosition">
            求职意向：{{ resume.personalInfo.applicationPosition }}
          </div>
          <div class="p-contact">
            <span v-if="resume.personalInfo.gender">{{ resume.personalInfo.gender }}</span>
            <span v-if="resume.personalInfo.age">{{ resume.personalInfo.age }} 岁</span>
            <span v-if="resume.personalInfo.phone">{{ resume.personalInfo.phone }}</span>
            <span v-if="resume.personalInfo.email">{{ resume.personalInfo.email }}</span>
            <span v-if="resume.personalInfo.politicalStatus">{{ resume.personalInfo.politicalStatus }}</span>
          </div>
        </div>
        <div class="p-avatar" v-if="resume.personalInfo.avatar">
          <img :src="resume.personalInfo.avatar" alt="照片" />
        </div>
      </div>
      <div class="p-school" v-if="resume.personalInfo.university || resume.personalInfo.major || resume.personalInfo.website">
        <span v-if="resume.personalInfo.university">{{ resume.personalInfo.university }}</span>
        <span v-if="resume.personalInfo.major">{{ resume.personalInfo.major }}</span>
        <a v-if="resume.personalInfo.website" :href="resume.personalInfo.website" target="_blank">{{ resume.personalInfo.website }}</a>
      </div>
    </section>

    <div class="cols">
      <!-- 双栏侧边 -->
      <aside v-if="isDouble" class="side">
        <div class="side-personal">
          <div class="p-avatar round" v-if="resume.personalInfo.avatar">
            <img :src="resume.personalInfo.avatar" alt="照片" />
          </div>
          <div class="side-name" v-if="resume.personalInfo.name">{{ resume.personalInfo.name }}</div>
          <div class="side-intent" v-if="resume.personalInfo.applicationPosition">{{ resume.personalInfo.applicationPosition }}</div>
        </div>
        <div class="side-block" v-if="hasPersonalDetail">
          <div class="side-title">{{ titleOf('personalInfo') }}</div>
          <ul class="side-list">
            <li v-if="resume.personalInfo.gender">{{ resume.personalInfo.gender }}</li>
            <li v-if="resume.personalInfo.age">{{ resume.personalInfo.age }} 岁</li>
            <li v-if="resume.personalInfo.phone">{{ resume.personalInfo.phone }}</li>
            <li v-if="resume.personalInfo.email">{{ resume.personalInfo.email }}</li>
            <li v-if="resume.personalInfo.politicalStatus">{{ resume.personalInfo.politicalStatus }}</li>
            <li v-if="resume.personalInfo.university">{{ resume.personalInfo.university }}</li>
            <li v-if="resume.personalInfo.major">{{ resume.personalInfo.major }}</li>
            <li v-if="resume.personalInfo.website">{{ resume.personalInfo.website }}</li>
          </ul>
        </div>
        <template v-for="key in sideSections" :key="key">
          <div class="side-block" v-if="filled(key)">
            <div class="side-title">{{ titleOf(key) }}</div>
            <template v-if="key === 'skills'">
              <span class="chip" v-for="s in resume.skills" :key="s.id">{{ s.skillName }}</span>
            </template>
            <template v-else-if="key === 'honors'">
              <div class="side-item" v-for="h in resume.honors" :key="h.id">
                <div class="side-item-name">{{ h.honorName }}</div>
                <div class="side-item-sub" v-if="h.date">{{ h.date }}</div>
              </div>
            </template>
            <template v-else-if="key === 'education'">
              <div class="side-item" v-for="e in resume.education" :key="e.id">
                <div class="side-item-name">{{ e.school }}</div>
                <div class="side-item-sub">{{ [e.degree, e.major].filter(Boolean).join(' · ') }}</div>
                <div class="side-item-sub" v-if="e.startDate">{{ e.startDate }} ~ {{ e.endDate || '至今' }}</div>
              </div>
            </template>
            <template v-else-if="key === 'summary'">
              <div class="side-summary">{{ resume.summary }}</div>
            </template>
            <template v-else-if="key === 'projects'">
              <div class="side-item" v-for="p in resume.projects" :key="p.id">
                <div class="side-item-name">{{ p.projectName }}</div>
                <div class="side-item-sub" v-if="p.startDate">{{ p.startDate }} ~ {{ p.endDate || '至今' }}</div>
              </div>
            </template>
            <template v-else-if="key === 'workExperience'">
              <div class="side-item" v-for="w in resume.workExperience" :key="w.id">
                <div class="side-item-name">{{ w.company }}</div>
                <div class="side-item-sub" v-if="w.startDate">{{ w.startDate }} ~ {{ w.endDate || '至今' }}</div>
              </div>
            </template>
          </div>
        </template>
      </aside>

      <!-- 主栏 -->
      <main class="main">
        <template v-for="key in mainSections" :key="key">
          <section class="sec" v-if="filled(key)" :class="`sec-${key}`">
            <div class="sec-head">
              <span class="sec-bar"></span>
              <span class="sec-title">{{ titleOf(key) }}</span>
            </div>

            <!-- 教育背景 -->
            <div v-if="key === 'education'" class="item" v-for="e in resume.education" :key="e.id">
              <div class="item-line">
                <b>{{ e.school }}</b>
                <span class="muted" v-if="e.degree || e.major">{{ [e.degree, e.major].filter(Boolean).join(' · ') }}</span>
                <i class="dates" v-if="e.startDate">{{ e.startDate }} ~ {{ e.endDate || '至今' }}</i>
              </div>
            </div>

            <!-- 项目经历 -->
            <div v-else-if="key === 'projects'" class="item" v-for="p in resume.projects" :key="p.id">
              <div class="item-line">
                <b>{{ p.projectName }}</b>
                <span class="muted" v-if="p.role">{{ p.role }}</span>
                <i class="dates" v-if="p.startDate">{{ p.startDate }} ~ {{ p.endDate || '至今' }}</i>
              </div>
              <ProjectBody :project="p" />
            </div>

            <!-- 工作经历 -->
            <div v-else-if="key === 'workExperience'" class="item" v-for="w in resume.workExperience" :key="w.id">
              <div class="item-line">
                <b>{{ w.company }}</b>
                <span class="muted" v-if="w.position">{{ w.position }}</span>
                <i class="dates" v-if="w.startDate">{{ w.startDate }} ~ {{ w.endDate || '至今' }}</i>
              </div>
              <ul class="desc">
                <li v-for="(line, i) in lines(w.description)" :key="i" v-html="marked(line)"></li>
              </ul>
            </div>

            <!-- 技能特长 -->
            <div v-else-if="key === 'skills'" class="chips">
              <span class="chip" v-for="s in resume.skills" :key="s.id">{{ s.skillName }}</span>
            </div>

            <!-- 荣誉奖项 -->
            <div v-else-if="key === 'honors'" class="item" v-for="h in resume.honors" :key="h.id">
              <div class="item-line">
                <b>{{ h.honorName }}</b>
                <i class="dates" v-if="h.date">{{ h.date }}</i>
              </div>
              <div class="item-brief" v-if="h.description" v-html="marked(h.description)"></div>
            </div>

            <!-- 自我评价 -->
            <p v-else-if="key === 'summary'" class="summary" v-html="marked(resume.summary)"></p>
          </section>
        </template>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import ProjectBody from "../ProjectBody.vue";
import { resumeForOutput } from "../../utils/projectStructure";
import { computed } from 'vue';
import { marked } from 'marked';
import { useResumeStore } from '../../store/useResumeStore';

// 通用模板渲染器：渲染「导入的模板包 / 由完整简历生成的模板」。
// 版式完全由 config（后端 data/resume_templates/<id>/template.json）驱动，
// 简历数据仍来自全局 store；config 缺省时退化为单栏默认样式。
const props = defineProps<{
  colorShades?: Record<string, string> | null;
  customConfig?: Record<string, any> | null;
}>();

const resumeStore = useResumeStore();
const resume = computed(() => resumeForOutput(resumeStore.$state));

const cfg = computed<Record<string, any>>(() => props.customConfig || {});
const isDouble = computed(() => cfg.value.layout === 'double');
const order = computed<string[]>(() =>
  Array.isArray(cfg.value.section_order) && cfg.value.section_order.length
    ? cfg.value.section_order
    : ['personalInfo', 'education', 'projects', 'workExperience', 'skills', 'honors', 'summary']);
const sideSections = computed<string[]>(() =>
  isDouble.value ? (cfg.value.sidebar_sections || ['skills', 'honors']).filter((k: string) => k !== 'personalInfo') : []);
const mainSections = computed<string[]>(() =>
  order.value.filter((k) => k !== 'personalInfo' && !sideSections.value.includes(k)));

const titleOf = (key: string) =>
  (cfg.value.section_titles && cfg.value.section_titles[key]) || ({
    personalInfo: '基本信息', education: '教育背景', projects: '项目经历',
    workExperience: '工作经历', skills: '技能特长', honors: '荣誉奖项', summary: '自我评价',
  } as Record<string, string>)[key] || key;

const hasPersonalDetail = computed(() => {
  const p = resume.value.personalInfo;
  return !!(p.gender || p.age || p.phone || p.email || p.politicalStatus || p.university || p.major || p.website);
});

const filled = (key: string) => {
  const r = resume.value;
  switch (key) {
    case 'personalInfo': return isDouble.value ? hasPersonalDetail.value || !!r.personalInfo.name : true;
    case 'education': return r.education.length > 0;
    case 'projects': return r.projects.length > 0;
    case 'workExperience': return r.workExperience.length > 0;
    case 'skills': return r.skills.length > 0;
    case 'honors': return r.honors.length > 0;
    case 'summary': return !!(r.summary || '').trim();
    default: return false;
  }
};

const lines = (text: string) =>
  (text || '').split('\n').map(s => s.trim()).filter(Boolean);

const tplStyle = computed(() => {
  const primary = cfg.value.primary_color || '#2B4C7E';
  const accent = cfg.value.accent_color || '#C47B25';
  return {
    '--tpl-primary': primary,
    '--tpl-accent': accent,
    '--tpl-primary-soft': hexAlpha(primary, 0.08),
    '--tpl-primary-border': hexAlpha(primary, 0.3),
    '--tpl-accent-soft': hexAlpha(accent, 0.14),
    '--tpl-font-size': `${cfg.value.font_size || 14}px`,
    '--tpl-spacing': `${cfg.value.section_spacing ?? 10}px`,
  };
});

// html2canvas 不支持 color-mix()，透明色在 JS 里预计算
function hexAlpha(hex: string, alpha: number): string {
  const m = /^#?([0-9a-fA-F]{6})$/.exec(hex || '');
  if (!m) return `rgba(43,76,126,${alpha})`;
  const h = m[1];
  return `rgba(${parseInt(h.slice(0, 2), 16)},${parseInt(h.slice(2, 4), 16)},${parseInt(h.slice(4, 6), 16)},${alpha})`;
}
</script>

<style scoped>
.custom-resume {
  max-width: 960px;
  margin: 0 auto;
  background: #ffffff;
  border-radius: 10px;
  box-sizing: border-box;
  font-family: 'zql', 'Microsoft YaHei', sans-serif;
  font-size: var(--tpl-font-size, 14px);
  color: #333;
  line-height: 1.6;
  padding: 28px 34px;
}

/* ---------- 单栏个人信息 ---------- */
.personal-head { display: flex; justify-content: space-between; align-items: center; }
.p-name { font-size: 1.7em; font-weight: 700; color: var(--tpl-primary); }
.p-intent { margin-top: 4px; font-weight: 600; color: var(--tpl-accent); }
.p-contact { margin-top: 8px; display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 0.9em; color: #555; }
.p-school { margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 0.9em; color: #555; }
.p-avatar img { width: 84px; height: 112px; object-fit: cover; border-radius: 6px; border: 2px solid var(--tpl-primary); }

/* ---------- 双栏 ---------- */
.cols { display: flex; gap: 22px; }
.is-double .cols { margin-top: 0; }
.side {
  flex: 0 0 32%;
  background: var(--tpl-primary-soft);
  border-radius: 8px;
  padding: 16px 14px;
  align-self: stretch;
}
.is-double .side-personal { text-align: center; padding-bottom: 10px; }
.is-double .p-avatar.round img { width: 88px; height: 88px; border-radius: 50%; margin: 0 auto; }
.is-double .side-name { font-size: 1.4em; font-weight: 700; color: var(--tpl-primary); margin-top: 8px; }
.is-double .side-intent { font-size: 0.9em; color: var(--tpl-accent); }
.side-block { margin-top: var(--tpl-spacing, 10px); }
.side-title {
  font-weight: 700; color: var(--tpl-primary);
  border-bottom: 2px solid var(--tpl-primary);
  padding-bottom: 3px; margin-bottom: 6px; font-size: 1em;
}
.side-list { list-style: none; margin: 0; padding: 0; font-size: 0.88em; color: #444; }
.side-list li { margin: 2px 0; word-break: break-all; }
.side-item { margin: 6px 0; }
.side-item-name { font-weight: 600; font-size: 0.92em; }
.side-item-sub { font-size: 0.82em; color: #666; }
.side-summary { font-size: 0.85em; color: #444; }
.main { flex: 1; min-width: 0; }

/* ---------- 主栏板块 ---------- */
.sec { margin-top: var(--tpl-spacing, 10px); }
.sec:first-child { margin-top: 0; }
.sec-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.sec-bar { width: 5px; height: 1.1em; background: var(--tpl-primary); border-radius: 3px; }
.sec-title { font-size: 1.15em; font-weight: 700; color: var(--tpl-primary); }

.item { margin-bottom: 10px; }
.item-line { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.item-line b { font-size: 1.02em; color: #222; }
.muted { color: #666; font-size: 0.9em; }
.dates { margin-left: auto; font-style: normal; color: #888; font-size: 0.85em; }
.item-brief { margin-top: 3px; color: #555; font-size: 0.92em; }
.desc { margin: 4px 0 0; padding-left: 1.2em; }
.desc li { margin: 2px 0; color: #444; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip {
  background: var(--tpl-accent-soft);
  color: var(--tpl-primary);
  border: 1px solid var(--tpl-primary-border);
  padding: 2px 10px; border-radius: 999px; font-size: 0.88em;
}
.summary { margin: 0; color: #444; }
</style>
