import type { Project } from '../types/resume';
import { normalizeProject } from './projectStructure';

// Agent drafts split incomplete facts into pendingProjects; the editor keeps
// every project in projects and determines the pending list from its facts.
export function restoreSavedProjects(data: Record<string, any>): Project[] {
  const projects: Project[] = (Array.isArray(data.projects) ? data.projects : []).map(normalizeProject);
  const ids = new Set<number>();
  for (const key of ['education', 'workExperience', 'skills', 'honors']) {
    for (const item of Array.isArray(data[key]) ? data[key] : []) {
      if (Number.isSafeInteger(item?.id) && item.id > 0) ids.add(item.id);
    }
  }
  projects.forEach(p => ids.add(p.id));
  let nextId = Math.max(0, ...[...ids].filter(Number.isSafeInteger)) + 1;
  for (const raw of Array.isArray(data.pendingProjects) ? data.pendingProjects : []) {
    if (!raw || typeof raw !== 'object') continue;
    const name = String(raw.projectName || '').trim();
    // The editable copy wins, including manual edits, locks and exclusions.
    if (name && projects.some(p => p.projectName.trim() === name)) continue;
    let id = raw.id;
    if (!Number.isSafeInteger(id) || id <= 0 || ids.has(id)) id = nextId++;
    ids.add(id);
    nextId = Math.max(nextId, id + 1);
    projects.push(normalizeProject({ ...raw, id, included: false }));
  }
  return projects;
}
