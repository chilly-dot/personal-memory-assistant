import type { Project, ProjectBlock, ProjectBlockKey, ResumeState } from '../types/resume';

export const BLOCK_LABELS: Record<ProjectBlockKey, string> = {
  intro: '项目简介', work: '主要工作', challenge: '技术难题', results: '成果亮点', stack: '技术栈',
};
export const BLOCK_KEYS = Object.keys(BLOCK_LABELS) as ProjectBlockKey[];
export const PROFESSIONAL_TEMPLATES = [
  { id: 'pro-reference', name: '参考布局版', description: '居中姓名 · 两列信息 · 右侧照片 · 可替换板块', author: '个人记忆助手', link: '', professional: true },
  { id: 'pro-standard', name: '标准专业版', description: '均衡留白 · 黑白单栏', author: '个人记忆助手', link: '', professional: true },
  { id: 'pro-project', name: '项目重点版', description: '紧凑页首 · 突出个人贡献', author: '个人记忆助手', link: '', professional: true },
  { id: 'pro-compact', name: '紧凑专业版', description: '精简间距 · 保持正文可读', author: '个人记忆助手', link: '', professional: true },
];
export const isProfessional = (id: unknown) => PROFESSIONAL_TEMPLATES.some(t => t.id === id);

/** Split existing text without inventing its meaning or dropping metrics. */
export function lines(text: string): string[] {
  return String(text || '').split(/\n+|(?<=[。；])\s*/u).map(s => s.trim().replace(/^[-•]\s*/, '')).filter(Boolean);
}
export function projectBlocks(project: Project): ProjectBlock[] {
  if (Array.isArray(project.blocks)) {
    const seen = new Set<ProjectBlockKey>();
    const existing = project.blocks.filter(b => b && BLOCK_KEYS.includes(b.key) && !seen.has(b.key) && Boolean(seen.add(b.key)))
      .map(b => ({ ...b, label: String(b.label || BLOCK_LABELS[b.key]), text: String(b.text || ''), visible: b.visible !== false, locked: Boolean(b.locked) }));
    return [...existing, ...BLOCK_KEYS.filter(key => !seen.has(key)).map(key => ({ key, label: BLOCK_LABELS[key], text: '', visible: true, locked: false }))];
  }
  const texts: Record<ProjectBlockKey, string[]> = { intro: lines(project.briefIntroduction), work: [], challenge: [], results: [], stack: [] };
  let current: ProjectBlockKey = 'work';
  for (const line of lines(project.description)) {
    const label = /^(项目简介|主要工作|承担工作|个人贡献|技术难题|成果亮点|结果|成果|技术栈)[：:]\s*(.*)$/u.exec(line);
    if (label) {
      current = ({ 项目简介: 'intro', 主要工作: 'work', 承担工作: 'work', 个人贡献: 'work', 技术难题: 'challenge', 成果亮点: 'results', 结果: 'results', 成果: 'results', 技术栈: 'stack' } as Record<string, ProjectBlockKey>)[label[1]];
      if (label[2]) texts[current].push(label[2]);
    } else texts[current].push(line);
  }
  return BLOCK_KEYS.map(key => ({ key, label: BLOCK_LABELS[key], visible: true, locked: false, text: texts[key].join('\n') }));
}
export function normalizeProject(project: Project): Project {
  return { ...project, blocks: projectBlocks(project).map(b => ({ ...b })),
    projectName: String(project.projectName || ''), role: String(project.role || ''),
    startDate: String(project.startDate || ''), endDate: String(project.endDate || ''),
    briefIntroduction: String(project.briefIntroduction || ''), description: String(project.description || ''),
    originalDescription: project.originalDescription ?? project.description ?? '', included: project.included !== false };
}
/** Mirror structured edits for existing templates and the deep-dialogue workflow. */
export function syncLegacy(project: Project) {
  if (!project.blocks) return;
  project.briefIntroduction = project.blocks.find(b => b.key === 'intro' && b.visible)?.text || '';
  project.description = project.blocks.filter(b => b.key !== 'intro' && b.visible && b.text.trim())
    .map(b => `${b.label}：\n${b.text}`).join('\n');
}
export function month(value: string | null | undefined): string {
  return String(value || '').replace(/^(\d{4})[-/.](\d{1,2}).*$/, (_, y, m) => `${y}.${m.padStart(2, '0')}`);
}
export function dateRange(item: { startDate?: string | null; endDate?: string | null }): string {
  return item.startDate || item.endDate ? `${month(item.startDate) || '-'} - ${month(item.endDate) || '至今'}` : '';
}
export function projectIssues(project: Project): string[] {
  const blocks = projectBlocks(project);
  const has = (key: ProjectBlockKey) => blocks.some(b => b.key === key && b.visible && b.text.trim());
  const issues = [...projectMissing(project)];
  if (!has('challenge')) issues.push('可补充技术难题与解决方法');
  if (!has('results')) issues.push('可补充已验证的成果');
  if (blocks.some(b => b.key !== 'intro' && b.visible && lines(b.text).some(t => t.length > 100))) issues.push('部分要点较长，可精简重复表达');
  return [...new Set(issues)];
}

