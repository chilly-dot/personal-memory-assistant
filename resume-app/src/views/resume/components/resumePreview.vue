<template>
  <div class="resume-preview-workbench">
  <div class="setting" ref="toolbar">
    <h3 v-if="embedded" class="preview-title">实时预览</h3><div v-if="!embedded" class="preview-controls">
    <a-select v-model:value="currentTemplate" class="template-quick-select" aria-label="预览版式"><a-select-option v-for="item in templates" :key="item.id" :value="item.id" :disabled="resumeStore.career.pageMode === 'single' && !isProfessional(item.id)">{{ item.name }}</a-select-option></a-select>
    <a-button @click="compareOpen = true" aria-label="比较专业版式" title="同时预览专业版式">版式对比</a-button>
    <span v-if="isProfessional(currentTemplate)" class="page-check">{{ pageCheck }}</span>
    </div>
    <div class="preview-actions">
    <a-button-group v-if="isProfessional(currentTemplate)"><a-button aria-label="缩小预览" @click="state.scale = Math.max(.25, state.scale - .1)">−</a-button><a-button @click="fitToPage" title="点击适合宽度" aria-label="适合宽度">{{ Math.round(state.scale * 100) }}%</a-button><a-button aria-label="放大预览" @click="state.scale = Math.min(1.3, state.scale + .1)">+</a-button></a-button-group>
    <!-- 弹框模板设置 -->
    <a-select v-if="embedded" v-model:value="resumeStore.career.pageMode" aria-label="简历页数模式" @change="resumeStore.saveToLocalStorage"><a-select-option value="single">单页精选</a-select-option><a-select-option value="multi">完整多页</a-select-option></a-select>
    <a-button @click="resumeSettingClick" :title="embedded?'简历设置':''">{{ embedded ? '⚙' : '简历设置' }}</a-button>
    <a-modal v-model:open="open" title="简历基本设置">
      <a-button @click="compareOpen = true">版式对比</a-button>
      <template #footer>
        <a-button key="submit" type="primary" @click="resumeSettingClickOK">确定</a-button>
      </template>
      <!-- 选择模板 -->
      <a-form-item label="简历模板选择" name="简历模板选择">
        <a-select v-model:value="currentTemplate" @change="handleTemplateChange" style="width: 150px;">
          <a-select-option v-for="item in templates" :key="item.id" :value="item.id" :disabled="resumeStore.career.pageMode === 'single' && !isProfessional(item.id)">
            {{ item.name }}
          </a-select-option>
        </a-select>
      </a-form-item>
      <!-- 设置简历主色调-->
      <a-form-item label="简历主色调" name="简历主色调">
        <input id="themeColor1" class="changeColor" type="color" v-model="resumeSetting.themeColor1"
          @change="(e) => themeColor1 = ((e.target as HTMLInputElement).value)" />
      </a-form-item>
      <!-- 设置简历副色调 -->
      <a-form-item label="简历副色调" name="简历副色调">
        <input id="themeColor2" class="changeColor" type="color" v-model="resumeSetting.themeColor2"
          @change="(e) => themeColor2 = (e.target as HTMLInputElement).value" />
      </a-form-item>
      <!-- 设置字体大小 -->
      <a-form-item label="字体大小" name="字体大小">
        <a-slider v-model:value="fontSize" :min="12" :max="24" />
      </a-form-item>
      <!-- 设置段落间距 -->
      <a-form-item label="段落间距" name="段落间距">
        <a-slider v-model:value="paragraphSpacing" :min="0" :max="30" />
      </a-form-item>
      <!-- 设置区块间距 -->
      <a-form-item label="区块间距" name="区块间距">
        <a-slider v-model:value="sectionSpacing" :min="0" :max="30" />
      </a-form-item>
      <!-- 设置左右页边距 -->
      <a-form-item label="左右页边距" name="左右页边距">
        <a-slider v-model:value="padding_left_right" :min="0" :max="65" />
      </a-form-item>
      <!-- 设置上下页边距 -->
      <a-form-item label="上下页边距" name="上下页边距">
        <a-slider v-model:value="padding_top_bottom" :min="0" :max="35" />
      </a-form-item>
    </a-modal>

    <a-button v-if="!embedded" type="primary" @click="exportToPDF" :loading="exportingPdf" :disabled="referenceUnsupported" id="export-button">导出PDF</a-button>
    <a-button v-if="!embedded" type="primary" @click="exportToWord" :loading="exportingWord" :disabled="referenceUnsupported">导出Word</a-button>
    </div>
  </div>
  <a-modal v-model:open="compareOpen" title="选择专业版式" :width="1320" :footer="null"><TemplateComparison @selected="compareOpen = false" /></a-modal>
  <a-alert v-if="referenceUnsupported" type="warning" show-icon message="当前后台尚不支持参考布局导出，请重启项目后台后刷新页面。" />
  <div v-if="isProfessional(currentTemplate) && overflowAdvice" class="overflow-advice">{{ overflowAdvice }}</div>
  <div v-if="isProfessional(currentTemplate)" class="professional-canvas" ref="resumePreview">
    <div class="paper-stage" :style="{ height: `${state.contentHeight * state.scale + 36}px`, minWidth: `${794 * state.scale + 36}px` }"><ProfessionalRenderer ref="professionalPaper" class="resume-content" :style="{ transform: `translateX(-50%) scale(${state.scale})`, transformOrigin: 'top center', top: '18px', position: 'absolute' }" @edit="focusProject" @fit="count => resumeStore.career.singleProjectCount = count" /></div>
  </div>
  <div v-else class="preview" ref="resumePreview" @mousedown="startDragging" @wheel.prevent="handleZoom">
    <div class="resume-content" :style="contentStyle">
      <!-- 动态渲染当前选中的模板组件（自定义模板额外传 config） -->
      <component :is="currentComponent" :colorShades="colorShades" :customConfig="customConfig" @edit="focusProject" />
    </div>
  </div>
  </div>
