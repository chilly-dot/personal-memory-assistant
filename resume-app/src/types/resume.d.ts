import type { Template } from "../types/template";
export interface PersonalInfo {
  name: string;
  gender: string;
  phone: string;
  email: string;
  university: string;
  politicalStatus: string;
  website: string;
  avatar: string;
  major: string;
  applicationPosition: string;
  age: string;
  birthDate?: string;
  hometown?: string;
  wechat?: string;
}

export interface Education {
  id: number;
  school: string;
  degree: string;
  major: string;
  startDate: string;
  endDate: string;
  description?: string;
}

export interface WorkExperience {
  id: number;
  company: string;
  position: string;
  startDate: string | null;
  endDate: string | null;
  description: string;
}

export interface Skill {
  id: number;
  skillName: string;
}

export interface Project {
  id: number;
  projectName: string;
  role: string;
  startDate: string;
  endDate: string;
  // 项目简介
  briefIntroduction: string;
  description: string;
  blocks?: ProjectBlock[];
  originalDescription?: string;
  sources?: { id: string; title: string; text: string }[];
  missing?: string[];
  included?: boolean;
  referenceFormatApplied?: boolean;
}

export type ProjectBlockKey = 'intro' | 'work' | 'challenge' | 'results' | 'stack';
export interface ProjectBlock {
  key: ProjectBlockKey;
  label: string;
  text: string;
  visible: boolean;
  locked: boolean;
  evidence?: string[];
}

export interface Honor {
  id: number;
  honorName: string;
  date: string;
  description: string;
}


export type SectionKey =
  | 'personalInfo'
  | 'education'
  | 'projects'
  | 'workExperience'
  | 'skills'
  | 'honors'
  | 'summary'
  | `custom:${string}`;

export interface CustomSection {
  id: string;
  title: string;
  visible: boolean;
  items: { title: string; date: string; description: string }[];
}


export interface ResumeSetting {
  singleAccent?: string;
  singleShowAvatar?: boolean;
  hiddenPersonalFields?: string[];
  themeColor1: string;  // 主题颜色1（深色）
  themeColor2: string;  // 主题颜色2（浅色）
  fontSize: number;     // 字体大小
  sectionSpacing: number;    // 板块之间的间距
  paragraphSpacing: number; // 段落之间的间距
  currentTemplate: String;  // 当前简历模板ID
  padding_left_right: number;  // 左右边距
  padding_top_bottom: number;  // 上下边距
}

export interface ResumeState {
  career: { direction: 'ai-app' | 'algorithm'; jd: string; pageMode: 'single' | 'multi'; singleProjectCount?: number; roleTitle?: string; rolePlanId?: string; selectedMaterialIds?: string[]; gaps?: string[]; researchSources?: { title: string; url: string; fetched_at: string }[] };
  personalInfo: PersonalInfo;
  education: Education[];
  workExperience: WorkExperience[];
  skills: Skill[];
  projects: Project[];
  honors: Honor[];
  summary: string;
  sectionOrder: SectionKey[];
  sectionConfig: Record<string, { title?: string; visible?: boolean }>;
  customSections: CustomSection[];
  currentId: number;
  isFirstVisit: boolean;
  resumeSetting: ResumeSetting;
}
