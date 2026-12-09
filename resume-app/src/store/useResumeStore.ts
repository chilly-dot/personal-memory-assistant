import { accountStorage } from '../accountContext';
// src/store/useResumeStore.ts
import { defineStore } from 'pinia';
import { resumeTemplate } from '../data/resumeDataTemplate.ts';
import { normalizeSectionOrder } from '../constants/sectionOrder';
import { message } from 'ant-design-vue';
import { normalizeProject, mergePendingProject } from '../utils/projectStructure';
import { normalizeReferenceProject } from '../utils/referenceLayout';
import { restoreSavedProjects } from '../utils/savedProjects';
// 定义类型
import type {
  Education, Honor, PersonalInfo,
  Project, ResumeState, Skill,
  WorkExperience, ResumeSetting, SectionKey
} from '../types/resume';

// ── 后端同步：简历数据保存到主应用数据目录（data/resumes/<id>.json，多简历），纳入备份/恢复 ──
import { getCurrentResumeId } from './currentResume';

let syncTimer: ReturnType<typeof setTimeout> | null = null;
let hydrating = true; // 后端数据装载完成前不回写，避免覆盖已保存的简历
// 模块加载即创建，启动装载完成时 resolve；组件可等待它避免首访判断的时序竞态
let hydrateResolve: () => void = () => {};
const hydratePromise: Promise<void> = new Promise((res) => { hydrateResolve = res; });
function saveStatus(id: string, status: 'pending'|'saved'|'error') {
  if (window.parent !== window) window.parent.postMessage({type:'pm:resume-save-status',resumeId:id,status},location.origin);
}

function normalizeResume(data: any): ResumeState {
  const defaults = JSON.parse(JSON.stringify(resumeTemplate));
  if (data && Object.keys(data).length && data.resumeSetting?.currentTemplate !== 'pro-reference') defaults.resumeSetting.singleAccent = '#1F4E79';
  if (data && Object.keys(data).length && !data.resumeSetting?.currentTemplate) defaults.resumeSetting.currentTemplate = 'pro-standard';
  if (data && Object.keys(data).length && !data.career?.pageMode) defaults.career.pageMode = 'multi';
  const merged = { ...defaults, ...data,
    personalInfo: { ...defaults.personalInfo, ...data?.personalInfo },
    resumeSetting: { ...defaults.resumeSetting, ...data?.resumeSetting },
    career: { ...defaults.career, ...data?.career },
  };
  if (!['ai-app', 'algorithm'].includes(merged.career.direction)) merged.career.direction = 'ai-app';
  merged.career.jd = String(merged.career.jd || '');
  merged.career.pageMode = merged.career.pageMode === 'multi' ? 'multi' : 'single';
  for (const key of ['education', 'workExperience', 'skills', 'projects', 'honors']) {
    if (!Array.isArray(merged[key])) merged[key] = [];
  }
  merged.projects = restoreSavedProjects(merged);
  // Consume the legacy draft buffer once so deletion cannot resurrect a project.
  delete merged.pendingProjects;
  if (merged.resumeSetting.currentTemplate === 'pro-reference') merged.projects = merged.projects.map(normalizeReferenceProject);
  const seen = new Set<string>();
  merged.customSections = (Array.isArray(merged.customSections) ? merged.customSections : []).filter((s: any) => s && /^[A-Za-z0-9_-]{1,64}$/.test(s.id) && !seen.has(s.id) && Boolean(seen.add(s.id)))
    .map((s: any) => ({ ...s, title:String(s.title || '补充经历').slice(0,40), visible:s.visible !== false,
      items:(Array.isArray(s.items) ? s.items : []).filter((i: any) => i && typeof i === 'object').map((i: any) => ({title:String(i.title || ''),date:String(i.date || ''),description:String(i.description || '')})) }));
  merged.sectionConfig = merged.sectionConfig && typeof merged.sectionConfig === 'object' && !Array.isArray(merged.sectionConfig) ? merged.sectionConfig : {};
  merged.sectionOrder = normalizeSectionOrder(merged.sectionOrder, merged.customSections);
  return merged;
}

function scheduleBackendSync(state: ResumeState) {
  if (syncTimer) clearTimeout(syncTimer);
  const id = getCurrentResumeId();
  const data = JSON.parse(JSON.stringify(state));
  if (id) saveStatus(id,'pending');
  syncTimer = setTimeout(async () => {
    syncTimer = null;
    if (!id) return;
    try {
      const response = await fetch('/api/resume/data', {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ id, data }),
      });
      if (!response.ok) throw new Error('简历数据保存失败');
      saveStatus(id,'saved');
    } catch (e) {
      saveStatus(id,'error');
      console.warn('简历数据同步到后端失败（本地 localStorage 仍可用）:', e);
    }
  }, 800);
}

