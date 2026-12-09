<template>
  <a-modal v-model:open="open" title="根据岗位制作独立简历" :width="820" :footer="null" :mask-closable="false" :style="{ top: '24px' }" :body-style="{ maxHeight: 'calc(100dvh - 140px)', overflowY: 'auto', paddingRight: '8px' }">
    <p>先按具体岗位筛选素材，确认后生成新版本；原简历和记忆库素材保留。</p>
    <label class="role-label">具体岗位名称<a-input v-model:value="title" :maxlength="100" placeholder="例如：无锡校区智科学院实验室助管" /></label>
    <label class="role-label">岗位职责与任职要求<a-textarea v-model:value="jd" :maxlength="16000" :auto-size="{ minRows: 4, maxRows: 8 }" placeholder="粘贴招聘通知；也可以选择下方调查按钮" /></label>
    <div class="role-actions"><a-button :loading="analyzing" :disabled="generating" @click="analyze(false)">分析岗位与素材</a-button><a-button v-if="!jd.trim()" :loading="analyzing" :disabled="generating" @click="analyze(true)">不补充，调查岗位要求</a-button></div>
    <p v-if="!plan" class="role-help">岗位调查仅用岗位名称检索公开网页；未找到准确通知时，会标明参考资料并请你核对。</p>
    <section v-if="plan" class="role-review">
      <h3>素材取舍方案</h3><p>{{ plan.summary }}</p>
      <template v-if="plan.research">
        <p class="role-gap">调查资料可能来自类似岗位或往年招聘，请核对是否适用于本次申请。</p>
        <details><summary>查看调查内容与来源</summary><pre>{{ plan.jd }}</pre><p v-for="source in plan.sources" :key="source.url"><a :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.title }}</a> · {{ source.page_fetched ? '网页正文摘录' : '搜索摘要' }} · {{ source.fetched_at }}</p></details>
        <a-checkbox v-model:checked="confirmedResearch">我已核对来源，确认采用这些岗位要求</a-checkbox>
      </template>
      <div v-if="plan.gaps.length" class="role-gap"><b>需要补充的真实材料</b><p v-for="gap in plan.gaps" :key="gap">{{ gap }}</p></div>
      <article v-for="item in plan.candidates" :key="item.id" class="role-material">
        <a-checkbox v-model:checked="selected[item.id]"><strong>{{ item.title }}</strong> · {{ statusLabel[item.status] }} · {{ sectionLabel[item.section] || item.section }}</a-checkbox>
        <p>{{ item.reason }}</p><blockquote v-if="item.quote">{{ item.quote }}</blockquote>
        <details><summary>核对原始素材</summary><pre>{{ item.text }}</pre></details>
      </article>
      <p v-if="!plan.candidates.length">暂无可用素材，请先补充真实学生工作、管理或其他岗位相关经历。</p>
      <p>已选 {{ count }} 条；没有相关经历时可保留缺口，生成仅含基础信息的版本。</p>
      <div class="role-confirm"><a-button type="primary" :loading="generating" :disabled="analyzing || changed || (plan.research && !confirmedResearch)" @click="generate">确认取舍并生成独立版本</a-button></div>
      <p v-if="changed" class="role-gap">岗位名称或要求已修改，请重新分析再生成。</p>
    </section>
  </a-modal>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { message } from 'ant-design-vue';
