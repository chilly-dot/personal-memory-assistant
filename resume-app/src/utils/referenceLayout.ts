import type { ResumeState, Project } from '../types/resume';
import { BLOCK_LABELS, projectBlocks } from './projectStructure';
export const INFO_FIELDS = [['birthDate','出生年月'],['phone','电话'],['hometown','籍贯'],['email','邮箱'],['politicalStatus','政治面貌'],['wechat','微信'],['gender','性别'],['age','年龄'],['university','学校'],['major','专业'],['website','个人网站'],['applicationPosition','求职意向']] as const;
export const SECTION_TITLES: Record<string,string> = { personalInfo:'基本信息', education:'教育背景', projects:'项目经历', workExperience:'工作经历', skills:'专业技能', honors:'荣誉奖项', summary:'个人简介' };
export function personalFields(data: ResumeState) {
  return INFO_FIELDS.filter(([key]) => !data.resumeSetting.hiddenPersonalFields?.includes(key) && String(data.personalInfo[key] || '').trim())
    .map(([key,label]) => ({ key, label, value:String(data.personalInfo[key] || '') }));
}
export function sectionTitle(data: ResumeState, key: string) {
  return data.sectionConfig?.[key]?.title?.trim() || data.customSections?.find(s => `custom:${s.id}` === key)?.title?.trim() || SECTION_TITLES[key] || '补充经历';
}
export function sectionVisible(data: ResumeState, key: string) {
  return data.sectionConfig?.[key]?.visible !== false && data.customSections?.find(s => `custom:${s.id}` === key)?.visible !== false;
}
export function referenceBlocks(project: Project) {
  const labels: Record<string,string> = { intro:'项目概述', stack:'技术栈', work:'核心工作', challenge:'技术难点', results:'项目成果' };
  const order = ['intro','stack','work','challenge','results'];
  const blocks = projectBlocks(project).map(b => ({ ...b, label:b.label === BLOCK_LABELS[b.key] ? labels[b.key] : b.label }));
  return project.referenceFormatApplied ? blocks : blocks.sort((a,b) => order.indexOf(a.key)-order.indexOf(b.key));
}
export function normalizeReferenceProject(project:Project): Project {
  return { ...project, blocks:referenceBlocks(project), referenceFormatApplied:true };
}
