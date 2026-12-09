<template>
  <header v-show="!embedded" class="navbar">
    <!-- 多简历切换器：与导航同视觉家族 -->
    <a-dropdown :trigger="['click']" @openChange="refreshSwitcher">
      <button type="button" class="resume-switcher" title="切换 / 管理简历">
        📄 <span class="sw-name">{{ embedded ? '管理版本' : resumeMeta.currentName }}</span>
        <down-outlined class="sw-arrow" />
      </button>
      <template #overlay>
        <a-menu>
          <a-menu-item v-for="r in (embedded ? [] : resumeMeta.list)" :key="r.id" @click="resumeMeta.switchTo(r.id).catch(() => {})">
            <span class="mi-name">{{ r.name }}</span>
            <check-outlined v-if="r.id === resumeMeta.currentId" class="mi-check" />
          </a-menu-item>
          <a-menu-divider v-if="!embedded" />
          <a-menu-item @click="openCreate">➕ 新建简历</a-menu-item>
          <a-menu-item @click="openRename">✏️ 重命名当前简历</a-menu-item>
          <a-menu-item danger :disabled="resumeMeta.list.length <= 1" @click="openDelete">🗑 删除当前简历</a-menu-item>
        </a-menu>
      </template>
    </a-dropdown>

    <nav>
      <ul>
        <li><router-link to="/">
            <SvgIcon iconName="resume" />
            简历制作
          </router-link></li>
        <li ref="templateStore"><router-link to="/template">
            <SvgIcon iconName="templateStore" />
            模板市场
          </router-link></li>
        <li><router-link to="/aiDeep">
            <SvgIcon iconName="ai" />
            经历深挖
          </router-link></li>
      </ul>
    </nav>
    <div v-if="!embedded" class="draft-box" ref="draftBtn">
      <a-button type="primary" class="draft-btn" @click="onDraftConfirm">🪪 按岗位生成简历</a-button>
    </div>
  </header>
  <RoleResumeModal />
  <a-modal v-model:open="managerOpen" title="管理版本" :footer="null"><p>当前版本：{{ resumeMeta.currentName }}</p><a-space><a-button @click="managerOpen=false; openCreate()">新建简历</a-button><a-button @click="managerOpen=false; openRename()">重命名</a-button><a-button danger :disabled="resumeMeta.list.length <= 1" @click="managerOpen=false; openDelete()">删除版本</a-button></a-space></a-modal>

  <!-- 新建 / 重命名 / 删除 简历 -->
  <a-modal v-model:open="createOpen" title="新建简历" ok-text="创建" cancel-text="取消" @ok="doCreate">
    <a-input v-model:value="createName" placeholder="简历名称，如：工程线 / 算法线" :maxlength="20"
      @pressEnter="doCreate" />
  </a-modal>
  <a-modal v-model:open="renameOpen" title="重命名当前简历" ok-text="保存" cancel-text="取消" @ok="doRename">
    <a-input v-model:value="renameName" :maxlength="20" @pressEnter="doRename" />
  </a-modal>
  <a-modal v-model:open="deleteOpen" title="删除当前简历" ok-text="删除" :ok-button-props="{ danger: true }"
    cancel-text="取消" @ok="doDelete">
    <p>确定删除「{{ resumeMeta.currentName }}」？删除后不可恢复（如已备份可用备份找回）。</p>
  </a-modal>

  <!-- 漫游式引导 -->
  <a-tour v-model:open="tourOpen" :steps="tourSteps" :mask="true" :next-button-props="{ children: '下一步' }"
    :prev-button-props="{ children: '上一步' }" :finish-button-props="{ children: '完成' }" @finish="handleFinish"
    @close="handleFinish" />
</template>

<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from "vue";
import { message } from "ant-design-vue";
import { DownOutlined, CheckOutlined } from "@ant-design/icons-vue";
import SvgIcon from '../SvgIcon.vue';
import RoleResumeModal from '../RoleResumeModal.vue';
import { useResumeStore } from "../../store/useResumeStore";
import { useResumeMeta } from "../../store/useResumeMeta";
import type { TourProps } from 'ant-design-vue';

const store = useResumeStore();
const resumeMeta = useResumeMeta();
const embedded = window.parent !== window;
const managerOpen = ref(false);
const onCommand = (event: Event) => { if ((event as CustomEvent).detail === 'manage') managerOpen.value=true; };
onMounted(()=>window.addEventListener('resume:command',onCommand));
onBeforeUnmount(()=>window.removeEventListener('resume:command',onCommand));
function changed(action: string, jobId = (window as any).pmCareerJobId || '') {
  if (embedded) window.parent.postMessage({type: 'pm:resume-mutated', action, resumeId: resumeMeta.currentId, jobId}, location.origin);
}
async function refreshSwitcher(open: boolean) {
  if (!open) return;
  try { await resumeMeta.refreshList(); }
  catch { message.error('获取简历列表失败，请重试'); }
}
const templateStore = ref(null);
const draftBtn = ref(null);
const tourOpen = ref(false); // 控制引导是否打开

