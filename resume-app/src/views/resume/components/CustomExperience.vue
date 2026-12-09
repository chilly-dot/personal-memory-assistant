<template>
  <a-collapse v-if="section" class="custom-experience-collapse" :default-active-key="['content']">
    <a-collapse-panel key="content" :header="sectionTitle(store.$state, `custom:${section.id}`)">
      <div v-for="(item, index) in section.items" :key="index" class="experience-item">
        <label>经历名称<a-input v-model:value="item.title" :maxlength="300" /></label>
        <label>时间<a-input v-model:value="item.date" :maxlength="100" placeholder="填写真实经历时间（可选）" /></label>
        <label>真实工作与成果<a-textarea v-model:value="item.description" :auto-size="{ minRows: 3, maxRows: 10 }" placeholder="填写实际承担的工作，不要求技术项目指标" /></label>
        <a-button size="small" danger @click="section.items.splice(index, 1)">删除此经历</a-button>
      </div>
      <a-button @click="section.items.push({ title: '', date: '', description: '' })">添加相关经历</a-button>
    </a-collapse-panel>
  </a-collapse>
</template>
<script setup lang="ts">
import { computed } from 'vue';
import { useResumeStore } from '../../../store';
import { sectionTitle } from '../../../utils/referenceLayout';
const props = defineProps<{ sectionId: string }>();
const store = useResumeStore();
const section = computed(() => store.customSections.find(item => item.id === props.sectionId));
</script>
<style scoped>
.experience-item { padding:12px; border:1px solid #eee5d7; border-radius:8px; margin-bottom:12px; }
.experience-item label { display:block; margin-bottom:10px; font-weight:600; }
.experience-item :deep(input), .experience-item :deep(textarea) { margin-top:5px; font-weight:400; }
</style>