</template>

<script lang="ts" setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount, nextTick, watch, defineAsyncComponent, type ComponentOptions } from "vue";
import { getTemplates } from "../../../utils/getTemplates";
import type { Template } from "../../../types/template";
import { useResumeStore } from "../../../store";
import { generateColorShades } from "../../../utils/colorUtils";
import { exportElementToPdf, A4_W } from "../../../utils/exportPdf";
import { createApp } from 'vue';
import { storeToRefs } from 'pinia'
import { message } from "ant-design-vue";
import ProfessionalRenderer from '../../../template/professional/index.vue';
import TemplateComparison from './TemplateComparison.vue';
import { isProfessional } from '../../../utils/projectStructure';
const compareOpen = ref(false), pageCheck = ref('预计 1 页'), overflowAdvice = ref('');
const exportingPdf = ref(false);
const toolbar = ref<HTMLElement | null>(null);
function focusProject(id: number) { window.dispatchEvent(new CustomEvent('resume:focus-project', { detail: id })); }
// 主题色部分功能
const resumeStore = useResumeStore();
const embedded = window.parent !== window;
async function onCommand(event:Event) {
  const action=(event as CustomEvent).detail;
  if (!['pdf','word'].includes(action) || exportingPdf.value || exportingWord.value) return;
  if (referenceUnsupported.value) {message.error('当前后台尚不支持参考布局导出，请重启后刷新');return;}
  window.parent.postMessage({type:'pm:resume-command-state',busy:true},location.origin);
  try { await resumeStore.flushSync(); await (action==='pdf'?exportToPDF():exportToWord()); }
  catch {message.error('简历保存失败，请重试');}
  finally { window.parent.postMessage({type:'pm:resume-command-state',busy:false},location.origin); }
}
const professionalPaper = ref<{ settle: () => Promise<void> } | null>(null);
const { resumeSetting } = storeToRefs(resumeStore);
const themeColor1 = computed({
  get: () => resumeSetting.value.themeColor1,
  set: (val) => resumeStore.updateResumeSetting({ themeColor1: val })
})
const themeColor2 = computed({
  get: () => resumeSetting.value.themeColor2,
  set: (val) => resumeStore.updateResumeSetting({ themeColor2: val })
});
const fontSize = computed({
  get: () => resumeSetting.value.fontSize,
  set: (val) => resumeStore.updateResumeSetting({ fontSize: val })
})

