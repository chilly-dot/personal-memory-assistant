<template>
  <div class="resume-container" :style="colorShadesStyle">
    <!-- 居中头部 -->
    <header class="resume-header">
      <div class="avatar-wrap" v-if="resume.personalInfo.avatar">
        <img :src="resume.personalInfo.avatar" alt="头像" />
      </div>
      <h1 class="name">{{ resume.personalInfo.name }}</h1>
      <div class="intent" v-if="resume.personalInfo.applicationPosition">
        求职意向：{{ resume.personalInfo.applicationPosition }}
      </div>
      <div class="contact-line">
        <span v-if="resume.personalInfo.gender">{{ resume.personalInfo.gender }}</span>
        <span v-if="resume.personalInfo.age">{{ resume.personalInfo.age }} 岁</span>
        <span v-if="resume.personalInfo.phone">{{ resume.personalInfo.phone }}</span>
        <span v-if="resume.personalInfo.email">{{ resume.personalInfo.email }}</span>
        <span v-if="resume.personalInfo.university">{{ resume.personalInfo.university }}</span>
        <span v-if="resume.personalInfo.major">{{ resume.personalInfo.major }}</span>
        <span v-if="resume.personalInfo.politicalStatus">{{ resume.personalInfo.politicalStatus }}</span>
        <a v-if="resume.personalInfo.website" :href="resume.personalInfo.website" target="_blank">{{ resume.personalInfo.website }}</a>
      </div>
    </header>

    <!-- 个人总结 -->
    <section v-if="resume.summary" class="resume-section">
      <h2 class="section-title">个人总结</h2>
      <div class="summary" v-html="marked(resume.summary)"></div>
    </section>

    <!-- 教育经历 -->
    <section v-if="resume.education.length" class="resume-section">
      <h2 class="section-title">教育经历</h2>
      <div class="item" v-for="edu in resume.education" :key="edu.id">
        <div class="item-head">
          <b class="item-name">{{ edu.school }}</b>
          <span class="muted">{{ [edu.degree, edu.major].filter(Boolean).join(' · ') }}</span>
          <span class="time" v-if="edu.startDate">{{ edu.startDate }} ~ {{ edu.endDate || '至今' }}</span>
        </div>
      </div>
    </section>

    <!-- 工作经历 -->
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

    <!-- 项目经历 -->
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

    <!-- 技能特长 -->
    <section v-if="resume.skills.length" class="resume-section">
      <h2 class="section-title">技能特长</h2>
      <p v-for="skill in resume.skills" :key="skill.id" class="skill-line" v-html="marked(skill.skillName)"></p>
    </section>

    <!-- 荣誉奖项 -->
    <section v-if="resume.honors.length" class="resume-section">
      <h2 class="section-title">荣誉奖项</h2>
      <div class="item" v-for="honor in resume.honors" :key="honor.id">
        <div class="item-head">
          <span class="item-name" v-html="marked(honor.honorName)"></span>
          <span class="time" v-if="honor.date">{{ honor.date }}</span>
        </div>
        <div v-if="honor.description" class="desc" v-html="marked(honor.description)"></div>
      </div>
    </section>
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
  '--deep': props.colorShades.deepest,
  '--rule': props.colorShades.light,
}));
</script>

<style scoped>
.resume-container {
  max-width: 900px;
  margin: 0 auto;
  background: #ffffff;
  border-radius: 10px;
  box-sizing: border-box;
  font-family: 'Georgia', 'STSong', 'SimSun', 'zql', serif;
  font-size: 14px;
  color: #2c2c2c;
  line-height: 1.7;
  padding: 34px 46px;
}

/* ---------- 头部 ---------- */
.resume-header { text-align: center; padding-bottom: 14px; border-bottom: 3px double var(--primary); }
.avatar-wrap img { width: 84px; height: 84px; object-fit: cover; border-radius: 50%; margin-bottom: 8px; }
.name { font-size: 26px; letter-spacing: 0.12em; color: var(--deep); margin: 0 0 2px; }
.intent { font-size: 13.5px; color: var(--primary); margin-bottom: 8px; }
.contact-line { display: flex; flex-wrap: wrap; justify-content: center; gap: 4px 14px; font-size: 12.5px; color: #555; }

/* ---------- 板块 ---------- */
.resume-section { margin-top: 20px; }
.section-title {
  font-size: 15.5px; letter-spacing: 0.2em; color: var(--deep);
  margin: 0 0 10px; padding-bottom: 4px;
  border-bottom: 1px solid var(--rule);
}

.item { margin-bottom: 10px; }
.item-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.item-name { font-size: 14.5px; color: #1d1d1d; }
.muted { color: #666; font-size: 13px; }
.time { margin-left: auto; color: #888; font-size: 12.5px; font-style: italic; }
.desc { margin-top: 4px; font-size: 13px; color: #3d3d3d; }
.brief { color: #555; }
.desc-list { margin: 4px 0 0; padding-left: 1.3em; font-size: 13px; color: #3d3d3d; }
.desc-list li { margin: 2px 0; }
.skill-line { margin: 2px 0; font-size: 13px; }
.summary { font-size: 13.5px; color: #3d3d3d; }
</style>
