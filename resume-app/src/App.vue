<script setup lang="ts">
import Header from "./components/Header/index.vue";
import ThemeSwitcher from './components/ThemeSwitcher/index.vue';
import { useResumeStore } from './store/useResumeStore';
import { useResumeMeta } from './store/useResumeMeta';
import { useSettingsStore } from './store/useSettingsStore';
import { onMounted, onBeforeMount, onBeforeUnmount, nextTick, watch } from 'vue';
import { useRoute } from 'vue-router';
import router from './router';
const route = useRoute();
const embedded = window.parent !== window;
const uiFontFamily = '"Microsoft YaHei", "Microsoft YaHei UI", "PingFang SC", "Segoe UI", sans-serif';
if (embedded) document.documentElement.classList.add('career-embedded');
watch(() => route.path, path => { if (embedded) window.parent.postMessage({type:'pm:resume-route',route:path},location.origin); }, {immediate:true});
const settingsStore = useSettingsStore();
let resumeRequests: Promise<void> = Promise.resolve();
function onResumeRequest(event: MessageEvent) {
  if (!embedded || event.origin !== location.origin || event.source !== window.parent) return;
  if (event.data?.type === 'pm:resume-command') {
    const {action, route: target, resumeId} = event.data;
    resumeRequests = resumeRequests.then(async () => {
      await useResumeStore().whenHydrated();
      if (resumeId !== useResumeMeta().currentId) return;
      if (action === 'route' && ['/', '/template', '/aiDeep'].includes(target)) { await router.push(target); return; }
      if (!['manage','pdf','word','export-json','import-json','sample','clear'].includes(action)) return;
      if (action !== 'manage') {await router.push('/'); await nextTick();}
      window.dispatchEvent(new CustomEvent('resume:command',{detail:action}));
    }).catch(() => {});
    return;
  }
  if (event.data?.type !== 'pm:resume-open') return;
  const { id, requestId } = event.data;
  (window as any).pmCareerJobId = typeof event.data.jobId === 'string' ? event.data.jobId : '';
  (window as any).pmCareerJd = typeof event.data.jd === 'string' ? event.data.jd : '';
  window.dispatchEvent(new Event('resume:career-context'));
  resumeRequests = resumeRequests.then(async () => {
    try {
      await useResumeStore().whenHydrated();
      const meta = useResumeMeta();
      await meta.refreshList();
      if (id) {
        if (typeof id !== 'string' || !meta.list.some(r => r.id === id)) throw new Error('已保存的简历不存在，请检查当前账号或刷新后重试');
        await meta.switchTo(id);
        await router.push('/');
        await nextTick();
        window.dispatchEvent(new Event('resume:focus-pending'));
      }
      window.parent.postMessage({ type: 'pm:resume-result', requestId }, location.origin);
    } catch (error) {
      window.parent.postMessage({ type: 'pm:resume-result', requestId, error: error instanceof Error ? error.message : '打开简历失败，请重试' }, location.origin);
    }
  });
}


onBeforeMount(() => {
  window.addEventListener('message', onResumeRequest);
});
onBeforeUnmount(() => {
  window.removeEventListener('message', onResumeRequest);
});

// 页面加载时初始化
onMounted(async () => {
  const resumeStore = useResumeStore();
  const resumeMeta = useResumeMeta();
  // 多简历启动：定位当前简历并装载数据（后端自动迁移旧单文件），再处理首访示例数据
  try {
    await resumeMeta.boot();
  } finally {
    resumeStore.markHydrated();
  }
  (window as any).pmFlushAccount = () => resumeStore.flushSync();
  if (window.parent !== window) window.parent.postMessage({ type: 'pm:resume-ready' }, location.origin);
  // New local accounts start with an empty resume; sample fill remains explicit.
  settingsStore.initTheme();
});
</script>

<template>
    <Header />
    <a-config-provider :theme="{
      token: {
        colorPrimary: embedded ? '#ffa42f' : settingsStore.theme,
        fontFamily: uiFontFamily,
      },
    }">
      <router-view v-slot="{ Component }">
        <keep-alive include="aiDeep">
          <component :is="Component" class="resume-route" />
        </keep-alive>
      </router-view>
    </a-config-provider>
    <ThemeSwitcher v-if="!embedded" />
</template>


<style scoped>
.logo {
  height: 6em;
  padding: 1.5em;
  will-change: filter;
  transition: filter 300ms;
}

.logo:hover {
  filter: drop-shadow(0 0 2em #646cffaa);
}

.logo.vue:hover {
  filter: drop-shadow(0 0 2em #42b883aa);
}
</style>