const sectionSpacing = computed({
  get: () => resumeSetting.value.sectionSpacing,
  set: (val) => resumeStore.updateResumeSetting({ sectionSpacing: val })
})

const paragraphSpacing = computed({
  get: () => resumeSetting.value.paragraphSpacing,
  set: (val) => resumeStore.updateResumeSetting({ paragraphSpacing: val })
})
// 当前选中的模板ID
const currentTemplate = computed({
  get: () => resumeSetting.value.currentTemplate,
  set: (val) => resumeStore.updateResumeSetting({ currentTemplate: val })
})
const referenceBackendReady = ref<boolean | null>(null);
const referenceUnsupported = computed(() => currentTemplate.value === 'pro-reference' && referenceBackendReady.value === false);
watch(currentTemplate, async value => {
  if (value !== 'pro-reference' || referenceBackendReady.value !== null) return;
  try {
    const r = await fetch('/api/resume/capabilities');
    referenceBackendReady.value = r.ok && (await r.json()).professional_variants?.includes('reference') === true;
  } catch { referenceBackendReady.value = false; }
}, { immediate:true });
watch(() => [resumeStore.career.pageMode, currentTemplate.value], () => {
  if (resumeStore.career.pageMode === 'single' && !isProfessional(currentTemplate.value)) resumeStore.updateResumeSetting({ currentTemplate: 'pro-compact' });
}, { immediate: true });
// 左右页边距
const padding_left_right = computed({
  get: () => resumeSetting.value.padding_left_right,
  set: (val) => resumeStore.updateResumeSetting({ padding_left_right: val })
})
//  上下页边距
const padding_top_bottom = computed({
  get: () => resumeSetting.value.padding_top_bottom,
  set: (val) => resumeStore.updateResumeSetting({ padding_top_bottom: val })
})
// 生成的色阶对象
const colorShades = ref(generateColorShades(resumeSetting.value.themeColor1));
// 主题色变化（含切换简历后装载新配色）时重新生成色阶
watch(() => resumeSetting.value.themeColor1, (c) => {
  colorShades.value = generateColorShades(c);
});

// 多模板切换部分功能
// 动态导入所有模板组件
const templateModules = import.meta.glob('../../../template/**/index.vue');
// 自定义模板（导入的模板包 / 简历生成的模板）统一由通用渲染器渲染
import CustomRenderer from "../../../template/custom/index.vue";
// 模板列表
const templates = ref<Template[]>([]);
// 当前渲染的组件
const currentComponent = ref();
// 自定义模板的样式配置（来自后端 /api/resume/templates/{id}）
const customConfig = ref<Record<string, any> | null>(null);

onMounted(async () => {
  try {
    templates.value = await getTemplates();
    // 如果有已选中的模板，则恢复
    if (currentTemplate.value) {
      loadCurrentTemplate();
    } else {
      // 如果没有已选中的模板，则默认选中第一个
      currentTemplate.value = templates.value[0].id;
      loadCurrentTemplate();
    }
  } catch (error) {
    console.error('获取模板列表失败:', error);
  }
});

// 监听当前简历模板的变化，以加载对应的组件
watch(currentTemplate, (newId) => {
  handleTemplateChange(newId);
});

// 处理模板切换
const handleTemplateChange = (id: String | null) => {
  if (!id) return;
  const selectedTemplate = templates.value.find(t => t.id === id);
  if (selectedTemplate) {
    currentTemplate.value = selectedTemplate.id;
    loadCurrentTemplate();
  }
};

