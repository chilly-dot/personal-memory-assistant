<script setup lang="ts">
import { ref, nextTick, reactive } from "vue"
import { sendToQwenAIDialogue } from "../../../api/qwenAPI"
import type { DialogueHistory, AIDialogue } from "../../../types/aiDialogue"
import { marked } from 'marked';
import { inject, type Ref } from "vue";
import { InfoCircleFilled, SearchOutlined, CommentOutlined, SendOutlined, BulbFilled, FileTextFilled, TeamOutlined, QuestionCircleOutlined } from '@ant-design/icons-vue';
import { message as notice } from 'ant-design-vue';
import catNotes from '../../../assets/imgs/ai-deep/cat-notes.png';
import catCloud from '../../../assets/imgs/ai-deep/cat-cloud.png';
import { getCurrentResumeId } from '../../../store/currentResume';


const jd = inject<Ref<string>>("jd", ref(""));
const resumeProject = inject<Ref<string>>("resumeProject", ref(""));
const beginTour = inject<() => void>("beginTour");

const chatHistoryRef = ref<HTMLElement>();
const isLoading = ref(false);
// 用户选择是经历扩展还是模拟面试 true 为经历扩展，false 为模拟面试
const userChoose = ref<boolean>()
// 输入框中的信息
const message = ref<AIDialogue>({
  role: "user",
  content: ""
})
// 多轮聊天记录
const messages = ref<DialogueHistory>([])

//用户选择扩展还是模拟面试
const choose = (isExtend: boolean) => {
  if (isLoading.value) return;
  if (!isExtend && window.parent !== window) {
    window.parent.postMessage({type: 'pm:career-action', action: 'interview', resumeId: getCurrentResumeId()}, location.origin);
    return;
  }
  if (!resumeProject.value.trim()) {
    notice.warning('请先在右侧填写或选择一段经历，再开始交流。');
    return;
  }
  userChoose.value = isExtend;
  if (userChoose.value) {
    // 经历扩展
    messages.value.push({
      role: "system",
      content: "你是一个AI助手，请根据用户输入的岗位jd以及工作/项目经历进行深度优化，你的身份是一个简历优化师，你可以通过查看我的岗位jd和我的经历不断询问我问题，你是主导者，要主导本次对话，每轮对话都要根据我的简历主动提出问题等我回复你，然后你不断修改简历，然后帮我优化我的简历，如果简历有优化，请使用```resume   ```进行包裹！一行为一条内容"
    });
    message.value.role = "user";
    message.value.content = `您好，请读取我的这段项目/工作经历以及岗位jd！${'```resume' + resumeProject.value + ' ```'}  ${'```岗位jd' + jd.value + ' ```'} `;
    sendMessage();
  } else {
    // 模拟面试
    messages.value.push({
      role: "system",
      content: "你是一个AI面试官，请根据用户输入的岗位jd以及工作/项目经历进行深度的项目拷打，你可以通过查看我的岗位jd和我的经历不断询问我问题，可以适当沿着项目延申询问或者深挖项目，可以追问我。你是主导者，要主导本次对话，不断向我进行面试提问，尽量一次只提问一个问题，然后用户回复后可以接着追问或者另外从另一个方面进行提问。"
    });
    message.value.role = "user";
    message.value.content = `面试官，您好，请读取我的这段项目/工作经历以及岗位jd！${'```resume' + resumeProject.value + ' ```'}  ${'```岗位jd' + jd.value + ' ```'} `;
    sendMessage();
  }
}


