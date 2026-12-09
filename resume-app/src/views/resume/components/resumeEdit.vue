<template>
  <div class="resume-edit">
    <a-alert
      v-if="!embedded"
      :message="resumeStore.projects.length ? '项目按栏目分别编辑；点击预览中的项目可以定位到编辑区。' : '按岗位展示相关经历；可在板块设置中调整学生工作、管理经历和技能内容。'"
      show-icon
      type="info"
      style="margin-bottom: 10px;"
    />
    <div
      v-for="module in orderedModules"
      :key="module.key"
      class="module-wrapper"
      :data-module="module.key"
      :class="{ 'is-drag-over': dragOverModule === module.key }"
      @dragenter.prevent="onModuleDragEnter(module.key)"
      @dragover.prevent="onModuleDragOver(module.key, $event)"
      @dragleave="onModuleDragLeave(module.key)"
      @drop="onModuleDrop(module.key, $event)"
    >
      <button
        class="module-drag-handle"
        type="button"
        draggable="true"
        :aria-label="`拖拽调整${module.label}模块顺序`"
        @dragstart="onModuleDragStart(module.key, $event)"
        @dragend="onModuleDragEnd"
      >
        <MenuOutlined />
      </button>
      <CustomExperience v-if="module.key.startsWith('custom:')" :section-id="module.key.slice(7)" />
      <component v-else :is="module.component" />
    </div>
    <details class="editor-settings"><summary>⚙ 板块与排版设置</summary><CareerPanel /><SectionManager /></details>
    <div
      v-show="draggingModule"
      class="module-drop-zone"
      @dragenter.prevent
      @dragover.prevent
      @drop="onDropToEnd"
    >
      <MenuOutlined />
      <span>拖拽到此处将模块放在最后</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import SectionManager from './SectionManager.vue';
import CustomExperience from './CustomExperience.vue';
import { sectionTitle, sectionVisible } from '../../../utils/referenceLayout';
import { computed, ref } from 'vue';
import type { Component } from 'vue';
import { MenuOutlined } from '@ant-design/icons-vue';
import { useResumeStore } from '../../../store';
import type { SectionKey } from '../../../types/resume';
import personalInfo from './personalInfo.vue';
import education from './education.vue';
import workExperience from './workExperience.vue';
import skill from './skill.vue';
import honor from './honor.vue';
import selfEvaluation from './selfEvaluation.vue';
import project from './ProjectEditor.vue';
import CareerPanel from './CareerPanel.vue';

type ModuleDefinition = {
  key: SectionKey;
  label: string;
  component: Component;
};

const moduleDefinitions: ModuleDefinition[] = [
  { key: 'personalInfo', label: '个人信息', component: personalInfo },
  { key: 'education', label: '教育经历', component: education },
  { key: 'projects', label: '项目经历', component: project },
  { key: 'workExperience', label: '工作经历', component: workExperience },
  { key: 'skills', label: '专业技能', component: skill },
  { key: 'honors', label: '荣誉奖项', component: honor },
  { key: 'summary', label: '自我评价', component: selfEvaluation }
];

const moduleMap = new Map<SectionKey, ModuleDefinition>(
  moduleDefinitions.map(definition => [definition.key, definition])
);

const resumeStore = useResumeStore();
const embedded = window.parent !== window;

const orderedModules = computed(() =>
  resumeStore.sectionOrder
    .filter(key => sectionVisible(resumeStore.$state, key))
    .map(key => moduleMap.get(key) || (key.startsWith('custom:') ? { key, label:sectionTitle(resumeStore.$state, key), component:CustomExperience } : undefined))
    .filter((module): module is ModuleDefinition => Boolean(module))
);

const draggingModule = ref<SectionKey | null>(null);
const dragOverModule = ref<SectionKey | null>(null);

const onModuleDragStart = (key: SectionKey, event: DragEvent) => {
  draggingModule.value = key;
  dragOverModule.value = null;
  event.dataTransfer?.setData('text/plain', key);
  event.dataTransfer && (event.dataTransfer.effectAllowed = 'move');
};

const onModuleDragEnd = () => {
  draggingModule.value = null;
  dragOverModule.value = null;
};

const onModuleDragEnter = (key: SectionKey) => {
  if (!draggingModule.value || draggingModule.value === key) return;
  dragOverModule.value = key;
};

const onModuleDragLeave = (key: SectionKey) => {
  if (dragOverModule.value === key) {
    dragOverModule.value = null;
  }
};

const onModuleDragOver = (key: SectionKey, event: DragEvent) => {
  if (!draggingModule.value) return;
  event.dataTransfer && (event.dataTransfer.dropEffect = 'move');
  if (dragOverModule.value !== key && draggingModule.value !== key) {
    dragOverModule.value = key;
  }
};

const onModuleDrop = (key: SectionKey, event: DragEvent) => {
  event.preventDefault();
  if (!draggingModule.value) return;
  const currentTarget = event.currentTarget as HTMLElement | null;
  let placement: 'before' | 'after' = 'before';
  if (currentTarget) {
    const rect = currentTarget.getBoundingClientRect();
    if (event.clientY - rect.top > rect.height / 2) {
      placement = 'after';
    }
  }
  resumeStore.moveSection(draggingModule.value, key, placement);
  draggingModule.value = null;
  dragOverModule.value = null;
};

const onDropToEnd = (event: DragEvent) => {
  event.preventDefault();
  if (!draggingModule.value) return;
  const nextOrder = resumeStore.sectionOrder.filter(item => item !== draggingModule.value);
  nextOrder.push(draggingModule.value);
  resumeStore.setSectionOrder(nextOrder);
  draggingModule.value = null;
  dragOverModule.value = null;
};
</script>

<style scoped>
.resume-edit {
  padding: 12px;
  overflow-y: auto;
  /* 滚动条细 */
  scrollbar-width: thin;
}

.module-wrapper {
  position: relative;
  padding-left: 20px;
  margin-bottom: 8px;
  border-radius: 10px;
}

.module-wrapper.is-drag-over {
  outline: 2px dashed #1677ff;
}

.module-drag-handle {
  position: absolute;
  left: 0;
  top: 10px;
  width: 18px;
  height: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: grab;
  border: none;
  background: transparent;
  color: #b7b0a7;
  padding: 0;
}

.module-drag-handle:active {
  cursor: grabbing;
}

.module-drop-zone {
  margin-top: 12px;
  padding: 12px;
  border: 1px dashed #c0c4cc;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: #8c8c8c;
  font-size: 12px;
  background: #f7f7f7;
}

.module-drop-zone svg {
  font-size: 16px;
}
</style>