// 自定义模板 ID 以 custom- 开头（后端 data/resume_templates/<id>）
const isCustomId = (id: string) => id.startsWith('custom-');

// 加载当前选中的模板组件
const loadCurrentTemplate = () => {
  const id = String(currentTemplate.value || '');
  if (isProfessional(id)) { customConfig.value = null; currentComponent.value = ProfessionalRenderer; return; }
  if (isCustomId(id)) {
    loadCustomTemplate(id);
    return;
  }
  const selectedTemplate = templates.value.find(t => t.id === currentTemplate.value);
  if (selectedTemplate?.folderPath) {
    const folderName = selectedTemplate.folderPath;
    if (!folderName) {
      console.error('模板路径错误:', selectedTemplate.folderPath);
      currentTemplate.value = templates.value[0].id;
      loadCurrentTemplate();
      return;
    }
    const importPath = `../../../template/${folderName}/index.vue`;
    const importFunc = templateModules[importPath];
    if (importFunc) {
      customConfig.value = null;
      currentComponent.value = defineAsyncComponent(() => importFunc() as Promise<typeof import('*.vue')['default']>);
    } else {
      currentTemplate.value = templates.value[0].id;
      loadCurrentTemplate();
      console.error(`未找到路径为 ${importPath} 的组件`);
    }
  }
};

// 加载自定义模板：组件固定为通用渲染器，配置从后端取
const loadCustomTemplate = async (id: string) => {
  currentComponent.value = CustomRenderer;
  try {
    const r = await fetch(`/api/resume/templates/${id}`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const j = await r.json();
    customConfig.value = j?.config || null;
  } catch (e) {
    console.warn('加载自定义模板配置失败，使用默认样式:', e);
    customConfig.value = null;
  }
};

// 弹框
let open = ref(false);
const resumeSettingClick = () => {
  open.value = true;
}

const resumeSettingClickOK = () => {
  open.value = false;
  message.success('设置成功');
}

// 导出简历为 PDF（合规分页：智能找空白切页 + 页边距 + 页眉页码；单页不启用）
const exportToPDF = async () => {
  if (exportingPdf.value) return;
  exportingPdf.value = true;
  if (isProfessional(currentTemplate.value)) {
    try {
      await professionalPaper.value?.settle();
      const r = await fetch('/api/resume/export/pdf', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ data: JSON.parse(JSON.stringify(resumeStore.$state)), variant: String(currentTemplate.value).replace('pro-', '') }) });
      if (!r.ok) { const j = await r.json(); throw new Error(j.detail || 'PDF 导出失败'); }
      const url = URL.createObjectURL(await r.blob()); const a = document.createElement('a'); a.href = url; a.download = `简历-${resumeStore.personalInfo.name || 'export'}.pdf`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); message.success('已导出可搜索文字的 PDF');
    } catch (e: any) { message.error(e.message || 'PDF 导出失败'); }
    finally { exportingPdf.value = false; }
    return;
  }
  await nextTick();
  // 创建一个新的容器来渲染简历内容，宽度固定为 A4 内容宽
  const tempContainer = document.createElement("div");
  tempContainer.style.position = "absolute";
  tempContainer.style.top = "-9999px";
  document.body.appendChild(tempContainer);

  const content = document.createElement("div");
  content.classList.add("resume-content");
  content.style.width = `${A4_W}px`;

  const mountComponent = async (): Promise<{ app?: ReturnType<typeof createApp>; component: ComponentOptions }> => {
    const id = String(currentTemplate.value || '');
    if (isCustomId(id)) {
      const app = createApp(CustomRenderer, {
        colorShades: colorShades.value,
        customConfig: customConfig.value,
      });
      app.mount(content);
      return { app, component: CustomRenderer as unknown as ComponentOptions };
    }
    const selectedTemplate = templates.value.find(t => t.id === currentTemplate.value);
    const importPath = `../../../template/${selectedTemplate?.folderPath}/index.vue`;
    const importFunc = templateModules[importPath];
    if (!importFunc) throw new Error(`未找到模板组件 ${importPath}`);
    const { default: Component } = await importFunc() as { default: ComponentOptions };
    const app = createApp(Component, { colorShades: colorShades.value });
    app.mount(content);
    return { app, component: Component };
  };

  try {
    const { app } = await mountComponent();
    tempContainer.appendChild(content);
    await nextTick();
    await new Promise(r => setTimeout(r, 400)); // 等字体/图片就绪
    const pi = resumeStore.personalInfo;
    await exportElementToPdf(content, {
      name: pi.name || '', position: pi.applicationPosition || '', phone: pi.phone || '',
    }, `简历-${pi.name || 'export'}.pdf`);
    app?.unmount();
    document.body.removeChild(tempContainer);
  } catch (e) {
    console.error('PDF 导出失败:', e);
    message.error('PDF 导出失败，请稍后重试');
    tempContainer.remove();
  } finally {
    exportingPdf.value = false;
  }
};

