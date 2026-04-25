<script>
import { nextTick } from "vue";
import MarkdownIt from "markdown-it";
import { ElMessage, ElMessageBox } from "element-plus";

function isLocalHostname(hostname) {
  return ["127.0.0.1", "localhost"].includes(hostname);
}

function getPreferredLocalApiBase() {
  const hostname = isLocalHostname(window.location.hostname)
    ? window.location.hostname
    : "127.0.0.1";
  const protocol = window.location.protocol === "file:" ? "http:" : window.location.protocol;
  return `${protocol}//${hostname}:8000/api`;
}

function normalizeApiBase(rawValue) {
  const raw = (rawValue || "").trim();

  if (!raw) {
    return "";
  }

  if (raw === "/api") {
    if (window.location.port === "8000") {
      return `${window.location.origin}/api`;
    }

    if (isLocalHostname(window.location.hostname)) {
      return getPreferredLocalApiBase();
    }

    return `${window.location.origin}/api`;
  }

  if (raw.startsWith("http://") || raw.startsWith("https://")) {
    return raw.replace(/\/+$/, "");
  }

  if (raw.startsWith("/")) {
    return `${window.location.origin}${raw}`.replace(/\/+$/, "");
  }

  return `http://${raw}`.replace(/\/+$/, "");
}

function getDefaultApiBase() {
  if (window.location.protocol === "file:") {
    return getPreferredLocalApiBase();
  }

  if (window.location.port === "8000") {
    return `${window.location.origin}/api`;
  }

  if (isLocalHostname(window.location.hostname)) {
    return getPreferredLocalApiBase();
  }

  return `${window.location.origin}/api`;
}

function formatDateLabel(value) {
  if (!value) return "";

  const rawValue = String(value).trim();
  const normalizedValue = /(?:Z|[+\-]\d{2}:\d{2})$/.test(rawValue)
    ? rawValue
    : `${rawValue.replace(" ", "T")}+08:00`;
  const date = new Date(normalizedValue);
  if (Number.isNaN(date.getTime())) return "";

  const now = new Date();
  const isSameDay =
    now.getFullYear() === date.getFullYear() &&
    now.getMonth() === date.getMonth() &&
    now.getDate() === date.getDate();

  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  const isYesterday =
    yesterday.getFullYear() === date.getFullYear() &&
    yesterday.getMonth() === date.getMonth() &&
    yesterday.getDate() === date.getDate();

  const timeLabel = date.toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
  });

  if (isSameDay) {
    return `今天 ${timeLabel}`;
  }

  if (isYesterday) {
    return `昨天 ${timeLabel}`;
  }

  return `${date.toLocaleDateString("zh-CN", {
    month: "numeric",
    day: "numeric",
  })} ${timeLabel}`;
}

