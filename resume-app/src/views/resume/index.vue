<!-- 父组件代码 -->
<template>
  <div class="resume resume-workbench"><input ref="importInput" type="file" accept="application/json,.json" hidden @change="importFile">

    <!-- 左侧简历内容编辑组件 -->
    <div class="left">
      <div v-if="!embedded" class="btn-group">
        <!-- 预览填充 -->
        <a-popconfirm title="填充会覆盖当前数据，确定吗？" ok-text="确定" cancel-text="取消" @confirm="resumeStore.autoFillData">
          <template #icon><question-circle-outlined style="color: red" /></template>
          <a-button type="primary" ghost>
            <eye-outlined />
            预览填充
          </a-button>
        </a-popconfirm>

        <!-- 清空数据 -->
        <a-popconfirm title="确定要清空当前简历数据吗？" ok-text="清空" cancel-text="取消" @confirm="resumeStore.clearData">
          <template #icon><warning-outlined style="color: red" /></template>
          <a-button danger>
            <delete-outlined />
            清空数据
          </a-button>
        </a-popconfirm>

        <!-- 导出数据 -->
        <a-button type="default" @click="resumeStore.exportData">
          <download-outlined />
          导出JSON
        </a-button>

        <!-- 导入按钮 -->
        <a-upload v-model:fileList="fileList" :beforeUpload="handleFileUpload" :showUploadList="false"
          accept="application/json">
          <a-button type="dashed">
            <upload-outlined />
            导入JSON
          </a-button>
        </a-upload>
      </div>

      <div class="editor-layout"><nav v-if="embedded" class="editor-module-nav" aria-label="简历板块"><button v-for="[key,label,icon] in modules" :key="key" :class="{active:activeModule===key}" @click="focusModule(key)"><span>{{ icon }}</span>{{ label }}</button><button @click="focusSettings">••• 更多板块</button></nav><resumeEdit /></div>
      <!-- 底部致谢：界面展示已移除，来源致谢保留在此注释与本仓库 README —— 项目基于开源项目 AIResume（github.com/weidong-repo/AIResume）改造 -->
    </div>
    <!-- 右侧简历展示组件 -->
    <div class="right">
      <resumePreview />
    </div>
  </div>
</template>

<script setup lang="ts">
import resumeEdit from './components/resumeEdit.vue';
import resumePreview from './components/resumePreview.vue';
import { useResumeStore } from "../../store/useResumeStore";
import { UploadOutlined } from '@ant-design/icons-vue';
import { message, Modal } from "ant-design-vue";
import type { UploadProps } from "ant-design-vue";
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue';
import { sectionTitle, sectionVisible } from '../../utils/referenceLayout';
const resumeStore = useResumeStore();
const embedded = window.parent !== window;
const activeModule = ref('personalInfo');
const modules = computed(()=>resumeStore.sectionOrder.filter(key=>sectionVisible(resumeStore.$state,key)).filter(key=>!['workExperience','honors','summary'].includes(key) || (key==='summary' ? !!resumeStore.summary : (resumeStore[key as 'workExperience'|'honors']?.length || 0)>0)).map(key=>[key,key==='personalInfo'?'个人信息':sectionTitle(resumeStore.$state,key),({personalInfo:'●',education:'◆',projects:'▱',skills:'▥',honors:'★',workExperience:'▣',summary:'▤'} as Record<string,string>)[key] || '▤']));
async function focusModule(key:string) {
  activeModule.value=key;
  const el=document.querySelector(`[data-module="${CSS.escape(key)}"]`);
  if (el?.querySelector('.ant-collapse-header[aria-expanded="false"]')) (el.querySelector('.ant-collapse-header') as HTMLElement).click();
  await nextTick(); el?.scrollIntoView({block:'start',behavior:'smooth'});
}
function focusSettings() { const el = document.querySelector('.editor-settings') as HTMLDetailsElement; el.open=true; el.scrollIntoView({block:'start',behavior:'smooth'}); }
const importInput = ref<HTMLInputElement|null>(null);
function importFile(event:Event) {const input=event.target as HTMLInputElement;if(input.files?.[0])handleFileUpload(input.files[0]);input.value='';}
function command(event:Event) {
  const action=(event as CustomEvent).detail;
  if (action==='export-json') resumeStore.exportData();
  if (action==='import-json') importInput.value?.click();
  if (action==='sample') Modal.confirm({title:'填充会覆盖当前数据，确定吗？',okText:'确定',cancelText:'取消',onOk:()=>resumeStore.autoFillData()});
  if (action==='clear') Modal.confirm({title:'确定要清空当前简历数据吗？',okText:'清空',cancelText:'取消',okButtonProps:{danger:true},onOk:()=>resumeStore.clearData()});
}
onMounted(()=>window.addEventListener('resume:command',command));
onBeforeUnmount(()=>window.removeEventListener('resume:command',command));
const fileList = ref<UploadProps["fileList"]>([]);

// 处理文件上传
const handleFileUpload = (file: File) => {
  if (file.type !== "application/json") {
    message.error("请上传 JSON 文件！");
    return false;
  }
  resumeStore.importData(file);
  // 清空 fileList，避免重复上传不触发事件
  fileList.value = [];
  return false;
};
</script>

<style scoped>
.resume {
  display: grid;
  grid-template-columns: minmax(0, 48%) minmax(0, 52%);
  grid-template-rows: minmax(0, 1fr);
  flex: 1;
  min-height: 0;
  overflow: hidden;
  background: #fffdf9;
}

.left {
  min-width: 0;
  height: 100%;
  background-color: var(--bg-color);
  transition: all 0.3s;
  font-family: 'Microsoft YaHei', Arial, sans-serif;
  display: flex;
  flex-direction: column;
  /* 改为纵向布局 */
}

.right {
  min-width: 0;
  min-height: 0;
  height: 100%;
  position: relative;
  overflow: hidden;
  border-left: 1px solid #f0e5d7;
}

.btn-group {
  min-height: 50px;
  padding: 8px 14px;
  display: flex;
  justify-content: flex-start;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  background-color: var(--bg-color);
  flex-shrink: 0;
  border-bottom: 1px solid #f1e8dc;
  /* 防止按钮组被压缩 */
}

/* 让编辑区域占满剩余空间并添加滚动 */
:deep(.resume-edit) {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}
@media (max-width: 960px) {
  .resume { display: flex; flex-direction: column; overflow-y: auto; }
  .left { flex: none; height: 620px; }
  .right { flex: none; height: 100%; border-left: 0; border-top: 1px solid #f0e5d7; }
}
@media (max-width: 540px) {
  .btn-group { padding: 8px; gap: 6px; }
  .left { height: 580px; }
}
</style>