// 当前模板的版式描述：供后端 docx 生成时与 PDF 结构对齐（单/双栏、配色、侧栏板块、标题命名）
const templateStyleOf = () => {
  const id = String(currentTemplate.value || '');
  if (isProfessional(id)) return { layout: 'single', primary_color: '#111111', accent_color: '#333333', professional: id.replace('pro-', ''), section_titles: { skills: '专业技能', summary: '个人简介' } };
  if (isCustomId(id)) {
    const c = customConfig.value || {};
    return {
      layout: c.layout || 'single',
      primary_color: c.primary_color || resumeSetting.value.themeColor1,
      accent_color: c.accent_color || resumeSetting.value.themeColor2,
      section_titles: c.section_titles || {},
      sidebar_sections: c.sidebar_sections || ['skills', 'honors'],
    };
  }
  const doubleIds = new Set(['202505']);
  return {
    layout: doubleIds.has(id) ? 'double' : 'single',
    primary_color: resumeSetting.value.themeColor1,
    accent_color: resumeSetting.value.themeColor2,
    section_titles: {},
    sidebar_sections: doubleIds.has(id) ? ['education', 'skills', 'honors'] : ['skills', 'honors'],
  };
};

// 导出 Word：由本地后端 python-docx 生成真正的 .docx（结构与所选模板对齐 + 同套分页规则）
const exportingWord = ref(false);
const exportToWord = async () => {
  if (exportingWord.value) return;
  exportingWord.value = true;
  try {
    if (isProfessional(currentTemplate.value)) await professionalPaper.value?.settle();
    const r = await fetch('/api/resume/export/docx', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        data: JSON.parse(JSON.stringify(resumeStore.$state)),
        style: templateStyleOf(),
      }),
    });
    if (!r.ok) { const j = await r.json(); throw new Error(j.detail || 'Word 导出失败'); }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `简历-${resumeStore.personalInfo.name || 'export'}.docx`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    message.success('Word 已导出');
    if (r.headers.get('X-Resume-Pagination') === 'pdf-preflight') message.info('已按单页 PDF 检查内容；Word 分页受本机字体和软件影响，请在投递前查看页数');
  } catch (e: any) {
    console.error('Word 导出失败:', e);
    message.error(e.message || 'Word 导出失败，请稍后重试');
  } finally {
    exportingWord.value = false;
  }
};


// 简历预览拖拽事件功能
// 初始化函数，在组件挂载时调用
onMounted(() => {
  fitToPage();
  window.addEventListener("resize", fitToPage);
  window.addEventListener('resume:command',onCommand);
});
// 获取预览容器的引用
const resumePreview = ref<HTMLElement | null>(null);