export default {
  name: "App",
  data() {
    return {
      apiBase: getDefaultApiBase(),
      view: "loading",
      healthStatus: "checking",
      statusText: "正在初始化服务连接...",
      authMode: "login",
      authBusy: false,
      authError: "",
      authForm: {
        username: "",
        password: "",
      },
      currentUser: null,
      includeThinking: true,
      conversations: [],
      activeConversationId: null,
      messages: [],
      input: "",
      isSending: false,
      abortController: null,
      markdown: new MarkdownIt({
        html: false,
        linkify: true,
        breaks: true,
      }),
      suggestions: [
        {
          title: "天气与湿拖建议",
          prompt: "我这里今天适合用扫拖一体机器人吗？顺便给我一些地板护理建议。",
        },
        {
          title: "故障排查",
          prompt: "扫地机器人一直提示边刷异常，我应该怎么排查？",
        },
        {
          title: "清洁策略推荐",
          prompt: "家里有地毯和宠物毛，推荐我应该怎么设置清洁模式？",
        },
        {
          title: "问题咨询",
          prompt: "我的扫地机器人最近使用时有点异常，你可以先帮我判断应该从哪些方面排查吗？",
        },
      ],
    };
  },
  computed: {
    normalizedApiBase() {
      return normalizeApiBase(this.apiBase) || getDefaultApiBase();
    },
    canSend() {
      return this.input.trim() && !this.isSending && this.view === "chat";
    },
    activeConversation() {
      return (
        this.conversations.find(
          (conversation) => conversation.id === this.activeConversationId,
        ) || null
      );
    },
    healthTagType() {
      if (this.healthStatus === "ok") return "success";
      if (this.healthStatus === "error") return "danger";
      return "warning";
    },
    healthLabel() {
      if (this.healthStatus === "ok") return "服务在线";
      if (this.healthStatus === "error") return "服务异常";
      return "检测中";
    },
    pageTitle() {
      return this.activeConversation?.title || "开始一段新对话";
    },
    pageSubtitle() {
      if (this.activeConversation) {
        return "历史消息会自动保存到 MySQL，重新登录后会继续加载。";
      }
      return "你可以直接提问，也可以从下方建议中选择一个问题开始。";
    },
    userInitial() {
      if (!this.currentUser?.username) return "U";
      return this.currentUser.username.slice(0, 1).toUpperCase();
    },
  },
  mounted() {
    this.initialize();
  },
  methods: {
    formatDateLabel,
    async waitForPaint() {
      await nextTick();
      await new Promise((resolve) => {
        requestAnimationFrame(() => resolve());
      });
    },
    async initialize() {
      await this.checkHealth();
      await this.restoreSession();
    },
    async checkHealth(showToast = false) {
      this.healthStatus = "checking";

      try {
        const response = await fetch(`${this.normalizedApiBase}/health`);
        if (!response.ok) {
          this.healthStatus = "error";
          this.statusText = `健康检查失败：HTTP ${response.status}`;
          if (showToast) ElMessage.error(this.statusText);
          return;
        }

        this.healthStatus = "ok";
        this.statusText = "服务连接正常。";
        if (showToast) ElMessage.success("服务连接正常");
      } catch (error) {
        this.healthStatus = "error";
        this.statusText = `连接失败：${error.message}`;
        if (showToast) ElMessage.error(this.statusText);
      }
    },
    authHeaders(includeJson = true) {
      const headers = {};

      if (includeJson) {
        headers["Content-Type"] = "application/json";
      }

      return headers;
    },
    saveSession(auth) {
      this.currentUser = auth.user;
    },
    clearSession() {
      this.currentUser = null;
      this.conversations = [];
      this.activeConversationId = null;
      this.messages = [];
    },
    handleUnauthorized(detail) {
      this.stopStreaming();
      this.clearSession();
      this.view = "auth";
      this.authError = detail || "登录状态已失效，请重新登录。";
      this.statusText = this.authError;
      ElMessage.warning(this.authError);
    },
    async requestJson(path, options = {}, skipAuthRedirect = false) {
      const response = await fetch(`${this.normalizedApiBase}${path}`, {
        ...options,
        credentials: "include",
        headers: {
          ...(options.headers || {}),
        },
      });

      const contentType = response.headers.get("content-type") || "";
      const payload = contentType.includes("application/json")
        ? await response.json()
        : null;

      if (!response.ok) {
        const detail = payload?.detail || `HTTP ${response.status}`;

        if (response.status === 401 && !skipAuthRedirect) {
          this.handleUnauthorized(detail);
        }

        throw new Error(detail);
      }

      return payload;
    },
    async restoreSession() {
      try {
        const me = await this.requestJson(
          "/auth/me",
          {
            headers: this.authHeaders(false),
          },
          true,
        );
        this.currentUser = me;
        this.view = "chat";
        await this.loadConversations(true);
      } catch {
        this.clearSession();
        this.view = "auth";
        this.authError = "";
        this.statusText = "请先登录后开始使用。";
      }
    },
    async submitAuth() {
      if (this.authBusy) return;

      this.authBusy = true;
      this.authError = "";

      try {
        const endpoint = this.authMode === "login" ? "/auth/login" : "/auth/register";
        const auth = await this.requestJson(
          endpoint,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
            },
            body: JSON.stringify({
              username: this.authForm.username.trim(),
              password: this.authForm.password,
            }),
          },
          true,
        );

        this.saveSession(auth);
        this.view = "chat";
        this.authForm.password = "";
        this.statusText = "登录成功，正在加载历史消息...";
        ElMessage.success(this.authMode === "login" ? "登录成功" : "注册成功");
        await this.loadConversations(true);
      } catch (error) {
        this.authError = error.message;
      } finally {
        this.authBusy = false;
      }
    },
    async logout() {
      try {
        if (this.currentUser) {
          await this.requestJson("/auth/logout", {
            method: "POST",
            headers: this.authHeaders(false),
          });
        }
      } catch {
        // Ignore network issues during logout.
      } finally {
        this.stopStreaming();
        this.clearSession();
        this.view = "auth";
        this.authMode = "login";
        this.authError = "";
        this.statusText = "已退出登录。";
        ElMessage.success("已退出登录");
      }
    },
    normalizeMessage(message) {
      return {
        id: message.id || crypto.randomUUID(),
        role: message.role,
        content: message.content || "",
        thinking: Array.isArray(message.thinking) ? message.thinking : [],
        thinkingOpen: false,
        created_at: message.created_at || new Date().toISOString(),
        isStreaming: Boolean(message.isStreaming),
      };
    },
    async loadConversations(selectLatest = false) {
      const conversations = await this.requestJson("/conversations", {
        headers: this.authHeaders(false),
      });

      this.conversations = conversations;

      if (!conversations.length) {
        this.activeConversationId = null;
        this.messages = [];
        this.statusText = "暂无历史会话，可以开始一段新的对话。";
        return;
      }

      const targetId =
        (selectLatest && conversations[0]?.id) ||
        (this.activeConversationId &&
        conversations.some((conversation) => conversation.id === this.activeConversationId)
          ? this.activeConversationId
          : conversations[0].id);

      if (targetId) {
        await this.selectConversation(targetId);
      }
    },
    async refreshConversations() {
      const currentId = this.activeConversationId;
      const conversations = await this.requestJson("/conversations", {
        headers: this.authHeaders(false),
      });

      this.conversations = conversations;
      if (!conversations.length) {
        this.activeConversationId = null;
        this.messages = [];
        return;
      }

      if (currentId && conversations.some((conversation) => conversation.id === currentId)) {
        this.activeConversationId = currentId;
        return;
      }

      await this.selectConversation(conversations[0].id, { force: true });
    },
    async createConversation() {
      const conversation = await this.requestJson("/conversations", {
        method: "POST",
        headers: this.authHeaders(true),
        body: JSON.stringify({
          title: "新对话",
        }),
      });

      this.conversations = [conversation, ...this.conversations];
      this.activeConversationId = conversation.id;
      this.messages = [];
      this.statusText = "已创建新对话。";
      return conversation;
    },
    async startNewChat() {
      if (this.isSending) {
        this.statusText = "请先等待当前回答完成，或手动停止后再新建对话。";
        ElMessage.warning(this.statusText);
        return;
      }

      this.activeConversationId = null;
      this.messages = [];
      this.input = "";
      this.statusText = "准备开始新对话。";
      await nextTick();
      this.$refs.composer?.focus();
    },
    async selectConversation(conversationId, options = {}) {
      const { force = false } = options;

      if (this.isSending && !force) {
        this.statusText = "请先等待当前回答完成，或手动停止后再切换会话。";
        ElMessage.warning(this.statusText);
        return;
      }

      this.activeConversationId = conversationId;
      this.statusText = "正在加载历史消息...";

      try {
        const messages = await this.requestJson(
          `/conversations/${conversationId}/messages`,
          {
            headers: this.authHeaders(false),
          },
        );
        this.messages = messages.map((message) => this.normalizeMessage(message));
        this.statusText = messages.length ? "历史消息已加载。" : "这是一个空白对话。";
        this.scrollToBottom();
      } catch (error) {
        this.statusText = error.message;
        ElMessage.error(error.message);
      }
    },
    async deleteConversation(conversationId) {
      if (this.isSending) {
        this.statusText = "请先等待当前回答完成，或手动停止后再删除会话。";
        ElMessage.warning(this.statusText);
        return;
      }

      const conversation = this.conversations.find((item) => item.id === conversationId);
      const conversationTitle = conversation?.title || conversation?.preview || "这段会话";

      try {
        await ElMessageBox.confirm(
          `删除后将无法恢复：${conversationTitle}`,
          "删除会话",
          {
            confirmButtonText: "删除",
            cancelButtonText: "取消",
            type: "warning",
          },
        );
      } catch {
        return;
      }

      try {
        await this.requestJson(`/conversations/${conversationId}`, {
          method: "DELETE",
          headers: this.authHeaders(false),
        });

        const isDeletingActiveConversation = this.activeConversationId === conversationId;
        this.conversations = this.conversations.filter((item) => item.id !== conversationId);

        if (isDeletingActiveConversation) {
          if (this.conversations.length) {
            await this.selectConversation(this.conversations[0].id);
          } else {
            this.activeConversationId = null;
            this.messages = [];
            this.statusText = "会话已删除。";
          }
        } else {
          this.statusText = "会话已删除。";
        }

        ElMessage.success("会话已删除");
      } catch (error) {
        this.statusText = error.message;
        ElMessage.error(error.message);
      }
    },
    renderMarkdown(text) {
      return this.markdown.render(text || "");
    },
    toggleThinking(message) {
      message.thinkingOpen = !message.thinkingOpen;
    },
    scrollToBottom() {
      nextTick(() => {
        const element = this.$refs.chatScroll;
        if (!element) return;
        element.scrollTop = element.scrollHeight;
      });
    },
    fillPrompt(prompt) {
      this.input = prompt;
      nextTick(() => {
        this.$refs.composer?.focus();
      });
    },
    createAssistantPlaceholder() {
      return {
        id: crypto.randomUUID(),
        role: "assistant",
        content: "",
        thinking: [],
        thinkingOpen: true,
        created_at: new Date().toISOString(),
        isStreaming: true,
      };
    },
    getMessageById(messageId) {
      return this.messages.find((message) => message.id === messageId) || null;
    },
    async applyStreamEvent(messageId, event) {
      const message = this.getMessageById(messageId);
      if (!message) return;

      if (event.type === "process") {
        message.thinking.push(event.content);
        message.thinkingOpen = true;
      }

      if (event.type === "answer") {
        message.content += event.content;
      }

      if (event.type === "done") {
        if (!message.content && event.answer) {
          message.content = event.answer;
        }

        if (!message.thinking.length && Array.isArray(event.thinking)) {
          message.thinking = event.thinking;
        }

        if (event.conversation_id) {
          this.activeConversationId = event.conversation_id;
        }

        message.isStreaming = false;
      }

      if (event.type === "error") {
        message.content = message.content || `请求失败：${event.message}`;
        this.statusText = "请求失败。";
        message.isStreaming = false;
      }

      this.messages = this.messages.slice();
      this.scrollToBottom();
      await this.waitForPaint();
    },
    stopStreaming() {
      if (this.abortController) {
        this.abortController.abort();
      }
    },
    onComposerKeydown(event) {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        this.sendMessage();
      }
    },
    async sendMessage() {
      const query = this.input.trim();
      if (!query || this.isSending) return;

      let conversationId = this.activeConversationId;
      if (!conversationId) {
        const conversation = await this.createConversation();
        conversationId = conversation.id;
      }

      this.messages.push(
        this.normalizeMessage({
          id: crypto.randomUUID(),
          role: "user",
          content: query,
          thinking: [],
          created_at: new Date().toISOString(),
        }),
      );
      this.messages.push(this.createAssistantPlaceholder());
      const assistantMessageId = this.messages[this.messages.length - 1].id;
      this.input = "";
      this.isSending = true;
      this.statusText = "机器人正在回答...";
      this.scrollToBottom();

      const controller = new AbortController();
      this.abortController = controller;

      try {
        const response = await fetch(`${this.normalizedApiBase}/chat/stream`, {
          method: "POST",
          credentials: "include",
          headers: this.authHeaders(true),
          body: JSON.stringify({
            query,
            include_thinking: this.includeThinking,
            conversation_id: conversationId,
          }),
          signal: controller.signal,
        });

        if (!response.ok || !response.body) {
          let detail = `HTTP ${response.status}`;
          try {
            const maybeJson = await response.json();
            detail = maybeJson?.detail || detail;
          } catch {
            // Ignore parse error.
          }

          if (response.status === 401) {
            this.handleUnauthorized(detail);
            return;
          }

          throw new Error(detail);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const chunks = buffer.split("\n\n");
          buffer = chunks.pop() || "";

          for (const chunk of chunks) {
            const line = chunk.trim();
            if (!line.startsWith("data: ")) continue;
            const event = JSON.parse(line.slice(6));
            await this.applyStreamEvent(assistantMessageId, event);
          }
        }

        const trailingLine = buffer.trim();
        if (trailingLine.startsWith("data: ")) {
          const event = JSON.parse(trailingLine.slice(6));
          await this.applyStreamEvent(assistantMessageId, event);
        }

        const assistantMessage = this.getMessageById(assistantMessageId);
        if (!assistantMessage) return;

        if (!assistantMessage.content) {
          assistantMessage.content = "这次没有生成有效回答，请稍后再试。";
        }

        assistantMessage.thinkingOpen = false;
        assistantMessage.isStreaming = false;
        this.messages = this.messages.slice();
        this.statusText = "回答完成。";
        await this.refreshConversations();
      } catch (error) {
        const assistantMessage = this.getMessageById(assistantMessageId);
        if (error.name === "AbortError") {
          this.statusText = "已停止生成。";
          if (assistantMessage && !assistantMessage.content) {
            assistantMessage.content = "本次回答已手动停止。";
          }
          if (assistantMessage) {
            assistantMessage.isStreaming = false;
          }
          ElMessage.info("已停止生成");
          this.messages = this.messages.slice();
        } else {
          this.statusText = "请求失败。";
          if (assistantMessage) {
            assistantMessage.content =
              assistantMessage.content || `请求失败：${error.message}`;
            assistantMessage.isStreaming = false;
          }
          this.messages = this.messages.slice();
          ElMessage.error(error.message);
        }
      } finally {
        this.isSending = false;
        this.abortController = null;
        this.scrollToBottom();
      }
    },
  },
};
</script>