const formatMessage = (content: string) => {
  // 过滤掉```resume  ```中的内容
  content = content.replace(/```resume[\s\S]*?```/g, "");
  content = content.replace(/```岗位jd[\s\S]*?```/g, "");
  return marked(content);
};
// 滚动到底部
const scrollToBottom = async () => {
  await nextTick();
  if (chatHistoryRef.value) {
    chatHistoryRef.value.scrollTop = chatHistoryRef.value.scrollHeight;
  }
};
// 是否结束面试
const end = ref(false);
// 发送信息给AI
const sendMessage = async () => {

  if (!message.value.content.trim() || isLoading.value || userChoose.value === undefined || userChoose.value === null) return;
  isLoading.value = true;
  message.value.content = message.value.content.trim();
  // 深拷贝
  let newMessage = JSON.parse(JSON.stringify(message.value));
  messages.value.push(newMessage);
  message.value.content = "";
  await scrollToBottom();
  try {
    await sendToQwenAIDialogue(messages.value, (responseText, isComplete) => {
      if (messages.value[messages.value.length - 1].role === 'user') {
        messages.value.push({ role: 'assistant', content: responseText });
      } else {
        messages.value[messages.value.length - 1].content = responseText;
      }
      // 如果是结尾，就输出```resume ```中ai优化后的内容到左侧输入框中
      if (isComplete) {
        let aiEnhanceText = messages.value[messages.value.length - 1].content;
        // 提取AI生成的 ```resume ... ``` 内的内容，填入用户右侧输入框中
        const match = aiEnhanceText.match(/```resume\s*([\s\S]*?)```/) ||
          aiEnhanceText.match(/```([\s\S]*?)```/);
        if (match) {
          aiEnhanceText = match[1].trim();
          resumeProject.value = aiEnhanceText;
          // 替换掉ai回复中的```resumt  ```信息
          messages.value[messages.value.length - 1].content = messages.value[messages.value.length - 1].content.replace(/```resume[\s\S]*?```/g, "`已自动填充进右侧输入框`");
        }
      }
      scrollToBottom();
    });
  } catch (error) {
    console.error("AI 处理失败:", error);
    messages.value.push({ role: "assistant", content: "AI 处理失败，请稍后再试。" });
  } finally {
    isLoading.value = false;
  }
}
const onComposerKeydown = (event: KeyboardEvent) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    sendMessage();
  }
};
const interviewResult = ref("");
const interviewResultScore = ref(0);
// 结束面试，获取面试结果
const endInterview = async () => {
  end.value = true;
  // 拷贝数组
  let newMessages = reactive(messages.value.map(item => ({
    ...item,  // 浅拷贝对象
  })));
  newMessages.push({ role: "user", content: "好的，结束面试了，满分100分的话给我一个客观的分数用```分数```包裹，例如```40```，另外你帮我总结一下我的面试情况，告诉我将来哪些地方可以加强，以及我在面试中的优点和不足的地方。你返回的内容不要出现markdown语法，直接换行序号分点就行。" });
  isLoading.value = true;
  try {
    await sendToQwenAIDialogue(newMessages, (responseText) => {
      //提取并且过滤掉```分数 ```包裹的内容，为分数
      const match = responseText.match(/```\s*([\s\S]*?)```/);
      if (match) {
        interviewResultScore.value = parseInt(match[1].trim());
        responseText = responseText.replace(/```[\s\S]*?```/g, "");
      }
      interviewResult.value = responseText;
      scrollToBottom();
    });
  } catch (error) {
    console.error("AI 处理失败:", error);
    messages.value.push({ role: "assistant", content: "AI 处理失败，请稍后再试。" });
  } finally {
    isLoading.value = false;
  }
}

//重新开始面试
const restart = () => {
  messages.value = [];
  end.value = false;
  interviewResult.value = "";
  interviewResultScore.value = 0;
  userChoose.value = undefined;
  message.value.content = "";
};
</script>

