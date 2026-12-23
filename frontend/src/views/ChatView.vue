<template>
  <div class="admin-card">
    <div class="admin-card-h">
      <h2>对话</h2>
      <el-tag v-if="status" size="small">
        {{ status.mode }} · {{ circuitText }}
      </el-tag>
    </div>
    <div class="admin-card-b">
      <p v-if="disabled" class="hint">大模型能力未启用。</p>
      <template v-else>
        <div class="chat-log">
          <div v-for="(item, index) in messages" :key="index" class="chat-item">
            <b>{{ item.role === "user" ? "我" : "助手" }}</b>
            <pre v-if="item.reasoning" class="reason">{{ item.reasoning }}</pre>
            <p>{{ item.content }}</p>
          </div>
        </div>
        <el-input
          v-model="draft"
          type="textarea"
          :rows="4"
          placeholder="输入问题，Ctrl + Enter 发送"
          :disabled="sending"
          @keydown.ctrl.enter="send"
        />
        <div class="admin-toolbar" style="margin-top: 12px">
          <el-button type="primary" :loading="sending" @click="send">
            发送
          </el-button>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import { computed, onMounted, ref } from "vue";

import { ApiError, getCsrfToken, http } from "@/api/http";
import type { LlmStatus, Resp } from "@/api/types";

interface ChatLine {
  role: "user" | "assistant";
  content: string;
  reasoning: string;
}

const disabled = ref(true);
const sending = ref(false);
const draft = ref("");
const status = ref<LlmStatus | null>(null);
const messages = ref<ChatLine[]>([]);

const circuitText = computed(() => {
  const state = status.value?.circuit.state;
  if (state === "open") return "主用熔断";
  if (state === "half_open") return "半开探测";
  return "主用正常";
});

async function loadStatus(): Promise<void> {
  try {
    const { data } = await http.get<Resp<LlmStatus>>("/api/llm/status", {
      silent: true,
    });
    status.value = data.data;
    disabled.value = false;
  } catch (err) {
    if (
      err instanceof ApiError &&
      (err.httpStatus === 404 || err.httpStatus === 503)
    ) {
      disabled.value = true;
      return;
    }
    ElMessage.error(err instanceof ApiError ? err.message : "加载失败");
  }
}

async function send(): Promise<void> {
  const text = draft.value.trim();
  if (!text || sending.value) {
    return;
  }
  sending.value = true;
  draft.value = "";
  messages.value.push({ role: "user", content: text, reasoning: "" });
  const history = messages.value
    .filter((item) => item.content)
    .map((item) => ({ role: item.role, content: item.content }));
  const reply: ChatLine = { role: "assistant", content: "", reasoning: "" };
  messages.value.push(reply);
  try {
    const response = await fetch("/api/llm/chat/stream", {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": getCsrfToken(),
      },
      body: JSON.stringify({ messages: history, model: "chat-default" }),
    });
    if (!response.ok || !response.body) {
      let detail = "对话请求失败";
      try {
        const body = (await response.json()) as { msg?: string };
        if (body.msg) {
          detail = body.msg;
        }
      } catch {
        detail = "对话请求失败";
      }
      throw new Error(detail);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) {
        break;
      }
      buffer += decoder.decode(chunk.value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";
      for (const part of parts) {
        applyEvent(reply, part);
      }
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : "对话失败");
  } finally {
    sending.value = false;
    await loadStatus();
  }
}

function applyEvent(reply: ChatLine, raw: string): void {
  const line = raw
    .split("\n")
    .filter((item) => item.startsWith("data:"))
    .map((item) => item.slice(5).trim())
    .join("");
  if (!line || line === "[DONE]") {
    return;
  }
  const event = JSON.parse(line) as {
    type: string;
    content?: string;
    reasoning_content?: string;
    message?: string;
  };
  if (event.type === "error") {
    throw new Error(event.message || "对话失败");
  }
  if (event.type === "delta") {
    reply.content += event.content || "";
    reply.reasoning += event.reasoning_content || "";
  }
}

onMounted(loadStatus);
</script>

<style scoped>
.hint {
  color: var(--muted);
}
.chat-log {
  display: grid;
  gap: 12px;
  margin-bottom: 16px;
  min-height: 160px;
}
.chat-item b {
  display: block;
  margin-bottom: 4px;
  font-size: 12px;
  color: var(--muted);
}
.chat-item p,
.reason {
  margin: 0;
  white-space: pre-wrap;
  font-family: inherit;
}
.reason {
  color: var(--muted);
  margin-bottom: 6px;
}
</style>
