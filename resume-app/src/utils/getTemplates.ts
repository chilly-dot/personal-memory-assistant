import type { Template } from '../types/template';
import { PROFESSIONAL_TEMPLATES } from './projectStructure';

/** 内置模板（public/templates.json）+ 后端自定义模板（/api/resume/templates）合并列表 */
export const getTemplates = async (): Promise<Template[]> => {
  let builtin: Template[] = [];
  let custom: Template[] = [];
  try {
    const response = await fetch(`${import.meta.env.BASE_URL}templates.json`); // 随 vite base 挂到 /resume/ 下
    if (!response.ok) {
      throw new Error('无法获取模板列表');
    }
    builtin = await response.json();
  } catch (error) {
    console.error('获取模板列表失败:', error);
  }
  try {
    const r = await fetch('/api/resume/templates');
    if (r.ok) {
      const j = await r.json();
      custom = (j?.templates || []).map((t: any) => ({
        id: t.id,
        name: t.name,
        description: t.description || '导入的自定义模板',
        author: t.author || '本地导入',
        link: t.link || '',
        custom: true,
        thumbnail: t.has_preview ? `/api/resume/templates/${t.id}/preview` : '',
      }));
    }
  } catch (error) {
    console.warn('获取自定义模板失败（不影响内置模板）:', error);
  }
  return [...PROFESSIONAL_TEMPLATES, ...builtin, ...custom];
};
