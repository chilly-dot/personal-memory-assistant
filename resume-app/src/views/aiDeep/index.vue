<script setup lang="ts">
// import { ref } from 'vue';
import { ref, provide, onMounted, onUnmounted } from "vue";
import { useResumeStore } from '../../store';
import userInput from './components/userInput.vue';
import AIChat from './components/AIChat.vue';
import type { TourProps } from 'ant-design-vue';

//子组件之间通信 jd 以及 简历数据
const resumeProject = ref<string>("");
const jd = ref<string>((window as any).pmCareerJd || useResumeStore().career.jd || '');
const syncContext = () => { if (window.parent !== window) jd.value = (window as any).pmCareerJd || useResumeStore().career.jd || ''; };
onMounted(() => window.addEventListener('resume:career-context', syncContext));
onUnmounted(() => window.removeEventListener('resume:career-context', syncContext));

defineOptions({
  name: "aiDeep"  // keep-alive需要
});


provide("resumeProject", resumeProject);
provide("jd", jd);

//引导开始
const left = ref(null);
const right = ref(null);
const aiChatRef = ref<InstanceType<typeof AIChat> | null>(null);
const inputRef = ref<InstanceType<typeof userInput> | null>(null);
const tourOpen = ref(false);
const tourSteps: TourProps['steps'] = [
  {
    title: "输入信息",
    description: "第一步：在侧边输入需要梳理的真实经历。",
    target: () => right.value,
    placement: "left",
    nextButtonProps: { children: () => "下一步" },
  },
  {
    title: "选择方式",
    description: "第二步：选择“经历深挖”；模拟面试统一在求职工作台进行。",
    target: () => aiChatRef.value?.$el.querySelector("#ai-choose-content") as HTMLElement,
    placement: "bottom",
    prevButtonProps: { children: () => "上一步" },
    nextButtonProps: { children: () => "下一步" },
  },
  {
    title: "开始对话",
    description: "第三步：开始和AI对话",
    target: () => aiChatRef.value?.$el.querySelector("#ai-chat-content") as HTMLElement,
    placement: "top",
    prevButtonProps: { children: () => "上一步" },
    nextButtonProps: { children: () => "下一步" },
  },
  {
    title: "经历修改",
    description: "最后：“经历深挖”模式下，AI会自动修改您的经历帮您优化！您只需要给建议即可",
    target: () => inputRef.value?.$el.querySelector("#input-value") as HTMLElement,
    placement: "left",
    prevButtonProps: { children: () => "上一步" },
    nextButtonProps: { children: () => "关闭" },
  }
];
// 引导完成时回调关闭引导
const handleFinish = () => {
  tourOpen.value = false;
};

const beginTour = () => {
  tourOpen.value = true;
};
provide("beginTour", beginTour);
</script>

<template>
  <div class="main-box">
    <div class="left" ref="left">
      <AIChat ref="aiChatRef" />
    </div>
    <div class="right" ref="right">
      <userInput ref="inputRef" />
    </div>
  </div>

  <!-- 漫游式引导 -->
  <a-tour v-model:open="tourOpen" arrow="true" :steps="tourSteps" :mask="true" :prev-button-props="{ children: '上一步' }"
    :finish-button-props="{ children: '完成' }" @finish="handleFinish" @close="handleFinish" />
</template>

<style scoped>
.main-box {
  --deep-accent: #ff9829;
  --deep-muted: #85838c;
  font-family: 'Microsoft YaHei', 'PingFang SC', system-ui, sans-serif;
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(300px, 30%);
  gap: 16px;
  width: calc(100% - 64px);
  max-width: 1680px;
  height: calc(100vh - 120px);
  min-height: 570px;
  margin: 28px auto;
}
.left, .right {
  min-width: 0;
  min-height: 0;
  background: var(--bg-card-color);
  border: 1px solid var(--chat-border);
  border-radius: 20px;
  box-shadow: 0 6px 26px rgba(152, 106, 41, .055);
  overflow: hidden;
}
.left { padding: 24px 20px 14px; }
.right { padding: 24px 22px; }
@media (max-width: 1100px) {
  .main-box { width: calc(100% - 36px); grid-template-columns: minmax(0, 1fr) 280px; gap: 14px; margin: 20px auto; height: calc(100vh - 104px); }
  .left, .right { padding: 18px 16px; }
}
@media (max-height: 720px) {
  .main-box { min-height: 500px; margin-top: 18px; margin-bottom: 18px; height: calc(100vh - 100px); }
  .left, .right { padding-top: 18px; }
}
</style>
