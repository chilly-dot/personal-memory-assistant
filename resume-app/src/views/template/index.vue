<script setup lang="ts">
import { ref, onMounted, computed } from 'vue';
import { message } from 'ant-design-vue';
import { ShopOutlined, CheckCircleFilled, ImportOutlined, DeleteOutlined } from '@ant-design/icons-vue';
import { getTemplates } from "../../utils/getTemplates";
import type { Template } from "../../types/template";
import { useResumeStore } from "../../store";
import { storeToRefs } from 'pinia';
import TemplateComparison from '../resume/components/TemplateComparison.vue';

// 模板列表
const templates = ref<Template[]>([]);
const resumeStore = useResumeStore();
const { resumeSetting } = storeToRefs(resumeStore);
const importing = ref(false);

// 当前选中的模板ID
const currentTemplate = computed({
  get: () => resumeSetting.value.currentTemplate,
  set: (val) => resumeStore.updateResumeSetting({ currentTemplate: val })
})

// 获取并初始化模板列表
const reloadTemplates = async () => {
  try {
    templates.value = await getTemplates();
  } catch (error) {
    message.error('获取模板列表失败');
    console.error('获取模板列表失败:', error);
  }
};
onMounted(reloadTemplates);

// 处理模板切换
const handleTemplateChange = (id: String | null) => {
  if (!id) return;
  const selectedTemplate = templates.value.find(t => t.id === id);
  if (selectedTemplate) {
    currentTemplate.value = selectedTemplate.id;
    message.success(`成功切换到模板: ${selectedTemplate.name}`); // 提示选择成功
  }
};

// 计算模板图片 URL：自定义模板的 thumbnail 就是后端预览图地址
const getTemplateImage = (template: Template): string => {
  if (template.custom) {
    return String(template.thumbnail || "");
  }
  if (!template.folderPath || !template.thumbnail) {
    return ""; // 处理无图片情况
  }
  return new URL(`../../template/${template.folderPath}/${template.thumbnail}`, import.meta.url).href;
};

// 导入模板：模板包 ZIP 或他人完整简历（PDF/Word/txt，由 AI 推测版式生成空白模板）
const beforeImport = async (file: File) => {
  importing.value = true;
  try {
    const fd = new FormData();
    fd.append('file', file);
    const r = await fetch('/api/resume/templates/import', { method: 'POST', body: fd });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) {
      message.error(j?.detail || '模板导入失败，请检查文件格式');
      return false;
    }
    const t = j?.template;
    message.success(`模板「${t?.name || '未命名'}」已导入模板市场`);
    await reloadTemplates();
  } catch (e) {
    console.error('模板导入失败:', e);
    message.error('模板导入失败，请稍后重试');
  } finally {
    importing.value = false;
  }
  return false; // 阻止 a-upload 默认上传
};

// 删除自定义模板
const handleDelete = async (template: Template) => {
  try {
    const r = await fetch(`/api/resume/templates/${template.id}`, { method: 'DELETE' });
    if (!r.ok && r.status !== 404) {
      message.error('模板删除失败');
      return;
    }
    message.success(`已删除模板「${template.name}」`);
    if (String(currentTemplate.value) === template.id) {
      currentTemplate.value = templates.value.find(t => !t.custom)?.id || '';
    }
    await reloadTemplates();
  } catch (e) {
    console.error('模板删除失败:', e);
    message.error('模板删除失败，请稍后重试');
  }
};
</script>

