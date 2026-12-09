<script lang="ts" setup>
import { computed, inject, type Ref, ref, watch } from "vue";
import { message } from 'ant-design-vue';
import { CarryOutOutlined, FolderOpenOutlined, FileTextOutlined, CopyOutlined } from '@ant-design/icons-vue';
import { useResumeStore } from "../../../store";
import { toRef } from "vue";
const resume = toRef(useResumeStore());
const embedded = window.parent !== window;

interface ExperienceOption {
  label: string;
  value: string;
}
// 构建经历的选项
const experienceOptions = computed<ExperienceOption[]>(() => [
  ...resume.value.projects.filter(item => item.projectName.trim()).map(item => ({
    label: '项目：' + item.projectName,
    value: '项目简介：' + item.briefIntroduction + '\n项目描述：' + item.description,
  })),
  ...resume.value.workExperience.filter(item => item.company.trim()).map(item => ({
    label: '工作：' + item.company,
    value: '公司名称：' + item.company + '\n职位：' + item.position + '\n工作内容：' + item.description,
  })),
  ...resume.value.customSections.flatMap(section => section.items.filter(item => item.title.trim()).map(item => ({
    label: section.title + '：' + item.title,
    value: '经历名称：' + item.title + '\n时间：' + item.date + '\n经历描述：' + item.description,
  }))),
]);
const selectedExperience = ref<string>();
watch(experienceOptions, options => {
  if (!options.some(option => option.value === selectedExperience.value)) selectedExperience.value = undefined;
});
const jd = inject<Ref<string>>("jd");
const resumeProject = inject<Ref<string>>("resumeProject");
const handleExperienceChange = (value: string) => {
  if (resumeProject) {
    resumeProject.value = value;
  }
};
const copyText = async (value: string | undefined) => {
  if (!value?.trim()) return;
  try { await navigator.clipboard.writeText(value); message.success('已复制'); }
  catch { message.warning('暂时无法复制，请选中文本后复制。'); }
};
</script>

<template>
  <div class="data-input">
    <div class="input-section">
      <div class="input-header"><CarryOutOutlined class="field-icon" /><label for="deep-jd">岗位 JD</label><span class="field-note">（岗位要求）</span>
        <button type="button" class="copy-button" aria-label="复制岗位要求" title="复制岗位要求" :disabled="!jd?.trim()" @click="copyText(jd)"><CopyOutlined /></button>
      </div>
      <a-textarea id="deep-jd" v-model:value="jd" :readonly="embedded" :placeholder="embedded ? '岗位要求在工作台中统一填写' : '请输入岗位 JD…'" class="custom-textarea" />
    </div>
    <!-- 选项框-用户可以选择一段经历来进行问答 -->
    <div class="select-section">
      <div class="input-header"><FolderOpenOutlined class="field-icon" /><label for="deep-experience-select">选择经历</label><span class="field-note">（选择一段经历并开始）</span></div>
      <a-select id="deep-experience-select" v-model:value="selectedExperience" placeholder="请选择经历" :options="experienceOptions" :not-found-content="'当前简历暂无经历，请在下方填写'"
        @change="handleExperienceChange" />
    </div>
    <div class="input-section" id="input-value">
      <div class="input-header"><FileTextOutlined class="field-icon" /><label for="deep-experience">经历</label><span class="field-note">（建议一次深挖一段经历）</span>
        <button type="button" class="copy-button" aria-label="复制经历" title="复制经历" :disabled="!resumeProject?.trim()" @click="copyText(resumeProject)"><CopyOutlined /></button>
      </div>
      <a-textarea id="deep-experience" v-model:value="resumeProject" placeholder="请输入项目 / 实习 / 工作经历…" class="custom-textarea" />
    </div>
  </div>
</template>

<style scoped src="./inputs.css"></style>