<template>
  <div class="chat-container">
    <div class="chat-history" ref="chatHistoryRef">
      <div class="intro-notice" role="note">
        <InfoCircleFilled class="notice-icon" />
        <p><strong>AI 深度交流</strong> · 根据项目、工作或实习经历，通过问答完善简历内容，或练习模拟面试。</p>
        <img :src="catCloud" class="notice-cat" alt="" aria-hidden="true">
      </div>
      <!-- 让用户选择是经历扩展还是模拟面试 -->
      <a-space wrap class="button-group" v-if="userChoose === undefined || userChoose === null" id="ai-choose-content">
        <a-button class="mode-button mode-primary" type="primary" @click="choose(true)"><SearchOutlined />经历深挖</a-button>
        <a-button class="mode-button mode-secondary" @click="choose(false)"><CommentOutlined />前往工作台面试</a-button>
      </a-space>
      <div v-else class="active-mode"><span class="mode-dot"></span>{{ userChoose ? '经历深挖' : '模拟面试' }}<span>逐步提问，一起完善表达</span><button type="button" class="tour-button" :disabled="isLoading" @click="restart">重新开始</button></div>
      <div v-if="userChoose === undefined || userChoose === null" class="chat-welcome">
        <img :src="catNotes" class="welcome-cat" alt="" aria-hidden="true">
        <h1>让 AI 帮你挖掘更亮眼的经历 <span aria-hidden="true">✦</span></h1>
        <p>通过问答，逐步梳理你的项目、工作或实习经历，形成更清晰的简历表达。</p>
        <ul class="welcome-features" aria-label="交流能力">
          <li><BulbFilled class="feature-question" />智能追问</li>
          <li><FileTextFilled class="feature-writing" />内容优化</li>
          <li><TeamOutlined class="feature-interview" />模拟面试</li>
        </ul>
      </div>
      <div v-for="(msg, index) in messages" :key="index" class="message-item" :class="msg.role">
        <span v-if="msg.role === 'assistant'" class="message-avatar" aria-hidden="true">✦</span>
        <div class="message-content">
          <div class="message-text" v-html="formatMessage(msg.content)"></div>
        </div>
      </div>
      <div v-if="isLoading" class="loading-status" role="status"><span class="typing-indicator"><span></span><span></span><span></span></span>正在整理思路…</div>
      <!-- 如果用户选择了模拟面试，则显示结束面试，然后获取面试结果 -->
      <div v-show="!userChoose && messages.length > 5 && !end" style="text-align: center;">
        <a-button type="primary" @click="endInterview()" :disabled="isLoading">结束面试</a-button>
      </div>

      <div v-if="end" class="interview-result">
        <a-badge-ribbon :text="'AI评分：' + interviewResultScore + '分'"
          :color="interviewResultScore >= 60 ? 'green' : 'red'">
          <a-card title="AI评估面试结果" size="small" class="result-card">
            <div class="message-text result-content" v-html="marked(interviewResult)"></div>
          </a-card>
        </a-badge-ribbon>
      </div>

      <div v-if="end" style="text-align: center;">
        <a-button type="primary" @click="restart()" :disabled="isLoading">重新开始</a-button>
      </div>

    </div>

    <!-- 输入区域 -->
    <div class="composer-guide">
      <span v-if="userChoose === undefined || userChoose === null">先填写右侧经历，再选择「经历深挖」或「模拟面试」</span>
      <span v-else>Enter 发送 · Shift + Enter 换行</span>
      <button type="button" class="tour-button" @click="beginTour"><QuestionCircleOutlined />使用说明</button>
    </div>
    <div class="chat-input" id="ai-chat-content">

      <a-textarea v-model:value="message.content" :rows="2" placeholder="输入消息，Enter 发送…" aria-label="交流消息" :disabled="isLoading || end"
        @keydown="onComposerKeydown" />
      <div class="composer-bottom">
        <span class="composer-caption">{{ end ? '本轮面试已结束，可重新开始' : '把每一段经历，变成更有力的表达' }}</span>
        <a-button class="send-action" type="primary" :loading="isLoading" @click="sendMessage"
          :disabled="!message.content.trim() || userChoose === undefined || userChoose === null || end">
          <SendOutlined v-if="!isLoading" />发送
        </a-button>
      </div>
    </div>
  </div>
</template>

<style scoped src="./chat.css"></style>
