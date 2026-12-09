import type { SectionKey } from '../types/resume';

export const DEFAULT_SECTION_ORDER: SectionKey[] = [
  'personalInfo',
  'education',
  'projects',
  'workExperience',
  'skills',
  'honors',
  'summary'
];

export const normalizeSectionOrder = (order?: SectionKey[] | null, custom: { id: string }[] = []): SectionKey[] => {
  const result: SectionKey[] = [];
  const source = Array.isArray(order) ? order : [];
  const allowed: SectionKey[] = [...DEFAULT_SECTION_ORDER, ...custom.map(s => `custom:${s.id}` as SectionKey)];

  for (const key of source) {
    if (allowed.includes(key) && !result.includes(key)) {
      result.push(key);
    }
  }

  for (const key of allowed) {
    if (!result.includes(key)) {
      result.push(key);
    }
  }

  return result;
};
