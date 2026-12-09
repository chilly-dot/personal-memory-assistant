import { accountStorage } from '../accountContext';
import { defineStore } from 'pinia';
import { ref, watch } from 'vue';

// 主题色与主应用「暖黄奶油」设计系统一致（frontend/styles.css 的蜂蜜金色阶）
const THEME_LIGHT = '#C47B25';
const THEME_DARK = '#F99A28';

export const useSettingsStore = defineStore(
  'settings',
  () => {
    // 是否为暗黑模式
    const isDark = ref<boolean>(accountStorage.getItem('theme') === 'dark');
    // 主题颜色（AntD colorPrimary）
    const theme = ref<string>(isDark.value ? THEME_DARK : THEME_LIGHT);
    // AI 统一走主应用本地后端代理：密钥保存在主应用后端 settings.json，前端不经手
    const aliApiUrl = '/api/resume/ai/chat';
    // 兼容旧字段：不再需要前端填写 key
    const aliApiKey = ref<string>('');
    // 模型名称仅作展示，实际以后端配置为准
    const modelName = ref<string>('deepseek-chat');
    // 切换主题
    const toggleTheme = () => {
      isDark.value = !isDark.value;
      theme.value = isDark.value ? THEME_DARK : THEME_LIGHT;
      accountStorage.setItem('theme', isDark.value ? 'dark' : 'light');
      document.documentElement.classList.toggle('dark', isDark.value);
    };

    // 初始化主题
    const initTheme = () => {
      isDark.value = accountStorage.getItem('theme') === 'dark';
      theme.value = isDark.value ? THEME_DARK : THEME_LIGHT;
      document.documentElement.classList.toggle('dark', isDark.value);
    };

    // 监听 isDark 变化，自动更新主题颜色和 class
    watch(isDark, (value) => {
      theme.value = value ? THEME_DARK : THEME_LIGHT;
      document.documentElement.classList.toggle('dark', value);
    });

    return {
      isDark,
      theme,
      toggleTheme,
      initTheme,
      aliApiKey,
      aliApiUrl,
      modelName
    };
  },
  {
    // 只持久化外观相关字段；API 地址固定走本地后端，不持久化旧的反代配置
    persist: { storage: accountStorage, pick: ['isDark', 'theme'] },
  }
);
