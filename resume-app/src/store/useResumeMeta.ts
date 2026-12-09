import { accountStorage } from '../accountContext';
// 简历元数据 store：多简历列表 / 当前简历切换 / 新建·重命名·删除。
// 数据本体仍由 useResumeStore 持有；本 store 负责「哪份简历」与增删改名。
import { defineStore } from 'pinia';
import { ref, computed } from 'vue';
import { message } from 'ant-design-vue';
import { useResumeStore } from './useResumeStore';
import { getCurrentResumeId, setCurrentResumeId, initCurrentResumeId } from './currentResume';

export interface ResumeMeta {
  id: string;
  name: string;
  updated_at: number;
}

export const useResumeMeta = defineStore('resumeMeta', () => {
  const list = ref<ResumeMeta[]>([]);
  const currentId = ref('');
  let switching: Promise<void> = Promise.resolve();
  const currentName = computed(() =>
    list.value.find(x => x.id === currentId.value)?.name || '我的简历');

  async function refreshList() {
    try {
      const r = await fetch('/api/resume/list');
      const j = await r.json();
      if (!r.ok || !Array.isArray(j?.resumes)) throw new Error('获取简历列表失败，请重试');
      list.value = j?.resumes || [];
    } catch (e) {
      console.warn('获取简历列表失败:', e);
      throw e;
    }
  }

  // 启动：取列表（后端自动迁移旧单文件）→ 定位当前简历 → 装载数据
  async function boot() {
    initCurrentResumeId();
    await refreshList();
    if (!list.value.length) {
      // 全新安装：后端 /data 会自建空简历，这里直接走 GET
      await fetch('/api/resume/data');
      await refreshList();
    }
    let id = getCurrentResumeId();
    if (!id || !list.value.some(x => x.id === id)) {
      id = list.value[0]?.id || '';
    }
    setCurrentResumeId(id);
    currentId.value = id;

    try {
      const r = await fetch(`/api/resume/data?id=${encodeURIComponent(id)}`);
      const j = await r.json();
      const resumeStore = useResumeStore();
      // 后端是空简历但浏览器 localStorage 有旧缓存时，把缓存推上去（只发生一次）
      if (j?.data && !Object.keys(j.data).length && accountStorage.getItem('resumeData')) {
        try {
          const local = JSON.parse(accountStorage.getItem('resumeData') || 'null');
          if (local && typeof local === 'object' && Array.isArray(local.sectionOrder)) {
            await fetch('/api/resume/data', {
              method: 'PUT',
              headers: { 'content-type': 'application/json' },
              body: JSON.stringify({ id, data: local }),
            });
            await resumeStore.applyFetchedState(local);
            await refreshList();
            return;
          }
        } catch { /* 缓存损坏就按空简历走 */ }
      }
      await resumeStore.applyFetchedState(j?.data || {});
    } catch (e) {
      console.warn('装载当前简历失败，先用本地缓存:', e);
    }
  }

  // 切换：先把当前简历立即同步，再装载目标简历
  async function loadTarget(id: string) {
    if (!id || id === getCurrentResumeId()) return;
    const resumeStore = useResumeStore();
    try {
      const r = await fetch(`/api/resume/data?id=${encodeURIComponent(id)}`);
      const j = await r.json();
      if (!r.ok || j?.id !== id || !j.data || typeof j.data !== 'object' || Array.isArray(j.data)) throw new Error('目标简历不存在或无法读取，请刷新简历列表');
      await resumeStore.flushSync();
      setCurrentResumeId(id);
      currentId.value = id;
      await resumeStore.applyFetchedState(j.data);
      message.success(`已切换到「${list.value.find(x => x.id === id)?.name || '简历'}」`);
    } catch (e) {
      console.error('切换简历失败:', e);
      message.error('切换简历失败，请稍后重试');
      throw e;
    }
  }

  function switchTo(id: string) {
    const operation = switching.then(() => loadTarget(id));
    switching = operation.catch(() => {});
    return operation;
  }

  async function createResume(name: string) {
    const r = await fetch('/api/resume/create', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ name }),
    });
    const j = await r.json();
    if (!r.ok || !j?.id) throw new Error(j?.detail || '创建失败');
    await refreshList();
    await switchTo(j.id);
  }

  async function renameResume(id: string, name: string) {
    const r = await fetch('/api/resume/rename', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ id, name }),
    });
    if (!r.ok) throw new Error('重命名失败');
    await refreshList();
  }

  async function removeResume(id: string) {
    const r = await fetch(`/api/resume/resumes/${encodeURIComponent(id)}`, { method: 'DELETE' });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      throw new Error(j?.detail || '删除失败');
    }
    await refreshList();
    if (getCurrentResumeId() === id) {
      const next = list.value[0]?.id || '';
      setCurrentResumeId('');
      if (next) await switchTo(next);
    }
  }

  return { list, currentId, currentName, refreshList, boot, switchTo, createResume, renameResume, removeResume };
});