// A date, model version or a planned target is not a measured outcome.
const METRIC = /\d+(?:\.\d+)?\s*(?:%|％|ms\b|s\b|GB\b|MB\b|KB\b|秒|毫秒|分钟|小时|倍|万条|万次|条|次|个|项|组|篇|人|QPS\b|TPS\b)|(?:MAE|RMSE|MSE|R²|R2|F1|AUC|准确率|召回率|精确率|平均误差|误差|损失|吞吐量|样本量|测试样本数|覆盖率|mAP)\s*(?:为|是|=|:|：|达到)?\s*\d+(?:\.\d+)?/iu;
export function projectMissing(project: Project): string[] {
  const texts = Object.fromEntries(projectBlocks(project).map(b => [b.key, b.visible ? b.text.trim() : '']));
  const missing: string[] = [];
  if (!project.projectName.trim()) missing.push('补充项目名称');
  if (!project.role.trim() || /^(参与|成员|学生|开发者|待补充)$/.test(project.role.trim())) missing.push('补充本人负责的具体范围');
  if (!texts.work || !/实现|开发|设计|完成|负责|构建|处理|训练|评估|部署|优化|验证|解决|引入|编写|搭建|采用|分析|集成|测试/.test(texts.work)) missing.push('补充具体工作与实现方法');
  const results = lines(texts.results || '').filter(t => !/待核实|预计|计划|目标|待验证|尚未|暂无/.test(t));
  if (!results.some(t => METRIC.test(t))) missing.push('补充已验证的量化成果（指标、样本量或交付数量及验证条件）');
  return missing;
}
export const projectReady = (p: Project) => projectMissing(p).length === 0;
/** Fill missing facts from a regenerated draft; retain manual and locked content. */
export function mergePendingProject(current: Project, incoming: Project): boolean {
  const missing = projectMissing(current);
  if (!missing.length) return false;
  const candidate = normalizeProject(incoming);
  const blocks = projectBlocks(current);
  const previous = `个人角色：${current.role}\n` + blocks.map(b => `${b.label}：\n${b.text}`).join('\n');
  const factsMissing = projectMissing({ ...current, blocks: blocks.map(b => ({ ...b, visible: true })) });
  let changed = false;
  if (missing.some(t => t.includes('负责')) && candidate.role && !projectMissing(candidate).some(t => t.includes('负责'))) { current.role = candidate.role; changed = true; }
  for (const block of blocks) {
    const suggested = projectBlocks(candidate).find(b => b.key === block.key);
    const absent = !block.text.trim() || (block.key === 'work' && factsMissing.some(t => t.includes('具体工作'))) || (block.key === 'results' && factsMissing.some(t => t.includes('量化成果')));
    if (absent && !block.locked && suggested?.text.trim() && block.text !== suggested.text) { block.text = suggested.text; block.evidence = suggested.evidence || []; changed = true; }
  }
  if (!changed) return false;
  current.blocks = blocks;
  current.sources = [...(current.sources || []), { id: `local-before-${current.id}-${Date.now()}`, title: '补充前的项目材料', text: previous }, ...(candidate.sources || [])];
  for (const field of ['startDate','endDate'] as const) if (!current[field]) current[field] = candidate[field];
  current.missing = projectMissing(current);
  syncLegacy(current);
  return true;
}
export function firstPerson(text: string, key: ProjectBlockKey | 'experience', name = ''): string {
  if (key === 'intro' || key === 'stack') return text;
  return lines(text).map(line => {
    let value = line;
    if (name) { const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); value = value.replace(new RegExp(`^((?:[0-9.年月日至~—–\\-]+[，,]\\s*)?)${escaped}(?=以|负责|完成|独立|参与|主导|实现|提出|设计|构建)`), '$1本人'); }
    value = value.replace(/^我(?=负责|完成|独立|参与|实现|提出|设计|构建)/, '本人');
    if (/^本人|^[0-9.年月日至~—–\-]+[，,]\s*本人/.test(value)) return value;
    const prefix = /^(负责|完成|独立|参与|主导|实现|提出|设计|构建|开发|使用|采用|针对|通过|引入|训练|评估|部署|优化|验证|解决|编写|搭建|分析|集成|测试|交付|获得|发表)/.test(value) ? '本人' : key === 'results' ? '本人验证：' : '本人说明：';
    return prefix + value;
  }).join('\n');
}
export function projectScore(project: Project, direction = 'ai-app', jd = ''): number {
  const terms = direction === 'algorithm' ? ['模型','实验','训练','评估','预测','算法','数据','pytorch','消融','准确率'] : ['应用','接口','部署','检索','rag','agent','fastapi','后端','工程','测试','数据库','系统','api','工作流'];
  const text = [project.projectName, project.role, ...projectBlocks(project).map(b => b.text)].join('\n').toLowerCase();
  const jobTerms = new Set([...(jd.toLowerCase().match(/[a-z][a-z0-9+#.-]{1,}|[\u4e00-\u9fff]{2,}/g) || []), ...terms.filter(t => jd.toLowerCase().includes(t))]);
  return terms.filter(t => text.includes(t)).length + [...jobTerms].filter(t => text.includes(t)).length * 2 + projectBlocks(project).filter(b => ['work','challenge','results'].includes(b.key) && b.visible && b.text.trim()).length + Number(Boolean(project.role));
}
/** Projection only: raw projects and manually excluded items remain editable. */
export function resumeForOutput(source: ResumeState, projectCount = source.career?.singleProjectCount ?? 4): ResumeState {
  const data = JSON.parse(JSON.stringify(source)) as ResumeState;
  data.projects = data.projects.filter(p => p.included !== false && projectReady(p));
  const single = data.career?.pageMode === 'single';
  if (single) {
    data.projects.sort((a,b) => projectScore(b, data.career.direction, data.career.jd) - projectScore(a, data.career.direction, data.career.jd));
    const limit = typeof projectCount === 'number' && Number.isInteger(projectCount) ? Math.max(2, Math.min(4, projectCount)) : 4;
    data.projects = data.projects.slice(0, limit);
  }
  data.projects.forEach(p => { p.blocks = projectBlocks(p).map(b => ({ ...b, text: firstPerson(b.text, b.key, data.personalInfo.name) })); if (single) p.blocks.forEach(b => { const cap = b.key === 'work' || b.key === 'results' ? 2 : b.key === 'stack' ? 99 : 1; const points = [...new Set(lines(b.text))]; if (b.key === 'results') points.sort((a,b) => Number(METRIC.test(b) && !/待核实|预计|计划|目标|待验证|尚未|暂无/.test(b)) - Number(METRIC.test(a) && !/待核实|预计|计划|目标|待验证|尚未|暂无/.test(a))); b.text = points.slice(0, cap).join('\n'); }); syncLegacy(p); });
  data.workExperience.forEach(w => { w.description = firstPerson(w.description, 'experience', data.personalInfo.name); if (single) w.description = [...new Set(lines(w.description))].slice(0,2).join('\n'); });
  if (single) { data.workExperience = data.workExperience.slice(0,2); data.honors = data.honors.slice(0,2); data.skills = data.skills.filter((s,i,all) => all.findIndex(x => x.skillName === s.skillName) === i).slice(0,6); data.summary = lines(data.summary).slice(0,1).join(''); }
  return data;
}