// 定义拖拽和缩放的状态
const state = reactive({
  scale: 0.6,           // 当前缩放比例
  translateX: 0,      // 当前水平位移
  translateY: 0,      // 当前垂直位移
  dragging: false,    // 是否正在拖拽
  startX: 0,          // 拖拽起始的鼠标X坐标
  startY: 0,          // 拖拽起始的鼠标Y坐标
  previewWidth: 0,    // 预览容器宽度
  previewHeight: 0,   // 预览容器高度
  contentWidth: 0,    // 内容宽度
  contentHeight: 0,   // 内容高度
});

// 初始化预览和内容尺寸
const updateBounds = async () => {
  await nextTick(); // 确保 DOM 已更新
  if (resumePreview.value) {
    const container = resumePreview.value;
    const content = container.querySelector(".resume-content") as HTMLElement;
    if (content) {
      state.previewWidth = container.clientWidth;
      state.previewHeight = container.clientHeight;
      state.contentWidth = content.offsetWidth;
      state.contentHeight = content.offsetHeight;
      const sheet = (content.matches('.pro-resume') ? content : content.querySelector('.pro-resume')) as HTMLElement | null;
      if (sheet) {
        const last = sheet.lastElementChild as HTMLElement | null;
        const style = getComputedStyle(sheet);
        const bottom = parseFloat(style.paddingBottom), top = parseFloat(style.paddingTop);
        const actual = last ? (last.getBoundingClientRect().bottom - sheet.getBoundingClientRect().top) / state.scale + bottom : 0;
        const pages = Math.max(1, Math.ceil((actual - top - bottom) / (1123 - top - bottom)));
        pageCheck.value = `预计 ${pages} 页`;
        overflowAdvice.value = pages > 1 ? '内容超过一页：可选择紧凑专业版、精简长要点，或在编辑区取消次要项目。正文保持可读大小。' : '';
      }

      limitTranslation();
    }
  }
};
watch(() => [resumeStore.$state, currentComponent.value], () => updateBounds(), { deep: true });
async function fitToPage() { await nextTick(); await updateBounds(); if (resumePreview.value && isProfessional(currentTemplate.value)) { state.scale = Math.max(.25, Math.min(.92, (resumePreview.value.clientWidth - 36) / 794)); } }
watch(currentTemplate, fitToPage);

// 缩放处理函数
const handleZoom = (event: WheelEvent) => {
  const zoomSpeed = 0.1; // 缩放速度
  const oldScale = state.scale; // 记录旧的缩放比例

  if (event.deltaY < 0) {
    // 放大，限制最大缩放比例为3倍
    state.scale = Math.min(state.scale + zoomSpeed, 3);
  } else {
    // 缩小，限制最小缩放比例为0.2倍
    state.scale = Math.max(state.scale - zoomSpeed, 0.2);
  }

  // 计算鼠标在容器中的位置偏移
  const rect = resumePreview.value?.getBoundingClientRect();
  if (rect) {
    const offsetX = event.clientX - rect.left - rect.width / 2 - state.translateX;
    const offsetY = event.clientY - rect.top - rect.height / 2 - state.translateY;
    // 根据新的缩放比例调整位移，保持缩放中心在鼠标位置
    state.translateX -= (offsetX / oldScale) * (state.scale - oldScale);
    state.translateY -= (offsetY / oldScale) * (state.scale - oldScale);
  }

  // 更新内容尺寸和预览尺寸
  updateBounds();
};

// 限制拖动范围，确保至少 10% 的内容在预览区域内
const limitTranslation = () => {
  // 计算缩放后的内容尺寸
  const scaledContentWidth = state.contentWidth * state.scale;
  const scaledContentHeight = state.contentHeight * state.scale;

  // 计算至少 10% 的内容需要保持可见
  const minVisibleX = scaledContentWidth * 0.1 / 2;
  const minVisibleY = scaledContentHeight * 0.1 / 2;

  // 计算预览容器的边界
  const previewLeft = -state.previewWidth / 1.2 + minVisibleX;
  const previewRight = state.previewWidth / 1.2 - minVisibleX;
  const previewTop = -state.previewHeight / 1.2 + minVisibleY;
  const previewBottom = state.previewHeight / 1.2 - minVisibleY;

  // 确保平移不会超过边界
  state.translateX = Math.min(previewRight, Math.max(state.translateX, previewLeft));
  state.translateY = Math.min(previewBottom, Math.max(state.translateY, previewTop));
};