import { useResumeStore } from '../store';
import { useResumeMeta } from '../store/useResumeMeta';
import { getCurrentResumeId } from '../store/currentResume';
const store = useResumeStore(), meta = useResumeMeta();
const open = ref(false), analyzing = ref(false), generating = ref(false), confirmedResearch = ref(false);
const title = ref(''), jd = ref(''), plan = ref<any>(null), selected = ref<Record<string, boolean>>({});
let target = '', generation = 0;
const analyzedTitle = ref(''), analyzedJd = ref('');
const statusLabel: Record<string, string> = { main: '优先采用', support: '补充展示', exclude: '建议排除' };
const sectionLabel: Record<string, string> = { education: '教育背景', projects: '项目经历', workExperience: '工作经历', skills: '相关技能', honors: '相关荣誉', 'custom:student': '学生工作与组织经历', 'custom:lab': '实验室管理经历', 'custom:technical': '相关技术能力', 'custom:other': '其他相关经历' };
const changed = computed(() => title.value !== analyzedTitle.value || jd.value !== analyzedJd.value);
const count = computed(() => Object.values(selected.value).filter(Boolean).length);
function show() {
  if (analyzing.value || generating.value) return;
  if (window.parent !== window) {
    window.parent.postMessage({type: 'pm:career-action', action: 'analyze', resumeId: getCurrentResumeId(), title: store.personalInfo.applicationPosition, jd: store.career.jd}, location.origin);
    return;
  }
  target = getCurrentResumeId(); generation++;
  title.value = store.personalInfo.applicationPosition || '';
  jd.value = store.career.jd || ''; plan.value = null; selected.value = {}; confirmedResearch.value = false;
  open.value = true;
}
async function analyze(research: boolean) {
  if (!title.value.trim()) { message.info('请填写具体岗位名称'); return; }
  if (!jd.value.trim() && !research) { message.info('请补充岗位要求，或选择调查岗位要求'); return; }
  analyzing.value = true; const ticket = generation;
  const requestTitle = title.value, requestJd = jd.value;
  try {
    const response = await fetch('/api/resume/role-plan', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ title: requestTitle, jd: requestJd, research, direction: store.career.direction, draft: store.$state }) });
    const data = await response.json();
    if (!response.ok) throw new Error(response.status === 404 ? '后台尚未加载岗位筛选功能，请重启后台后刷新' : data.detail || '岗位分析失败');
    if (ticket !== generation || target !== getCurrentResumeId()) { message.warning('简历已切换，请重新分析'); return; }
    plan.value = data; selected.value = Object.fromEntries(data.candidates.map((item: any) => [item.id, item.status !== 'exclude']));
    analyzedTitle.value = requestTitle; analyzedJd.value = requestJd; confirmedResearch.value = false;
  } catch (error: any) { message.error(error.message || '岗位分析失败，素材未改变'); }
  finally { analyzing.value = false; }
}
async function generate() {
  if (!plan.value || changed.value || generating.value) return;
  if (target !== getCurrentResumeId()) { message.warning('简历已切换，请重新分析'); return; }
  generating.value = true;
  try {
    // Finish syncing manual edits before switching to the independently saved version.
    await store.flushSync();
    const response = await fetch(`/api/resume/role-plan/${encodeURIComponent(plan.value.id)}/generate`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ selected_ids: Object.keys(selected.value).filter(key => selected.value[key]), confirmed_research: confirmedResearch.value }) });
    const data = await response.json(); if (!response.ok) throw new Error(data.detail || '生成失败');
    await meta.refreshList();
    if (target === getCurrentResumeId()) await meta.switchTo(data.resume_id);
    open.value = false; message.success('岗位版本已保存到简历列表，原简历保留');
  } catch (error: any) { message.error(error.message || '生成失败，可保留当前选择后重试'); }
  finally { generating.value = false; }
}
onMounted(() => window.addEventListener('resume:role-plan', show));
onUnmounted(() => { generation++; window.removeEventListener('resume:role-plan', show); });
</script>
<style scoped>
.role-label { display:block; margin:14px 0; font-weight:600; }
.role-label :deep(input), .role-label :deep(textarea) { margin-top:7px; font-weight:400; }
.role-actions { display:flex; gap:10px; flex-wrap:wrap; }
.role-review { margin-top:20px; }
.role-confirm { position:sticky; bottom:0; padding:12px 0; background:#fff; border-top:1px solid #eee6db; }
.role-help { color:#777; font-size:12px; line-height:1.7; }
.role-material { padding:14px; border:1px solid #ece6dc; border-radius:8px; margin:12px 0; }
.role-material p { color:#655849; margin:8px 0; }
.role-material blockquote { white-space:pre-wrap; margin:10px 0; padding:8px 12px; background:#f5f7fa; border-left:3px solid #597da5; }
.role-review pre { white-space:pre-wrap; overflow-wrap:anywhere; max-height:280px; overflow:auto; }
.role-gap { background:#fff4dc; border-radius:6px; padding:10px; margin:12px 0; }
.role-gap p { margin:5px 0; }
</style>