<template>
  <div v-if="view === 'loading'" class="loading-page">
    <el-card class="loading-card" shadow="never">
      <div class="brand-logo loading-logo">R</div>
      <h2 class="auth-title loading-title">正在连接智能客服</h2>
      <p class="auth-subtitle loading-subtitle">{{ statusText }}</p>
      <el-tag :type="healthTagType" round>{{ healthLabel }}</el-tag>
    </el-card>
  </div>

  <div v-else-if="view === 'auth'" class="auth-page">
    <section class="auth-shell">
      <aside class="auth-hero">
        <div>
          <span class="auth-badge">Vite + Vue 3 + Element Plus</span>
          <h1>把扫地机器人客服做成真正可持续的对话工作台</h1>
          <p>
            登录之后，历史会话、消息内容和思考过程都会自动保存到 MySQL 里，下次再次登录时会直接恢复你的聊天记录和最近会话。
          </p>
        </div>

        <div class="auth-highlights">
          <div class="auth-highlight">
            <strong>登录即恢复历史消息</strong>
            <span>会话列表和具体消息都会按用户维度自动加载。</span>
          </div>
          <div class="auth-highlight">
            <strong>流式回复与思考过程</strong>
            <span>工具过程和最终答案都支持流式展示与折叠查看。</span>
          </div>
          <div class="auth-highlight">
            <strong>ChatGPT 风格页面结构</strong>
            <span>左侧会话栏，右侧聊天区，整体基于 Element Plus 构建。</span>
          </div>
        </div>
      </aside>

      <div class="auth-panel">
        <el-card class="auth-form-card auth-form-card-simple" shadow="never">
          <h2 class="auth-title">{{ authMode === "login" ? "欢迎回来" : "创建账号" }}</h2>
          <p class="auth-subtitle">{{ authMode === "login" ? "输入账号后继续之前的机器人对话。" : "注册成功后会自动登录，并开始保存你的历史消息。" }}</p>







          <el-tabs v-model="authMode" stretch class="auth-tabs">
            <el-tab-pane label="登录" name="login" />
            <el-tab-pane label="注册" name="register" />
          </el-tabs>

          <el-form label-position="top" @submit.prevent>
            <el-form-item label="用户名">
              <el-input
                v-model="authForm.username"
                placeholder="请输入用户名"
                autocomplete="username"
                clearable
              />
            </el-form-item>

            <el-form-item label="密码">
              <el-input
                v-model="authForm.password"
                type="password"
                placeholder="请输入密码"
                autocomplete="current-password"
                show-password
                @keydown.enter="submitAuth"
              />
            </el-form-item>
          </el-form>

          <el-alert
            v-if="authError"
            :title="authError"
            type="error"
            show-icon
            :closable="false"
            class="auth-alert"
          />

          <div class="auth-actions">
            <el-button
              class="auth-submit"
              type="primary"
              size="large"
              :loading="authBusy"
              @click="submitAuth"
            >
              {{ authMode === "login" ? "登录并继续" : "注册并进入" }}
            </el-button>

            <div class="auth-status">
              <el-tag :type="healthTagType" round>{{ healthLabel }}</el-tag>
              <span class="auth-status-text">{{ statusText }}</span>
            </div>
          </div>
        </el-card>
      </div>
    </section>
  </div>

  <div v-else class="chat-page">
    <el-container class="chat-layout">
      <el-aside width="280px" class="chat-sidebar">
        <div class="sidebar-header">
          <div class="brand-mark">
            <span class="brand-logo">R</span>
            <span class="brand-text">
              <strong>智能扫地机器人客服</strong>
              <span>多轮问答工作台</span>
            </span>
          </div>

          <el-button
            class="new-chat-button"
            type="primary"
            plain
            :disabled="isSending"
            @click="startNewChat"
          >
            <el-icon class="button-icon"><Plus /></el-icon>
            新建对话
          </el-button>
        </div>

        <div class="sidebar-section">
          <div class="sidebar-title">最近会话</div>
          <el-scrollbar class="conversation-scroll">
            <div v-if="conversations.length" class="conversation-list">
              <el-card
                v-for="conversation in conversations"
                :key="conversation.id"
                class="conversation-card"
                :class="{ active: conversation.id === activeConversationId }"
                shadow="never"
                @click="selectConversation(conversation.id)"
              >
                <div class="conversation-card-header">
                  <strong>{{ conversation.title || conversation.preview || "暂无用户问题" }}</strong>
                  <el-button
                    class="conversation-delete"
                    text
                    circle
                    @click.stop="deleteConversation(conversation.id)"
                  >
                    <el-icon>
                      <Delete />
                    </el-icon>
                  </el-button>
                </div>
                <span v-if="false" class="conversation-preview">
                  {{ conversation.preview || "还没有消息内容" }}
                </span>
                <span v-if="false" class="conversation-time">
                  {{ formatDateLabel(conversation.updated_at) }}
                </span>
              </el-card>
            </div>
            <el-empty v-else description="还没有历史会话" :image-size="88" />
          </el-scrollbar>
        </div>

        <div class="sidebar-footer">
          <div class="user-panel">
            <el-avatar :size="40" class="sidebar-avatar">
              {{ userInitial }}
            </el-avatar>
            <div class="user-meta">
              <strong>{{ currentUser?.username }}</strong>
              <span>历史消息已持久化到 MySQL</span>
            </div>
          </div>

          <div class="sidebar-footer-actions">
            <el-tag :type="healthTagType" round>{{ healthLabel }}</el-tag>
            <el-button text type="danger" @click="logout">
              <el-icon class="button-icon"><SwitchButton /></el-icon>
              退出
            </el-button>
          </div>
        </div>
      </el-aside>

      <el-container class="chat-main-layout">
        <el-header class="chat-header">
          <div>
            <h1>{{ pageTitle }}</h1>
            <p>{{ pageSubtitle }}</p>
          </div>

          <div class="header-actions">
            <el-switch
              v-model="includeThinking"
              inline-prompt
              active-text="思考"
              inactive-text="隐藏"
            />
            <el-tag :type="healthTagType" round>{{ healthLabel }}</el-tag>
            <el-button @click="checkHealth(true)">
              <el-icon class="button-icon"><Connection /></el-icon>
              检测连接
            </el-button>
          </div>
        </el-header>

        <el-main class="chat-main">
          <div ref="chatScroll" class="chat-scroll">
            <div v-if="!messages.length" class="empty-wrap">
              <el-card class="empty-card" shadow="never">
                <h2 class="empty-title">今天想先解决哪类机器人问题？</h2>
                <p class="empty-copy">
                  你可以直接咨询使用方法、天气适配、清洁策略、故障排查，也可以让系统推荐更适合你家的清洁模式和维护节奏。
                </p>

                <div class="empty-helper">
                  <span class="empty-helper-label">常见咨询场景</span>
                  <p>可以直接点击下面的问题卡片快速开始，也可以在底部输入框自由提问。</p>
                </div>

                <div class="suggestion-grid">
                  <el-card
                    v-for="suggestion in suggestions"
                    :key="suggestion.title"
                    class="suggestion-card"
                    shadow="hover"
                    @click="fillPrompt(suggestion.prompt)"
                  >
                    <strong>{{ suggestion.title }}</strong>
                    <span>{{ suggestion.prompt }}</span>
                  </el-card>
                </div>
              </el-card>
            </div>

            <div v-else class="message-list">
              <article
                v-for="message in messages"
                :key="message.id"
                class="message-row"
                :class="message.role"
              >
                <template v-if="message.role === 'assistant'">
                  <el-avatar :size="38" class="message-avatar">R</el-avatar>
                  <el-card class="message-card assistant" shadow="never">
                    <div class="message-meta">
                      <span>客服</span>
                      <span>{{ formatDateLabel(message.created_at) }}</span>
                    </div>

                    <el-card
                      v-if="includeThinking && message.thinking && message.thinking.length"
                      class="thinking-card"
                      shadow="never"
                    >
                      <button class="thinking-toggle" type="button" @click="toggleThinking(message)">
                        <span class="thinking-left">
                          <el-icon>
                            <ArrowDown v-if="message.thinkingOpen" />
                            <ArrowRight v-else />
                          </el-icon>
                          <span>思考过程</span>
                        </span>
                        <el-tag size="small" type="info" effect="plain">
                          {{ message.thinking.length }} 步
                        </el-tag>
                      </button>

                      <el-collapse-transition>
                        <div v-show="message.thinkingOpen" class="thinking-steps">
                          <div
                            v-for="(step, index) in message.thinking"
                            :key="index"
                            class="thinking-step"
                          >
                            {{ index + 1 }}. {{ step }}
                          </div>
                        </div>
                      </el-collapse-transition>
                    </el-card>

                    <div
                      v-if="message.isStreaming && !message.content"
                      class="message-loading"
                    >
                      <span class="message-loading-dots">
                        <i />
                        <i />
                        <i />
                      </span>
                      <span>
                        {{ message.thinking.length ? "正在生成回答..." : "正在思考问题..." }}
                      </span>
                    </div>

                    <div class="message-body" v-html="renderMarkdown(message.content)" />

                    <div
                      v-if="message.isStreaming && message.content"
                      class="message-streaming-hint"
                    >
                      <span class="message-streaming-dots">
                        <i />
                        <i />
                        <i />
                      </span>
                      <span>正在继续生成...</span>
                    </div>
                  </el-card>
                </template>

                <template v-else>
                  <el-card class="message-card user" shadow="never">
                    <div class="message-meta">
                      <span>你</span>
                      <span>{{ formatDateLabel(message.created_at) }}</span>
                    </div>
                    <div class="message-body" v-html="renderMarkdown(message.content)" />
                  </el-card>
                </template>
              </article>
            </div>
          </div>
        </el-main>

        <el-footer class="chat-composer">
          <el-card class="composer-card" shadow="never">
            <el-input
              ref="composer"
              v-model="input"
              class="composer-input"
              type="textarea"
              resize="none"
              :autosize="{ minRows: 1, maxRows: 6 }"
              placeholder="输入你的问题，比如：我这里今天适合湿拖吗？边刷报警怎么排查？"
              @keydown="onComposerKeydown"
            />

            <div class="composer-footer">
              <span class="composer-status">{{ statusText }}</span>

              <div class="composer-actions">
                <el-button v-if="isSending" type="danger" plain @click="stopStreaming">
                  停止生成
                </el-button>
                <el-button type="primary" :disabled="!canSend" @click="sendMessage">
                  <el-icon class="button-icon"><Promotion /></el-icon>
                  {{ isSending ? "生成中..." : "发送消息" }}
                </el-button>
              </div>
            </div>
          </el-card>
        </el-footer>
      </el-container>
    </el-container>
  </div>
</template>


