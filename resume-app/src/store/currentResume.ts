import { accountStorage } from '../accountContext';
// 当前简历 id 的共享存放点（无响应式，供 meta store 与数据 store 双向读取，避免循环依赖）
let currentId = '';

export function getCurrentResumeId(): string {
  return currentId;
}

export function setCurrentResumeId(id: string) {
  currentId = id;
  if (id) accountStorage.setItem('currentResumeId', id);
  else accountStorage.removeItem('currentResumeId');
}

export function initCurrentResumeId() {
  currentId = accountStorage.getItem('currentResumeId') || '';
}