// 开始拖拽
const startDragging = (event: MouseEvent) => {
  if ((event.target as HTMLElement).closest('.pro-project')) return;
  event.preventDefault(); // 防止选中文本等行为
  state.dragging = true;
  state.startX = event.pageX - state.translateX;
  state.startY = event.pageY - state.translateY;

  // 绑定全局的鼠标移动和松开事件
  document.addEventListener("mousemove", onDragging);
  document.addEventListener("mouseup", stopDragging);
};

// 拖拽中
const onDragging = (event: MouseEvent) => {
  if (state.dragging) {
    // 更新位移
    state.translateX = event.pageX - state.startX;
    state.translateY = event.pageY - state.startY;
    // 限制位移范围
    limitTranslation();
  }
};

// 停止拖拽
const stopDragging = () => {
  state.dragging = false;
  limitTranslation();
  // 移除全局的鼠标移动和松开事件
  document.removeEventListener("mousemove", onDragging);
  document.removeEventListener("mouseup", stopDragging);
};

// .resume-content 容器样式
const contentStyle = computed(() => ({
  // 应用平移和缩放
  transform: `translate(-50%, -50%) translate(${state.translateX}px, ${state.translateY}px) scale(${state.scale})`,
  // 设置缩放中心为内容中心
  transformOrigin: "center center",
  // 拖拽时改变鼠标样式
  cursor: state.dragging ? "grabbing" : "grab",
  // 提升性能
  willChange: "transform",
  // 平滑过渡效果
  transition: state.dragging ? "none" : "transform 0.2s ease",
}));



// 组件销毁前移除事件监听
onBeforeUnmount(() => {
  window.removeEventListener("resize", fitToPage);
  window.removeEventListener('resume:command',onCommand);
});
</script>

<style scoped>
/* 导入外部css */
@import '../styles/styles.css';
.resume-preview-workbench { height:100%; display:flex; flex-direction:column; min-height:0; }
.page-check { font-size:12px; color:#8b8790; white-space:nowrap; }
.overflow-advice { flex:none; padding:8px 12px; background:#fff8eb; color:#8a652a; border-bottom:1px solid #f2dfbe; font-size:12px; }
.setting { position:relative; top:auto; left:auto; flex:none; min-height:50px; flex-wrap:wrap; gap:8px; justify-content:space-between; z-index:4; box-shadow:0 2px 10px #00000006; background:#fffdfb; padding:8px 12px; border-bottom:1px solid #f1e8dc; }
.preview-controls, .preview-actions { display:flex; align-items:center; gap:7px; flex-wrap:wrap; }
.preview-actions { margin-left:auto; }
.template-quick-select { width:152px; }
.setting :deep(.ant-btn) { font-size:13px; padding:4px 10px; }
.setting :deep(.ant-btn-group .ant-btn) { padding:4px 9px; }
.professional-canvas { position:relative; flex:1; min-height:0; overflow:auto; background:linear-gradient(135deg,#f5f3ee,#eeede9); scrollbar-width:thin; }
.preview { flex:1; min-height:0; height:auto; }
.paper-stage { position:relative; min-height:100%; }
.professional-canvas .resume-content { box-shadow:0 3px 18px #00000018; }
@media (max-width:540px) {
  .setting { padding:8px; }
  .preview-controls, .preview-actions { gap:5px; }
  .preview-actions { margin-left:0; }
  .setting :deep(.ant-btn) { padding:4px 8px; }
}
</style>
