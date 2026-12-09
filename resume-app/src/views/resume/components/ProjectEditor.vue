<template>
  <section class="project-editor">
    <div class="project-section-heading"><button class="project-section-toggle" type="button" :aria-expanded="sectionOpen" aria-controls="project-section-body" @click="sectionOpen = !sectionOpen"><span class="section-icon">▣</span><b>项目经历</b><small>展示个人贡献、技术难题与成果</small><span class="section-caret">{{ sectionOpen ? '⌃' : '⌄' }}</span></button><a-button v-if="embedded" class="project-add" size="small" @click="add">＋ 添加项目经历</a-button></div>
    <div id="project-section-body" v-show="sectionOpen" class="project-section-body">
    <div v-if="!embedded" class="editor-heading"><p>按栏目分别编辑，预览实时更新。</p><a-button type="primary" size="small" @click="add">＋ 添加项目</a-button></div>
    <div v-if="pending.length" class="pending-projects">
      <div class="pending-heading"><b>待补充项目 · {{ pending.length }}</b><span>已展开 {{ pending.filter(p => editingPending.has(p.id)).length }} 项</span></div>
      <p>勾选下方项目补齐细节；合格后可纳入简历。</p>
      <div v-for="p in visiblePending" :key="p.id" class="pending-row" :class="{ selected: editingPending.has(p.id) }">
        <a-checkbox :checked="editingPending.has(p.id)" :aria-label="`展开编辑${p.projectName || '未命名项目'}`" @update:checked="(value: boolean) => togglePending(p.id, value)" />
        <button type="button" class="pending-summary" @click="focus(p.id)"><b>{{ p.projectName || '未命名项目' }}</b><small>{{ pendingIntro(p) }}</small></button>
        <div class="pending-tags"><span v-for="item in projectMissing(p).slice(0, 2)" :key="item" :title="item">{{ missingBadge(item) }}</span><small>{{ p.startDate }}{{ p.endDate ? ' – ' + p.endDate : '' }}</small></div>
      </div>
      <button v-if="pending.length > 3" class="pending-expand" type="button" :aria-expanded="pendingExpanded" @click="pendingExpanded = !pendingExpanded">{{ pendingExpanded ? '收起列表' : `展开更多（共 ${pending.length} 个）` }} {{ pendingExpanded ? '⌃' : '⌄' }}</button>
    </div>
    <article v-for="(project, index) in editableProjects" :id="`project-editor-${project.id}`" :key="project.id" class="project-card" :class="{ excluded: project.included === false }" @focusin="editingPending.add(project.id)" @dragover.prevent @drop.prevent="drop(project.id, $event)">
      <header class="project-card-heading"><button class="drag-grip" draggable="true" @dragstart.stop="dragId = project.id" @dragend="dragId = null" aria-label="拖动调整项目顺序">⠿</button><b>{{ project.projectName || `项目 ${index + 1}` }}</b>
        <a-checkbox v-model:checked="project.included" :disabled="!projectReady(project)">纳入简历</a-checkbox>
        <a-popconfirm title="删除这个项目？" @confirm="store.deleteProject(project.id)"><a-button type="text" danger size="small">删除</a-button></a-popconfirm>
      </header>
      <div class="project-metadata">
        <label>项目名称<a-input v-model:value="project.projectName" placeholder="简洁、具体的项目名称" /></label>
        <label>个人角色<a-input v-model:value="project.role" placeholder="如：独立开发 / 负责检索模块" /></label>
        <label>开始时间<a-input v-model:value="project.startDate" placeholder="2025-04" /></label>
        <label>结束时间<a-input v-model:value="project.endDate" placeholder="2025-07 / 至今" /></label>
      </div>
      <div class="structure-actions"><a-button :loading="busyId === project.id" :disabled="busyId !== null" @click="suggest(project)">AI 整理项目结构</a-button><span>按当前岗位方向生成建议，原文保留用于核对</span></div>
      <div v-for="(block, blockIndex) in project.blocks" :key="block.key" class="block-editor" :class="{ hidden: !block.visible }">
        <div class="block-toolbar"><a-input v-model:value="block.label" class="block-label" :aria-label="`${BLOCK_LABELS[block.key]}栏目名称`" />
          <a-checkbox v-model:checked="block.visible">展示</a-checkbox><a-checkbox v-model:checked="block.locked">锁定</a-checkbox>
          <button :disabled="blockIndex === 0" @click="moveBlock(project, blockIndex, -1)" :aria-label="`上移${block.label}`">↑</button><button :disabled="blockIndex === (project.blocks?.length || 0) - 1" @click="moveBlock(project, blockIndex, 1)" :aria-label="`下移${block.label}`">↓</button>
          <a-button type="link" size="small" :disabled="block.locked || busyId !== null" @click="suggest(project, block.key)">单项改写</a-button>
        </div>
        <a-textarea v-model:value="block.text" @change="block.evidence = []; project.missing = []" :disabled="block.locked" :aria-label="`${project.projectName || '项目'}-${BLOCK_LABELS[block.key]}`" :auto-size="{ minRows: block.key === 'intro' || block.key === 'stack' ? 1 : 2, maxRows: 9 }" :placeholder="placeholders[block.key]" />
        <span v-if="block.evidence?.length" class="evidence-note">来源依据：{{ block.evidence.join('；') }}</span>
      </div>
      <div class="project-notes" v-if="projectIssues(project).length"><span v-for="issue in projectIssues(project)" :key="issue">{{ issue }}</span></div>
      <details v-if="embedded" class="project-advanced-controls"><summary>栏目显示、锁定与 AI 改写</summary><div v-for="(block, blockIndex) in project.blocks" :key="block.key" class="block-toolbar"><b>{{ block.label }}</b><a-checkbox v-model:checked="block.visible">展示</a-checkbox><a-checkbox v-model:checked="block.locked">锁定</a-checkbox><button :disabled="blockIndex===0" @click="moveBlock(project,blockIndex,-1)">↑</button><button :disabled="blockIndex===(project.blocks?.length||0)-1" @click="moveBlock(project,blockIndex,1)">↓</button><a-button type="link" size="small" :disabled="block.locked || busyId!==null" @click="suggest(project,block.key)">单项改写</a-button></div></details>
      <details class="source-details"><summary>查看原始材料与来源</summary><p v-if="project.originalDescription">{{ project.originalDescription }}</p><div v-for="source in project.sources" :key="source.id"><b>{{ source.title }}</b><p>{{ source.text }}</p></div><span v-if="!project.originalDescription && !project.sources?.length">暂无原始材料，可直接填写项目内容。</span></details>
    </article>
    <p v-if="!store.projects.length" class="project-empty">添加项目，或从记忆库生成初稿，开始梳理你的技术优势。</p>
    </div>
    <a-modal v-model:open="suggestionOpen" title="核对 AI 建议" :width="920" :footer="null" @cancel="discard">
      <p class="suggestion-note">{{ result?.note }}；逐项核对后采用，锁定的栏目保持原值。</p>
      <p v-if="result?.warnings?.length" class="suggestion-note">{{ result.warnings.join('；') }}</p>
      <div v-for="candidate in candidates" :key="candidate.key" class="suggestion-row">
        <div class="suggestion-title"><b>{{ candidate.label }}</b><a-button size="small" :disabled="candidate.accepted || originalBlock(candidate.key)?.locked" @click="adopt(candidate)">{{ candidate.accepted ? '已采用' : originalBlock(candidate.key)?.locked ? '已锁定' : '采用这一项' }}</a-button></div>
        <div class="suggestion-columns"><div><small>当前内容</small><p>{{ originalBlock(candidate.key)?.text || '未填写' }}</p></div><div><small>建议内容</small><p>{{ candidate.text || '材料不足，建议补充后填写' }}</p><small v-if="candidate.evidence?.length">依据：{{ candidate.evidence.join('；') }}</small></div></div>
      </div>
      <p v-if="result?.missing?.length">待补充：{{ result.missing.join('；') }}</p>
      <a-button v-if="result?.role && result.role !== target?.role" @click="adoptRole">采用角色建议：{{ result.role }}</a-button>
      <div class="suggestion-footer"><a-button @click="discard">关闭</a-button><a-button type="primary" @click="adoptAll">采用未锁定的建议</a-button></div>
    </a-modal>
  </section>