async function onDraftConfirm() {
  window.dispatchEvent(new Event('resume:role-plan'));
}

// ── 简历管理 ──
const createOpen = ref(false);
const createName = ref('');
const renameOpen = ref(false);
const renameName = ref('');
const deleteOpen = ref(false);

function openCreate() {
  createName.value = `简历 ${resumeMeta.list.length + 1}`;
  createOpen.value = true;
}
async function doCreate() {
  const name = createName.value.trim();
  if (!name) { message.warning('请填写简历名称'); return; }
  try {
    const jobId = (window as any).pmCareerJobId || '';
    await resumeMeta.createResume(name);
    changed('created', jobId);
    createOpen.value = false;
    message.success(`已创建「${name}」并切换`);
  } catch (e) {
    console.error(e);
    message.error('创建失败，请稍后重试');
  }
}
function openRename() {
  renameName.value = resumeMeta.currentName;
  renameOpen.value = true;
}
async function doRename() {
  const name = renameName.value.trim();
  if (!name) { message.warning('请填写简历名称'); return; }
  try {
    await resumeMeta.renameResume(resumeMeta.currentId, name);
    changed('renamed');
    renameOpen.value = false;
    message.success('已重命名');
  } catch (e) {
    console.error(e);
    message.error('重命名失败，请稍后重试');
  }
}
function openDelete() { deleteOpen.value = true; }
async function doDelete() {
  try {
    const name = resumeMeta.currentName;
    await resumeMeta.removeResume(resumeMeta.currentId);
    changed('deleted');
    deleteOpen.value = false;
    message.success(`已删除「${name}」`);
  } catch (e: any) {
    message.error(e?.message || '删除失败');
  }
}

const tourSteps: TourProps['steps'] = [
  {
    title: "从记忆库生成初稿",
    description: "填写具体岗位职责，检查素材取舍，再生成独立的岗位简历版本。",
    target: () => draftBtn.value,
  },
  {
    title: "选择模板",
    description: "然后进入模板市场，挑选适合你的简历模板。",
    target: () => templateStore.value,
  }
];



// 引导完成时的回调
const handleFinish = () => {
  tourOpen.value = false;
};

onMounted(() => {
  // 等后端数据水合完成再判断首访，否则老用户会误弹引导
  store.whenHydrated().then(() => {
    if (store.isFirstVisit) {
      tourOpen.value = true; // 开始引导
    }
  });
});
</script>

<style scoped>
/* 顶部四项（三个路由 + 生成初稿按钮）统一视觉系统：
   同高度 / 同字号 / 同圆角 / 同间距；初稿按钮以反白填充承担主视觉 */
.navbar {
  background: linear-gradient(110deg, #ffb73e, #ff9e2d);
  font-family: 'Microsoft YaHei', 'PingFang SC', system-ui, sans-serif;
  overflow: hidden;
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 18px;
  padding: 10px 16px;
  flex: none;
  flex-wrap: wrap;
}

.navbar nav ul {
  list-style-type: none;
  margin: 0;
  padding: 0;
  display: flex;
  gap: 6px;
}

.navbar nav ul li a,
.draft-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 44px;
  padding: 0 20px;
  border-radius: 10px;
  font-size: 16px;
  font-family: inherit;
  text-decoration: none;
  transition: all 0.22s;
  box-sizing: border-box;
}

.navbar nav ul li a {
  color: white;
  text-align: center;
}

.navbar nav ul li a:hover,
.navbar nav ul li a.router-link-active {
  background-color: #fff;
  color: #cf771f;
}

/* 简历切换器：与导航项同一视觉家族 */
.resume-switcher {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 44px;
  padding: 0 18px;
  border-radius: 10px;
  font-size: 16px;
  font-family: inherit;
  color: white;
  background: transparent;
  border: 1px solid rgba(255, 255, 255, 0.5);
  cursor: pointer;
  transition: all 0.22s;
  max-width: 260px;
}

.resume-switcher:hover {
  background-color: rgba(255, 255, 255, 0.22);
}

.sw-name {
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sw-arrow {
  font-size: 12px;
  opacity: 0.85;
}

.mi-name {
  display: inline-block;
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: middle;
}

.mi-check {
  color: var(--primary-color);
  margin-left: 10px;
}

.draft-btn {
  background-color: #ffffff !important;
  color: var(--primary-color) !important;
  font-weight: 700;
  border: none !important;
  box-shadow: 0 2px 6px rgba(92, 58, 14, 0.18);
}

.draft-btn:hover {
  background-color: var(--color-7) !important;
  color: var(--primary-color) !important;
}
@media (max-width: 1100px) {
  .navbar { justify-content: flex-start; gap: 8px; padding: 8px 12px; }
  .navbar nav ul li a, .draft-btn, .resume-switcher { font-size: 14px; height: 38px; padding: 0 12px; }
  .sw-name { max-width: 110px; }
}
@media (max-width: 540px) {
  .navbar { gap: 6px; }
  .navbar nav ul { gap: 2px; }
  .navbar nav ul li a, .draft-btn, .resume-switcher { padding: 0 8px; font-size: 13px; }
}
</style>
