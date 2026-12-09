export interface Template {
  id: string;
  name: string;
  description?: string;
  folderPath?: String;
  thumbnail?: String;
  author: String;
  link: String;
  /** 自定义模板（后端 /api/resume/templates，通用渲染器渲染） */
  custom?: boolean;
  professional?: boolean;
}
