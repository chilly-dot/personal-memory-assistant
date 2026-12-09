<template>
  <a-collapse v-model:activeKey="activeKey" class="personal-info-collapse">
    <a-collapse-panel key="1" header="个人信息" class="personal-info-panel">
      <div class="personal-fields">
        <label>姓名<a-input v-model:value="personalInfo.name" placeholder="请输入姓名" /></label>
        <label>求职意向<a-input v-model:value="personalInfo.applicationPosition" placeholder="应聘岗位" /></label>
        <label class="personal-photo">个人照片<a-upload :show-upload-list="false" :before-upload="beforeUpload" accept="image/png,image/jpeg"><img :src="personalInfo.avatar || '/static/assets/photo-placeholder.svg'" alt="个人照片预览"><small>{{ personalInfo.avatar ? '更换照片' : '上传照片' }}</small></a-upload><button v-if="personalInfo.avatar" type="button" class="photo-remove" @click="personalInfo.avatar=''">移除照片</button></label>
        <label>电话<a-input v-model:value="personalInfo.phone" placeholder="请输入联系电话" /></label>
        <label>邮箱<a-input v-model:value="personalInfo.email" placeholder="请输入电子邮箱" /></label>
      </div>
      <details class="personal-optional"><summary>更多个人信息与显示字段</summary><div class="personal-extra-grid">
        <label>所在大学<a-input v-model:value="personalInfo.university" placeholder="所在大学" /></label>
        <label>专业<a-input v-model:value="personalInfo.major" placeholder="专业" /></label>
        <label>政治面貌<a-select v-model:value="personalInfo.politicalStatus" :options="politicalOptions" allowClear /></label>
        <label>性别<a-select v-model:value="personalInfo.gender" :options="genderOptions" allowClear /></label>
        <label>年龄<a-input v-model:value="personalInfo.age" placeholder="年龄" /></label>
        <label>个人网站<a-input v-model:value="personalInfo.website" placeholder="个人网站" /></label>
        <label>出生年月<a-input v-model:value="personalInfo.birthDate" placeholder="例如：2004.06" /></label>
        <label>籍贯<a-input v-model:value="personalInfo.hometown" placeholder="籍贯" /></label>
        <label>微信<a-input v-model:value="personalInfo.wechat" placeholder="微信号（可选）" /></label>
      </div></details>
    </a-collapse-panel>
  </a-collapse>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue';
import { useResumeStore } from '../../../store';
import { message, Upload } from 'ant-design-vue';

// 默认展开
const activeKey = ref<string[]>(['1']);

// 获取 store 实例
const resumeStore = useResumeStore();
const personalInfo = computed(() => resumeStore.personalInfo);

// 政治面貌和性别选项
const politicalOptions = [
  { label: '中共党员', value: '中共党员' },
  { label: '中共预备党员', value: '中共预备党员' },
  { label: '共青团员', value: '共青团员' },
  { label: '群众', value: '群众' },
  { label: '其他', value: '其他' }
];
const genderOptions = [
  { label: '男', value: '男' },
  { label: '女', value: '女' },
  { label: '其他', value: '其他' }
];

// 上传头像前的验证
const beforeUpload = async (file: File) => {
  const isJpgOrPng = file.type === 'image/jpeg' || file.type === 'image/png';
  const isLt2M = file.size / 1024 / 1024 < 2;
  if (!isJpgOrPng || !isLt2M) { message.warning('请选择小于 2MB 的 JPG 或 PNG 头像'); return Upload.LIST_IGNORE; }
  const target = personalInfo.value;
  const url = URL.createObjectURL(file);
  try {
    const image = new Image(); image.src = url; await image.decode();
    if (image.width * image.height > 20000000) throw new Error('头像尺寸过大');
    const canvas = document.createElement('canvas'); canvas.width = 300; canvas.height = 400;
    const ctx = canvas.getContext('2d')!;
    const scale = Math.max(300 / image.width, 400 / image.height);
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, 300, 400);
    ctx.drawImage(image, (300 - image.width * scale) / 2, (400 - image.height * scale) / 2, image.width * scale, image.height * scale);
    if (personalInfo.value === target) target.avatar = canvas.toDataURL('image/png');
  } catch { message.error('无法读取头像，请选择有效的 JPG 或 PNG 图片'); }
  finally { URL.revokeObjectURL(url); }
  return false;
};

// 监听 store 的变化，保存到 localStorage
watch(
  () => resumeStore.$state,
  () => {
    resumeStore.saveToLocalStorage();
  },
  { deep: true }
);
</script>

<style scoped>
.personal-info-collapse {
  margin: 0 auto;
  max-width: 800px;
  font-family: 'zql';
  background-color: var(--color-7);
}


.personal-info-space {
  font-family: 'zql';
}



.avatar-wrapper {
  display: flex;
  align-items: center;
  gap: 16px;
}

.avatar {
  width: 100px;
  height: 100px;
  object-fit: cover;
  border-radius: 8px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
  margin-bottom: 8px;
}

.upload-area {
  text-align: center;
  color: #999;
  border: 1px dashed #d9d9d9;
  border-radius: 8px;
  padding: 16px;
  cursor: pointer;
  width: 100px;
  height: 100px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  margin-bottom: 0px;
}

.ant-upload {
  margin-bottom: 0px !important;
}
</style>