export const useResumeStore = defineStore('resume', {
  state: (): ResumeState => {
    // 从 localStorage 获取保存的数据
    const savedResumeData = accountStorage.getItem('resumeData');
    const savedCurrentId = accountStorage.getItem('currentId');
    const isFirstVisit = accountStorage.getItem('isFirstVisit') === null; // 检查是否首次访问
    const currentId = savedCurrentId && !isNaN(Number(savedCurrentId))
      ? Number(savedCurrentId)
      : 1;
    //  此处首先用模板数据初始化，然后再从 localStorage 中读取数据
    // 这样做的好处是，程序更新后，新增的字段会自动添加到模板中
    let resumeData = JSON.parse(JSON.stringify(resumeTemplate));
    // 如果本地有保存过的数据，则合并覆盖模板数据
    if (savedResumeData) {
      try {
        const parsed = JSON.parse(savedResumeData);
        resumeData = { ...resumeData, ...parsed };
      } catch (e) {
        console.error('解析 localStorage 失败:', e);
      }
    }
    resumeData = normalizeResume(resumeData);
    // 如果是首次访问，标记并自动填充数据
    if (isFirstVisit) {
      accountStorage.setItem('isFirstVisit', 'false');
    }

    return {
      ...resumeData,
      sectionOrder: normalizeSectionOrder(resumeData.sectionOrder, resumeData.customSections),
      currentId,
      isFirstVisit, // 添加到state中
    };
  },
  actions: {
    // 初始化时检查最大 id，后面新增的时候，id是递增的
    initializeCurrentId() {
      const allIds = [
        ...this.education.map(item => item.id),
        ...this.workExperience.map(item => item.id),
        ...this.skills.map(item => item.id),
        ...this.projects.map(item => item.id),
        ...this.honors.map(item => item.id)
      ];
      this.currentId = allIds.length > 0 ? Math.max(...allIds) + 1 : 1;
      accountStorage.setItem('currentId', JSON.stringify(this.currentId));
    },
    // 导出数据
    exportData() {
      const dataStr = JSON.stringify(this.$state, null, 2); // 格式化 JSON 
      const blob = new Blob([dataStr], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "resume_data.json";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    },
    // 导入数据
    importData(file: File) {
      const reader = new FileReader();
      reader.onload = (event) => {
        try {
          const jsonData = JSON.parse(event.target?.result as string);
          this.$state = normalizeResume(jsonData);
          this.initializeCurrentId();
          this.saveToLocalStorage(); // 保存到 localStorage
          message.success('数据导入成功！');
        } catch (error) {
          message.error('数据解析失败，请检查文件格式！');
        }
      };
      reader.readAsText(file);
    },
    // 清空
    clearData() {
      // 重置数据
      Object.assign(this.$state, JSON.parse(JSON.stringify(resumeTemplate))); // 彻底重置数据
      this.currentId = 1; // 重置 ID 计数
      this.saveToLocalStorage(); // 更新 localStorage
      message.success('数据已清空');
    },
    // 自动填充数据
    async autoFillData() {
      try {
        const response = await fetch(`${import.meta.env.BASE_URL}resumeData.json`);
        const data = await response.json();
        this.$state = normalizeResume({ ...data, isFirstVisit: false });
        this.initializeCurrentId();
        this.saveToLocalStorage();
        message.success('数据已自动填充');
      } catch (error) {
        message.error('加载数据失败');
      }
    },
    // 装载后端返回的简历数据（启动 / 切换简历时由 meta store 调用）
    async applyFetchedState(data: unknown) {
      hydrating = true;
      try {
        const merged = normalizeResume(data);
        merged.sectionOrder = normalizeSectionOrder(merged.sectionOrder, merged.customSections);
        merged.isFirstVisit = false;
        this.$state = merged;
        this.initializeCurrentId();
        accountStorage.setItem('resumeData', JSON.stringify(this.$state));
        accountStorage.setItem('currentId', JSON.stringify(this.currentId));
      } finally {
        hydrating = false;
      }
    },
    // 立即把当前状态同步到后端（切换简历前调用，避免 800ms 防抖丢数据）
    async flushSync() {
      if (syncTimer) { clearTimeout(syncTimer); syncTimer = null; }
      // 无有效当前 id（如刚删除当前简历）时绝不回写，否则会覆盖到别的简历
      if (hydrating || !getCurrentResumeId()) return;
      const id = getCurrentResumeId();
      saveStatus(id,'pending');
      try {
        const response = await fetch('/api/resume/data', {
          method: 'PUT',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ id: getCurrentResumeId(), data: JSON.parse(JSON.stringify(this.$state)) }),
        });
        if (!response.ok) throw new Error('简历保存失败，请稍后再切换账号');
        saveStatus(id,'saved');
      } catch (e) {
        saveStatus(id,'error');
        console.warn('切换前同步当前简历失败:', e);
        throw e;
      }
    },
    // 启动装载完成（由 meta store 调用）：打开回写闸门并放行首访判断
    markHydrated() {
      scheduleBackendSync(this.$state);
      hydrateResolve();
    },
    // 供组件等待后端数据水合完成（避免首访判断的时序竞态）
    whenHydrated(): Promise<void> {
      return hydratePromise;
    },
    // 保存到 localStorage（并防抖同步到后端）
    saveToLocalStorage() {
      accountStorage.setItem('resumeData', JSON.stringify(this.$state));
      accountStorage.setItem('currentId', JSON.stringify(this.currentId));
      if (!hydrating) scheduleBackendSync(this.$state);
    },
    // 从主应用记忆库生成简历初稿
    async applyMemoryDraftFromApi() {
      window.dispatchEvent(new Event('resume:role-plan'));
    },
    // 把初稿并入当前简历：个人信息只填空字段，板块条目同标题跳过、其余追加
    applyMemoryDraft(draft: Record<string, any>) {
      const pi = draft.personalInfo || {};
      const cur = { ...this.personalInfo } as Record<string, string>;
      for (const [k, v] of Object.entries(pi)) {
        const val = (v ?? '').toString().trim();
        if (val && !(cur[k] || '').toString().trim()) cur[k] = val;
      }
      this.personalInfo = cur as unknown as PersonalInfo;

      const pushAll = (list: Array<Record<string, any>>, incoming: Array<Record<string, any>>, titleKey: string) => {
        let added = 0;
        for (const raw of incoming || []) {
          const title = String(raw?.[titleKey] ?? '').trim();
          if (title && list.some(it => String(it[titleKey] ?? '').trim() === title)) continue;
          list.push({ ...raw, id: this.currentId++ });
          added++;
        }
        return added;
      };
        let replenished = 0;
        const incomingProjects = [...(draft.projects || []), ...(draft.pendingProjects || []).map((p: any) => ({ ...p, included: false }))];
        const newProjects = incomingProjects.filter(raw => {
          const existing = this.projects.find(p => p.projectName.trim() && p.projectName.trim() === String(raw.projectName || '').trim());
          if (!existing) return true;
          if (mergePendingProject(existing, raw)) replenished++;
          return false;
        });
        const added = {
        education: pushAll(this.education as any, draft.education || [], 'school'),
        work: pushAll(this.workExperience as any, draft.workExperience || [], 'company'),
        skills: pushAll(this.skills as any, draft.skills || [], 'skillName'),
          projects: pushAll(this.projects as any, newProjects, 'projectName'),
        honors: pushAll(this.honors as any, draft.honors || [], 'honorName'),
      };
      this.projects = this.projects.map(normalizeProject);
      if (this.resumeSetting.currentTemplate === 'pro-reference') this.projects = this.projects.map(normalizeReferenceProject);
      if (!this.summary?.trim() && draft.summary) this.summary = draft.summary;

      this.initializeCurrentId();
      this.saveToLocalStorage();
      const parts = Object.entries(added).filter(([, n]) => n > 0)
        .map(([k, n]) => ({ education: '教育', work: '工作', skills: '技能', projects: '项目', honors: '荣誉' } as Record<string, string>)[k] + ` ${n}`);
      if (parts.length) message.success(`已并入记忆库初稿：${parts.join(' · ')}`);
        else if (!replenished) message.info('记忆库内容已在当前简历里，没有新增条目');
        if (replenished) message.success(`已补充 ${replenished} 个同名项目的缺失栏目，请核对后勾选纳入简历`);
        if (draft.pendingProjects?.length) message.warning(`${draft.pendingProjects.length} 个项目细节不足，已保留在待补充项目中，未纳入简历`);
    },

    setSectionOrder(order: SectionKey[]) {
      this.sectionOrder = normalizeSectionOrder(order, this.customSections);
      this.saveToLocalStorage();
    },

    moveSection(source: SectionKey, target: SectionKey, placement: 'before' | 'after' = 'before') {
      if (source === target) return;
      const order = [...this.sectionOrder];
      const fromIndex = order.indexOf(source);
      const targetIndex = order.indexOf(target);
      if (fromIndex === -1 || targetIndex === -1) return;
      const [item] = order.splice(fromIndex, 1);
      let insertIndex = targetIndex;
      if (fromIndex < targetIndex) {
        insertIndex = targetIndex - 1;
      }
      if (placement === 'after') {
        insertIndex += 1;
      }
      if (insertIndex < 0) insertIndex = 0;
      if (insertIndex > order.length) insertIndex = order.length;
      order.splice(insertIndex, 0, item);
      this.sectionOrder = normalizeSectionOrder(order, this.customSections);
      this.saveToLocalStorage();
    },

    // 通用新增方法
    addItem<T extends { id: number }>(list: T[], newItem: Omit<T, 'id'>) {
      const newEntry = { ...newItem, id: this.currentId++ } as T;
      list.push(newEntry);
      this.saveToLocalStorage();
    },
    // 简历设置内容
    updateResumeSetting(updatedSetting: Partial<ResumeSetting>) {
      this.resumeSetting = { ...this.resumeSetting, ...updatedSetting };
      if (updatedSetting.currentTemplate === 'pro-reference') this.projects = this.projects.map(normalizeReferenceProject);
      this.saveToLocalStorage();
    },

    // 通用删除方法
    deleteItem<T extends { id: number }>(list: T[], id: number) {
      const index = list.findIndex(item => item.id === id);
      if (index !== -1) {
        list.splice(index, 1);
        this.saveToLocalStorage();
      }
    },

    // 通用更新方法
    updateItem<T extends { id: number }>(list: T[], updatedItem: T) {
      const index = list.findIndex(item => item.id === updatedItem.id);
      if (index !== -1) {
        list[index] = updatedItem;
        this.saveToLocalStorage();
      }
    },

    // 更新个人信息
    updatePersonalInfo(updatedInfo: Partial<PersonalInfo>) {
      this.personalInfo = { ...this.personalInfo, ...updatedInfo };
      this.saveToLocalStorage();
    },

    // 更新自我评价
    updateSummary(updatedSummary: string) {
      this.summary = updatedSummary;
      this.saveToLocalStorage();
    },

    // 新增教育经历
    addEducation(newItem: Omit<Education, 'id'>) {
      this.addItem(this.education, newItem);
    },

    // 删除教育经历
    deleteEducation(id: number) {
      this.deleteItem(this.education, id);
    },

    // 更新教育经历
    updateEducation(updatedItem: Education) {
      this.updateItem(this.education, updatedItem);
    },

    // 新增工作经验
    addWorkExperience(newItem: Omit<WorkExperience, 'id'>) {
      this.addItem(this.workExperience, newItem);
    },

    // 删除工作经验
    deleteWorkExperience(id: number) {
      this.deleteItem(this.workExperience, id);
    },

    // 更新工作经验
    updateWorkExperience(updatedItem: WorkExperience) {
      this.updateItem(this.workExperience, updatedItem);
    },

    // 新增技能
    addSkill(newItem: Omit<Skill, 'id'>) {
      this.addItem(this.skills, newItem);
    },

    // 删除技能
    deleteSkill(id: number) {
      this.deleteItem(this.skills, id);
    },

    // 更新技能
    updateSkill(updatedItem: Skill) {
      this.updateItem(this.skills, updatedItem);
    },

    // 新增项目经验
    addProject(newItem: Omit<Project, 'id'>) {
      const project = normalizeProject({ ...newItem, id: 0 });
      this.addItem(this.projects, this.resumeSetting.currentTemplate === 'pro-reference' ? normalizeReferenceProject(project) : project);
    },

    // 删除项目经验
    deleteProject(id: number) {
      this.deleteItem(this.projects, id);
    },

    // 更新项目经验
    updateProject(updatedItem: Project) {
      this.updateItem(this.projects, updatedItem);
    },

    // 新增荣誉奖项
    addHonor(newItem: Omit<Honor, 'id'>) {
      this.addItem(this.honors, newItem);
    },

    // 删除荣誉奖项
    deleteHonor(id: number) {
      this.deleteItem(this.honors, id);
    },

    // 更新荣誉奖项
    updateHonor(updatedItem: Honor) {
      this.updateItem(this.honors, updatedItem);
    },

    loadFromLocalStorage() {
      const stored = accountStorage.getItem('resumeStore');
      if (stored) {
        this.$state = JSON.parse(stored);
      }
    },

    // 初始化检查
    async initCheck() {
      if (this.isFirstVisit) {
        // 仅当当前简历确实为空时才填充示例数据，
        // 避免新浏览器打开老数据（或刚迁移的简历）被示例内容覆盖
        const empty = !this.personalInfo.name?.trim()
          && !this.education.length && !this.projects.length
          && !this.workExperience.length && !this.skills.length
          && !this.honors.length && !(this.summary || '').trim();
        if (empty) {
          await this.autoFillData();
        } else {
          console.info('当前简历已有内容，跳过首访示例填充');
        }
      }
    }
  }
});