</template>
<script setup lang="ts">
import { computed, ref, watch, onMounted, onBeforeUnmount, nextTick } from 'vue';
import { message } from 'ant-design-vue';
import { useResumeStore } from '../../../store';
import { useResumeMeta } from '../../../store/useResumeMeta';
import { getCurrentResumeId } from '../../../store/currentResume';
import type { Project, ProjectBlock, ProjectBlockKey } from '../../../types/resume';
import { BLOCK_LABELS, normalizeProject, projectIssues, syncLegacy, projectMissing, projectReady } from '../../../utils/projectStructure';
const store = useResumeStore();
const embedded = window.parent !== window;
const meta = useResumeMeta();
const pending = computed(() => store.projects.filter(p => !projectReady(p)));
const sectionOpen = ref(true), pendingExpanded = ref(false), editingPending = ref(new Set<number>());
const visiblePending = computed(() => pendingExpanded.value ? pending.value : pending.value.slice(0, 3));
const editableProjects = computed(() => store.projects.filter(p => projectReady(p) || editingPending.value.has(p.id)));
function pendingIntro(p: Project) { return p.blocks?.find(b => b.key === 'intro')?.text || p.briefIntroduction || p.originalDescription || '补充个人职责、技术难题与成果后再纳入简历'; }
function missingBadge(text: string) { return text.includes('项目名称') ? '待补名称' : text.includes('负责') ? '待补角色' : text.includes('具体工作') ? '待补职责' : '待补成果'; }
function togglePending(id: number, value: boolean) { if (value) editingPending.value.add(id); else editingPending.value.delete(id); }
async function focus(id: number) { sectionOpen.value = true; editingPending.value.add(id); await nextTick(); document.getElementById(`project-editor-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
const onFocusProject = (event: Event) => { const id = (event as CustomEvent<number>).detail; if (store.projects.some(p => p.id === id)) void focus(id); };
async function revealPending() {
  if (!pending.value.length) return;
  sectionOpen.value = true;
  pendingExpanded.value = true;
  await nextTick();
  document.querySelector('.pending-projects')?.scrollIntoView({ block: 'start' });
}
onMounted(() => {
  window.addEventListener('resume:focus-project', onFocusProject);
  window.addEventListener('resume:focus-pending', revealPending);
});
watch(() => meta.currentId, () => { editingPending.value.clear(); pendingExpanded.value = false; });
const placeholders: Record<ProjectBlockKey, string> = { intro: '用一两句话说明项目解决的问题与目标用户', work: '每行一个要点：本人负责什么、如何实现', challenge: '每行一个难题：本人遇到的问题 → 解决方法 → 验证结果', results: '填写真实量化成果及验证条件，例如测试样本量、响应时间、准确率；不填写计划或估计值', stack: '填写实际使用的技术，如 Python / FastAPI / 向量检索' };
const busyId = ref<number | null>(null), dragId = ref<number | null>(null), suggestionOpen = ref(false);
const target = ref<Project | null>(null), candidates = ref<(ProjectBlock & { accepted?: boolean })[]>([]), result = ref<any>(null);
let controller: AbortController | null = null;
let suggestionResumeId = '';
let snapshot = '';
watch(() => store.projects, () => {
  store.projects.forEach(p => { if (!p.blocks) Object.assign(p, normalizeProject(p)); syncLegacy(p); });
  store.saveToLocalStorage();
}, { deep: true });
onBeforeUnmount(() => { controller?.abort(); window.removeEventListener('resume:focus-project', onFocusProject); window.removeEventListener('resume:focus-pending', revealPending); });
function add() { store.addProject({ projectName: '', role: '', startDate: '', endDate: '', briefIntroduction: '', description: '' }); const added = store.projects[store.projects.length - 1]; if (added) void focus(added.id); }
function drop(id: number, event: DragEvent) {
  if (dragId.value === null) return; // Let section drags reach the module wrapper.
  event.stopPropagation();
  if (dragId.value !== id) {
    const from = store.projects.findIndex(p => p.id === dragId.value), to = store.projects.findIndex(p => p.id === id);
    if (from >= 0 && to >= 0) { const [p] = store.projects.splice(from, 1); store.projects.splice(to, 0, p); }
  }
  dragId.value = null;
}
function moveBlock(project: Project, index: number, offset: number) { if (!project.blocks) return; const [b] = project.blocks.splice(index, 1); project.blocks.splice(index + offset, 0, b); }
async function suggest(project: Project, key?: ProjectBlockKey) {
  if (busyId.value !== null) return;
  suggestionResumeId = getCurrentResumeId(); snapshot = JSON.stringify(project);
  controller = new AbortController(); busyId.value = project.id;
  try {
    const response = await fetch('/api/resume/project/structure', { method: 'POST', signal: controller.signal, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ project, direction: store.career.direction, jd: store.career.jd, block_key: key || null }) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '生成失败');
    if (getCurrentResumeId() !== suggestionResumeId || !store.projects.includes(project) || snapshot !== JSON.stringify(project)) { message.info('项目内容已变化，请重新生成建议'); return; }
    target.value = project; result.value = data; candidates.value = data.blocks.filter((b: ProjectBlock) => !key || b.key === key); suggestionOpen.value = true;
  } catch (e: any) { if (e.name !== 'AbortError') message.error(e.message || '生成建议失败，请重试'); }
  finally { busyId.value = null; }
}
function originalBlock(key: ProjectBlockKey) { return target.value?.blocks?.find(b => b.key === key); }
function validTarget() { if (!target.value || suggestionResumeId !== getCurrentResumeId() || !store.projects.includes(target.value)) { discard(); message.warning('当前简历已切换，请重新生成建议'); return false; } return true; }
function adopt(candidate: ProjectBlock & { accepted?: boolean }) {
  if (!validTarget()) return;
  const block = originalBlock(candidate.key);
  if (!block || block.locked || candidate.accepted) return;
  if (!candidate.text.trim()) { message.info('这一项缺少依据，请补充材料后填写'); return; }
  block.text = candidate.text; block.evidence = candidate.evidence || []; candidate.accepted = true;
  target.value!.missing = result.value?.missing || [];
  syncLegacy(target.value!); store.saveToLocalStorage();
}
function adoptRole() { if (validTarget()) { target.value!.role = result.value.role; store.saveToLocalStorage(); } }
function adoptAll() { if (!validTarget()) return; candidates.value.forEach(adopt); }
function discard() { suggestionOpen.value = false; target.value = null; result.value = null; candidates.value = []; }
</script>
<style scoped>
.project-editor { margin: 0; border: 1px solid #cfe5ff; border-radius: 8px; overflow: hidden; font-family: 'Microsoft YaHei', Arial, sans-serif; }
.project-section-toggle { display:flex; align-items:center; gap:10px; width:100%; padding:11px 14px; background:linear-gradient(100deg,#e3f1ff,#eef7ff); border:0; text-align:left; cursor:pointer; color:#273755; font:inherit; }
.project-section-toggle b { font-size:15px; font-weight:600; white-space:nowrap; }
.project-section-toggle small { font-size:12px; color:#74849b; }
.section-icon { color:#1677ff; font-size:19px; }
.section-caret { margin-left:auto; }
.project-section-body { background:#fff; padding:12px; }
.project-empty { color:#8b8176; font-size:13px; padding:16px 0; line-height:1.8; }
.editor-heading { display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:12px; }
.editor-heading h2 { font-size:17px; margin:0 0 4px; color:#262626; }
.editor-heading p { font-size:12px; color:#777; margin:0; }
.project-card { background:#fff; border:1px solid #e8e5de; border-radius:12px; padding:16px; margin-bottom:14px; scroll-margin-top:12px; }
.project-card.excluded { border-style:dashed; }
.pending-projects { padding:10px; border:1px solid #e6eaf1; border-radius:8px; background:#fbfcfe; margin-bottom:16px; font-size:13px; }
.pending-heading { display:flex; justify-content:space-between; align-items:center; gap:8px; border-left:3px solid #ff9c35; padding-left:8px; }
.pending-heading > span { font-size:12px; color:#89909b; white-space:nowrap; }
.pending-row { display:flex; align-items:center; gap:8px; border:1px solid #e4e8ee; background:#fff; border-radius:7px; padding:9px; margin-top:7px; }
.pending-row.selected { border-color:#ffb45b; background:#fffdf7; }
.pending-summary { flex:1; min-width:0; border:0; background:none; text-align:left; cursor:pointer; padding:0; font:inherit; color:#343c4b; }
.pending-summary b, .pending-summary small { display:block; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.pending-summary b { font-size:13px; font-weight:600; }
.pending-tags { display:flex; gap:4px; flex-wrap:wrap; justify-content:flex-end; max-width:40%; }
.pending-tags small { flex-basis:100%; text-align:right; }
.pending-tags span { color:#6282b9; background:#edf3ff; padding:2px 5px; border-radius:4px; font-size:11px; }
.pending-tags small { font-size:11px; color:#8a94a5; }
.pending-expand { width:100%; background:none; border:0; padding:9px 0 0; font:inherit; color:#748091; cursor:pointer; }
.pending-projects p { font-size:12px; color:#777; margin:6px 0; }
.pending-projects a { display:block; margin-top:8px; color:#795326; }
.pending-projects small { font-size:12px; margin-top:3px; color:#8b94a3; }
.project-card-heading { display:flex; align-items:center; gap:8px; margin-bottom:14px; }
.project-card-heading b { flex:1; font-size:14px; }
.drag-grip { border:0; background:transparent; cursor:grab; color:#888; font-size:22px; }
.project-metadata { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
.project-metadata label { display:flex; flex-direction:column; gap:5px; font-size:12px; color:#666; }
.structure-actions { margin:15px 0; display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
.structure-actions span { font-size:11px; color:#888; }
.block-editor { margin-top:13px; }
.block-editor.hidden { opacity:.65; }
.block-toolbar { display:flex; align-items:center; gap:7px; margin-bottom:6px; flex-wrap:wrap; }
.block-label { width:100px; font-weight:600; border:0; padding-left:0; font-size:13px; }
.block-toolbar :deep(.ant-checkbox-wrapper) { font-size:11px; }
.block-toolbar button:not(.ant-btn) { border:0; background:#f6f5f1; border-radius:4px; cursor:pointer; }
.block-toolbar button:disabled { cursor:default; color:#ccc; }
.evidence-note { display:block; margin-top:4px; color:#888; font-size:11px; }
.project-notes { display:flex; flex-wrap:wrap; gap:6px; margin-top:14px; }
.project-notes span { font-size:11px; background:#faf7f0; color:#8b6d3f; padding:4px 7px; border-radius:5px; }
.source-details { font-size:12px; color:#777; margin-top:12px; }
.source-details summary { cursor:pointer; }
.source-details p { white-space:pre-wrap; line-height:1.7; }
.suggestion-row { margin:14px 0; border:1px solid #eee; border-radius:8px; padding:12px; }
.suggestion-title { display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; }
.suggestion-columns { display:grid; grid-template-columns:1fr 1fr; gap:14px; }
.suggestion-columns > div { background:#fafafa; padding:10px; border-radius:5px; }
.suggestion-columns p { white-space:pre-wrap; font-size:13px; line-height:1.7; }
.suggestion-columns small, .suggestion-note { color:#777; }
.suggestion-footer { display:flex; justify-content:flex-end; gap:10px; margin-top:18px; }
@media (max-width: 1100px) {
  .project-card { padding:12px; }
  .pending-tags { display:none; }
  .project-section-toggle small { display:none; }
}
@media (max-width: 540px) {
  .project-metadata { grid-template-columns:1fr; }
  .project-card-heading { flex-wrap:wrap; }
  .project-card-heading b { flex-basis:60%; }
}
</style>