<template>
  <div class="template-container">
    <h2>黑白专业版式</h2><TemplateComparison />
    <!-- 页面标题 -->
    <div class="page-header">
      <a-typography-title :level="2">
        <template #prefix>
          <shop-outlined />
        </template>
        模板市场
      </a-typography-title>
      <a-upload :show-upload-list="false" :before-upload="beforeImport" accept=".zip,.pdf,.doc,.docx,.txt">
        <a-button type="primary" :loading="importing">
          <template #icon><import-outlined /></template>
          导入模板（模板包 ZIP 或他人简历 PDF/Word/txt）
        </a-button>
      </a-upload>
      <p class="import-tip">
        导入他人完整简历时，AI 会提取板块结构与配色版式生成一套<strong>空白模板</strong>，对方简历内容不会保存；也可在主应用「对话」里附简历文件直接说"帮我生成简历模板"。
      </p>
    </div>

    <!-- 模板列表 -->
    <div class="template-grid">
      <div v-for="(template, index) in templates.filter(t => !t.professional)" :key="template.id || index" class="template-card-wrapper">
        <a-card :bordered="false" :class="{ 'selected-template': currentTemplate === template.id }"
          class="template-card" :bodyStyle="{ padding: '12px' }">
          <!-- 选中标记 -->
          <div v-if="currentTemplate === template.id" class="selected-badge">
            <check-circle-filled />
          </div>
          <a-tag v-if="template.custom" color="gold" class="custom-tag">导入</a-tag>

          <!-- 模板内容 -->
          <div class="template-content">
            <div class="template-image-wrapper">
              <img v-if="getTemplateImage(template)" v-lazy="getTemplateImage(template)" :alt="template.name" class="template-image" />
              <div v-else class="template-image placeholder">
                <span class="ph-icon">📄</span>
                <span>暂无预览图<br>可选中后实时预览</span>
              </div>
            </div>
            <div class="template-info">
              <div class="template-title">{{ template.name }}</div>
              <div class="template-author" v-if="!template.custom">
                作者：<a :href="String(template.link || '')" target="_blank">{{ template.author }}</a>
              </div>
              <div class="template-author" v-else>作者：本地导入</div>
              <p class="template-description">{{ template.description }}</p>
              <div class="card-actions">
                <a-button :type="currentTemplate === template.id ? 'text' : 'primary'"
                  :class="{ 'selected-button': currentTemplate === template.id }"
                  @click="handleTemplateChange(template.id)" size="small">
                  {{ currentTemplate === template.id ? '当前使用中' : '使用此模板' }}
                </a-button>
                <a-popconfirm v-if="template.custom" title="删除该模板？当前简历内容不受影响。"
                  ok-text="删除" cancel-text="取消" @confirm="handleDelete(template)">
                  <a-button size="small" danger>
                    <template #icon><delete-outlined /></template>
                  </a-button>
                </a-popconfirm>
              </div>
            </div>
          </div>
        </a-card>
      </div>
    </div>
  </div>
</template>



<style scoped>
.template-container {
  padding: 24px;
  max-width: 1200px;
  margin: 0 auto;
}

.page-header {
  text-align: center;
  margin-bottom: 32px;
}

.page-header :deep(.ant-typography) {
  margin-bottom: 16px;
}

.page-header .ant-alert {
  display: inline-flex;
  margin: 0 auto;
}

.template-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 20px;
  padding: 8px;
}

.template-card-wrapper {
  position: relative;
}

.template-card {
  border-radius: 12px;
  transition: all 0.3s ease;
  height: 100%;
  background: #fff;
}

.template-card:hover {
  transform: translateY(-4px);
  box-shadow: 0 8px 16px rgba(0, 0, 0, 0.08);
}

.selected-template {
  border: 2px solid #52c41a;
}

.selected-badge {
  position: absolute;
  top: -8px;
  right: -8px;
  background: #52c41a;
  border-radius: 50%;
  padding: 2px;
  z-index: 1;
  height: 20px;
  width: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.selected-badge :deep(.anticon) {
  color: white;
  font-size: 14px;
}

.template-content {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.template-image-wrapper {
  position: relative;
  width: 100%;
  padding-top: 141.42%;
  /* A4 比例 */
  overflow: hidden;
  border-radius: 8px;
  background: #fafafa;
}

.template-image {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform 0.3s ease;
}

.template-info {
  padding: 8px 4px;
}

.template-title {
  font-size: 14px;
  font-weight: 500;
  margin-bottom: 4px;
  color: #262626;
}

.template-description {
  color: #8c8c8c;
  font-size: 12px;
  line-height: 1.5;
  margin: 4px 0 8px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  text-overflow: ellipsis;
}

.selected-button {
  background-color: #f6ffed !important;
  border: 1px solid #52c41a !important;
  color: #52c41a !important;
}

.import-tip {
  max-width: 640px;
  margin: 10px auto 0;
  color: #8c8c8c;
  font-size: 12px;
  line-height: 1.6;
}

.custom-tag {
  position: absolute;
  top: 6px;
  left: 6px;
  z-index: 1;
}

.template-image.placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 100%;
  color: #b8a88c;
  font-size: 12px;
  text-align: center;
  background: linear-gradient(160deg, #FFF9EC, #FFE9C2);
}

.placeholder .ph-icon { font-size: 34px; }

.card-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}
.card-actions > :first-child { flex: 1; }

/* 响应式设计优化 */
@media (max-width: 1200px) {
  .template-grid {
    grid-template-columns: repeat(4, 1fr);
  }
}

@media (max-width: 992px) {
  .template-grid {
    grid-template-columns: repeat(3, 1fr);
  }
}

@media (max-width: 768px) {
  .template-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}

@media (max-width: 480px) {
  .template-grid {
    grid-template-columns: 1fr;
    max-width: 280px;
    margin: 0 auto;
  }
}
</style>
