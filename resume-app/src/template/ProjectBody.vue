<template>
  <div class="structured-project-body">
    <div v-for="block in projectBlocks(project).filter(b => b.visible && b.text.trim())" :key="block.key" class="project-subsection">
      <p v-if="block.key === 'intro' || block.key === 'stack'"><b>{{ block.label }}：</b>{{ block.text }}</p>
      <template v-else><h4>{{ block.label }}</h4><ul><li v-for="(line, i) in lines(block.text)" :key="i">{{ line }}</li></ul></template>
    </div>
  </div>
</template>
<script setup lang="ts">
import type { Project } from '../types/resume';
import { projectBlocks, lines } from '../utils/projectStructure';
defineProps<{ project: Project }>();
</script>
<style scoped>
.structured-project-body { font-size:14px; line-height:1.55; text-align:left; }
.project-subsection { margin-top:5px; }
.structured-project-body h4 { font-size:12px; font-weight:600; color:#555; margin:6px 0 2px; padding:0; break-after:avoid; }
.structured-project-body p { margin:0; }
.structured-project-body b { font-size:12px; font-weight:600; }
.structured-project-body ul { margin:0; padding-left:18px; list-style:disc; }
.structured-project-body li { margin:2px 0; padding-left:2px; break-inside:avoid; }
</style>
