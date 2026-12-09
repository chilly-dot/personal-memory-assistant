<template>
  <div class="resume-container" :style="colorShadesStyle">
    <div class="layout">
      <!-- 左侧栏：联系方式 / 技能 / 荣誉 -->
      <aside class="sidebar">
        <div class="avatar-wrap" v-if="resume.personalInfo.avatar">
          <img :src="resume.personalInfo.avatar" alt="头像" />
        </div>
        <h1 class="name">{{ resume.personalInfo.name }}</h1>
        <div class="intent" v-if="resume.personalInfo.applicationPosition">
          {{ resume.personalInfo.applicationPosition }}
        </div>

        <div class="side-block">
          <div class="side-title">联系方式</div>
          <ul class="contact-list">
            <li v-if="resume.personalInfo.gender">{{ resume.personalInfo.gender }}</li>
            <li v-if="resume.personalInfo.age">{{ resume.personalInfo.age }} 岁</li>
            <li v-if="resume.personalInfo.phone">{{ resume.personalInfo.phone }}</li>
            <li v-if="resume.personalInfo.email">{{ resume.personalInfo.email }}</li>
            <li v-if="resume.personalInfo.politicalStatus">{{ resume.personalInfo.politicalStatus }}</li>
            <li v-if="resume.personalInfo.website">{{ resume.personalInfo.website }}</li>
          </ul>
        </div>

        <div class="side-block" v-if="resume.education.length">
          <div class="side-title">教育背景</div>
          <div class="side-item" v-for="edu in resume.education" :key="edu.id">
            <div class="side-name">{{ edu.school }}</div>
            <div class="side-sub">{{ [edu.degree, edu.major].filter(Boolean).join(' · ') }}</div>
            <div class="side-sub" v-if="edu.startDate">{{ edu.startDate }} ~ {{ edu.endDate || '至今' }}</div>
          </div>
        </div>

        <div class="side-block" v-if="resume.skills.length">
          <div class="side-title">技能特长</div>
          <span class="chip" v-for="skill in resume.skills" :key="skill.id">{{ skill.skillName }}</span>
        </div>

        <div class="side-block" v-if="resume.honors.length">
          <div class="side-title">荣誉奖项</div>
          <div class="side-item" v-for="honor in resume.honors" :key="honor.id">
            <div class="side-name" v-html="marked(honor.honorName)"></div>
            <div class="side-sub" v-if="honor.date">{{ honor.date }}</div>
          </div>
        </div>
      </aside>

      <!-- 右主栏 -->
      <main class="main">
        <section v-if="resume.summary" class="resume-section">
          <h2 class="section-title">个人总结</h2>
          <div class="summary" v-html="marked(resume.summary)"></div>
        </section>

        <section v-if="resume.workExperience.length" class="resume-section">
          <h2 class="section-title">工作经历</h2>
          <div class="item" v-for="work in resume.workExperience" :key="work.id">
            <div class="item-head">
              <b class="item-name">{{ work.company }}</b>
              <span class="muted" v-if="work.position">{{ work.position }}</span>
              <span class="time" v-if="work.startDate">{{ work.startDate }} ~ {{ work.endDate || '至今' }}</span>
            </div>
            <div v-if="work.description" class="desc" v-html="marked(work.description)"></div>
          </div>
        </section>

        <section v-if="resume.projects.length" class="resume-section">
          <h2 class="section-title">项目经历</h2>
          <div class="item" v-for="project in resume.projects" :key="project.id">
            <div class="item-head">
              <b class="item-name">{{ project.projectName }}</b>
              <span class="muted" v-if="project.role">{{ project.role }}</span>
              <span class="time" v-if="project.startDate">{{ project.startDate }} ~ {{ project.endDate || '至今' }}</span>
            </div>
            <ProjectBody :project="project" />
          </div>
        </section>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import ProjectBody from "../ProjectBody.vue";
import { resumeForOutput } from "../../utils/projectStructure";
import { useResumeStore } from '../../store/useResumeStore';
import { computed } from 'vue';
import type { ColorShades } from '../../types/color';
import { marked } from 'marked';

const props = defineProps<{
  colorShades: ColorShades;
}>();

const resumeStore = useResumeStore();
const resume = computed(() => resumeForOutput(resumeStore.$state));

const colorShadesStyle = computed(() => ({
  '--primary': props.colorShades.base,
  '--primary-soft': props.colorShades.lighter,
  '--accent': props.colorShades.dark,
}));
</script>

<style scoped>
.resume-container {
  max-width: 960px;
  margin: 0 auto;
  background: #ffffff;
  border-radius: 10px;
  box-sizing: border-box;
  font-family: 'zql', 'Microsoft YaHei', sans-serif;
  font-size: 14px;
  color: #333;
  line-height: 1.6;
  overflow: hidden;
}

.layout { display: flex; min-height: 100%; }

/* ---------- 左侧栏 ---------- */
.sidebar {
  flex: 0 0 33%;
  background: var(--primary-soft);
  padding: 26px 18px;
  color: #333;
}

.avatar-wrap { text-align: center; margin-bottom: 10px; }
.avatar-wrap img { width: 92px; height: 92px; object-fit: cover; border-radius: 50%; border: 3px solid #fff; }

.name { text-align: center; font-size: 22px; color: var(--primary); margin: 4px 0 2px; }
.intent { text-align: center; font-size: 13px; color: var(--accent); font-weight: 600; margin-bottom: 8px; }

.side-block { margin-top: 18px; }
.side-title {
  font-size: 14px; font-weight: 700; color: var(--primary);
  border-bottom: 2px solid var(--primary);
  padding-bottom: 4px; margin-bottom: 8px;
}
.contact-list { list-style: none; margin: 0; padding: 0; font-size: 12.5px; }
.contact-list li { margin: 3px 0; word-break: break-all; }
.side-item { margin-bottom: 8px; }
.side-name { font-weight: 600; font-size: 13px; }
.side-sub { font-size: 12px; color: #666; }
.chip {
  display: inline-block; margin: 0 6px 6px 0;
  background: #ffffff; color: var(--primary);
  border: 1px solid var(--primary);
  border-radius: 999px; padding: 1px 10px; font-size: 12px;
}

/* ---------- 主栏 ---------- */
.main { flex: 1; padding: 26px 24px; min-width: 0; }

.resume-section { margin-bottom: 20px; }
.section-title {
  font-size: 16px; color: var(--primary); margin: 0 0 10px;
  padding-left: 10px; border-left: 4px solid var(--primary);
}

.item { margin-bottom: 12px; }
.item-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.item-name { font-size: 14.5px; color: #222; }
.muted { color: #666; font-size: 13px; }
.time { margin-left: auto; color: #888; font-size: 12px; }
.desc { margin-top: 4px; font-size: 13px; color: #444; }
.brief { color: #555; }
.desc-list { margin: 4px 0 0; padding-left: 1.3em; font-size: 13px; color: #444; }
.desc-list li { margin: 2px 0; }
.summary { font-size: 13.5px; color: #444; }
</style>
