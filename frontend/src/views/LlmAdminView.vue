<template>
  <div>
    <div class="admin-card">
      <div class="admin-card-h">
        <h2>大模型配置</h2>
        <el-tag v-if="status" size="small">{{ circuitText }}</el-tag>
      </div>
      <div class="admin-card-b">
        <p v-if="disabled" class="hint">大模型能力未启用。</p>
        <template v-else>
        <p class="hint">
          可先测试当前填写的端点，再启用备用并保存。保存时会再次探测已启用端点。
        </p>
        <el-form label-width="120px" class="llm-form">
          <el-form-item label="切换模式">
            <DictSelect
              v-model="form.mode"
              :options="modeOptions"
              width="180px"
            />
          </el-form-item>
          <el-form-item label="失败阈值">
            <el-input-number v-model="form.fail_threshold" :min="1" />
          </el-form-item>
          <el-form-item label="熔断秒数">
            <el-input-number v-model="form.open_seconds" :min="1" />
          </el-form-item>
          <el-form-item label="不安全地址">
            <el-switch v-model="form.allow_insecure_url" />
          </el-form-item>
          <el-divider>主用</el-divider>
          <el-form-item label="接口地址">
            <el-input v-model="form.primary.base_url" />
          </el-form-item>
          <el-form-item label="密钥">
            <el-input
              v-model="form.primary.api_key"
              type="password"
              show-password
              :placeholder="form.primary.api_key_mask || '留空表示不修改'"
            />
            <el-button
              size="small"
              style="margin-left: 8px"
              @click="reveal('primary')"
            >
              查看密钥
            </el-button>
          </el-form-item>
          <el-form-item label="模型">
            <el-input v-model="form.primary.model" />
          </el-form-item>
          <el-form-item label="启用">
            <el-switch v-model="form.primary.enabled" />
          </el-form-item>
          <el-form-item>
            <el-button :loading="testing === 'primary'" @click="test('primary')">
              测试主用
            </el-button>
          </el-form-item>
          <el-divider>备用</el-divider>
          <el-form-item label="接口地址">
            <el-input v-model="form.fallback.base_url" />
          </el-form-item>
          <el-form-item label="密钥">
            <el-input
              v-model="form.fallback.api_key"
              type="password"
              show-password
              :placeholder="form.fallback.api_key_mask || '留空表示不修改'"
            />
            <el-button
              size="small"
              style="margin-left: 8px"
              @click="reveal('fallback')"
            >
              查看密钥
            </el-button>
          </el-form-item>
          <el-form-item label="模型">
            <el-input v-model="form.fallback.model" />
          </el-form-item>
          <el-form-item label="启用">
            <el-switch v-model="form.fallback.enabled" />
          </el-form-item>
          <el-form-item>
            <el-button
              :loading="testing === 'fallback'"
              @click="test('fallback')"
            >
              测试备用
            </el-button>
            <el-tag
              v-if="form.fallback.tested"
              size="small"
              type="success"
              style="margin-left: 8px"
            >
              已测试
            </el-tag>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="saving" @click="save">
              保存
            </el-button>
            <el-button
              :disabled="!form.last_good_available"
              @click="restore"
            >
              恢复上次可用配置
            </el-button>
          </el-form-item>
        </el-form>
        </template>
      </div>
    </div>

    <div class="admin-card" style="margin-top: 16px">
      <div class="admin-card-h">
        <h2>调用日志</h2>
      </div>
      <div class="admin-card-b">
        <el-tabs v-model="logTab" @tab-change="onLogTab">
          <el-tab-pane label="调用日志" name="calls">
            <QueryTable
              :data="logs"
              :loading="logLoading"
              :page="page"
              :page-size="pageSize"
              :total="total"
              @page-change="onPage"
            >
              <el-table-column prop="created_at" label="时间" min-width="170" />
              <el-table-column prop="role" label="角色" width="90" />
              <el-table-column prop="model" label="模型" min-width="120" />
              <el-table-column label="结果" width="80">
                <template #default="{ row }">
                  {{ row.success ? "成功" : "失败" }}
                </template>
              </el-table-column>
              <el-table-column prop="error_kind" label="错误" width="110" />
              <el-table-column prop="duration_ms" label="耗时ms" width="90" />
              <el-table-column label="详情" width="90">
                <template #default="{ row }">
                  <el-button size="small" @click="showLog(row.id)">
                    查看
                  </el-button>
                </template>
              </el-table-column>
            </QueryTable>
          </el-tab-pane>
          <el-tab-pane label="日用量" name="usage">
            <QueryTable
              :data="usage"
              :loading="usageLoading"
              :page="usagePage"
              :page-size="pageSize"
              :total="usageTotal"
              @page-change="onUsagePage"
            >
              <el-table-column prop="stat_date" label="日期" width="120" />
              <el-table-column prop="user_id" label="用户ID" width="90" />
              <el-table-column prop="model" label="模型" min-width="140" />
              <el-table-column prop="calls" label="调用" width="80" />
              <el-table-column prop="success_calls" label="成功" width="80" />
              <el-table-column prop="failure_calls" label="失败" width="80" />
              <el-table-column prop="prompt_tokens" label="输入" width="100" />
              <el-table-column
                prop="completion_tokens"
                label="输出"
                width="100"
              />
              <el-table-column prop="cached_tokens" label="缓存" width="100" />
              <el-table-column prop="cost" label="费用" width="100" />
            </QueryTable>
          </el-tab-pane>
        </el-tabs>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";

import { ApiError, http } from "@/api/http";
import type {
  LlmCallLog,
  LlmCallLogDetail,
  LlmConfig,
  LlmEndpoint,
  LlmStatus,
  LlmUsageDaily,
  Page,
  Resp,
} from "@/api/types";
import DictSelect from "@/components/DictSelect.vue";
import QueryTable from "@/components/QueryTable.vue";

const LLM_TIMEOUT_MS = 120000;
const disabled = ref(true);
const saving = ref(false);
const testing = ref<"primary" | "fallback" | "">("");
const logLoading = ref(false);
const status = ref<LlmStatus | null>(null);
const logTab = ref<"calls" | "usage">("calls");
const logs = ref<LlmCallLog[]>([]);
const page = ref(1);
const pageSize = 20;
const total = ref(0);
const usageLoading = ref(false);
const usage = ref<LlmUsageDaily[]>([]);
const usagePage = ref(1);
const usageTotal = ref(0);
const form = reactive<LlmConfig>(emptyConfig());
const modeOptions = [
  { label: "自动", value: "auto" },
  { label: "仅主用", value: "primary" },
  { label: "仅备用", value: "fallback" },
];

const circuitText = computed(() => {
  const state = status.value?.circuit.state;
  if (state === "open") return "主用熔断";
  if (state === "half_open") return "半开探测";
  return "主用正常";
});

function emptyEndpoint(): LlmEndpoint {
  return {
    base_url: "",
    api_key: "",
    api_key_mask: "",
    model: "",
    enabled: false,
    tested: false,
    connect_timeout: 10,
    first_token_timeout: 30,
    read_timeout: 60,
  };
}

function emptyConfig(): LlmConfig {
  return {
    mode: "auto",
    fail_threshold: 3,
    open_seconds: 300,
    allow_insecure_url: false,
    last_good_available: false,
    primary: emptyEndpoint(),
    fallback: emptyEndpoint(),
  };
}

function applyConfig(data: LlmConfig): void {
  form.mode = data.mode;
  form.fail_threshold = data.fail_threshold;
  form.open_seconds = data.open_seconds;
  form.allow_insecure_url = data.allow_insecure_url;
  form.last_good_available = Boolean(data.last_good_available);
  Object.assign(form.primary, data.primary, { api_key: "" });
  Object.assign(form.fallback, data.fallback, { api_key: "" });
}

function isDisabledError(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    (err.httpStatus === 404 || err.httpStatus === 503)
  );
}

async function load(): Promise<void> {
  try {
    const [cfg, st] = await Promise.all([
      http.get<Resp<LlmConfig>>("/api/llm/config", { silent: true }),
      http.get<Resp<LlmStatus>>("/api/llm/status", { silent: true }),
    ]);
    applyConfig(cfg.data.data);
    status.value = st.data.data;
    disabled.value = false;
    await loadLogs();
  } catch (err) {
    if (isDisabledError(err)) {
      disabled.value = true;
      return;
    }
    ElMessage.error(err instanceof ApiError ? err.message : "加载失败");
  }
}

function payloadEndpoint(endpoint: LlmEndpoint) {
  return {
    base_url: endpoint.base_url,
    api_key: endpoint.api_key || undefined,
    model: endpoint.model,
    enabled: endpoint.enabled,
    connect_timeout: endpoint.connect_timeout,
    first_token_timeout: endpoint.first_token_timeout,
    read_timeout: endpoint.read_timeout,
  };
}

async function save(): Promise<void> {
  saving.value = true;
  try {
    const { data } = await http.put<Resp<LlmConfig>>(
      "/api/llm/config",
      {
        mode: form.mode,
        fail_threshold: form.fail_threshold,
        open_seconds: form.open_seconds,
        allow_insecure_url: form.allow_insecure_url,
        primary: payloadEndpoint(form.primary),
        fallback: payloadEndpoint(form.fallback),
      },
      { timeout: LLM_TIMEOUT_MS },
    );
    applyConfig(data.data);
    ElMessage.success("已保存");
  } catch {
    // 错误提示由请求拦截器统一弹出
  } finally {
    saving.value = false;
  }
}

async function test(role: "primary" | "fallback"): Promise<void> {
  const endpoint = role === "fallback" ? form.fallback : form.primary;
  testing.value = role;
  try {
    await http.post(
      "/api/llm/test",
      {
        role,
        base_url: endpoint.base_url,
        api_key: endpoint.api_key || undefined,
        model: endpoint.model,
        allow_insecure_url: form.allow_insecure_url,
        connect_timeout: endpoint.connect_timeout,
        first_token_timeout: endpoint.first_token_timeout,
        read_timeout: endpoint.read_timeout,
      },
      { timeout: LLM_TIMEOUT_MS },
    );
    ElMessage.success("测试通过");
    await load();
  } catch {
    // 错误提示由请求拦截器统一弹出
  } finally {
    testing.value = "";
  }
}

async function loadLogs(): Promise<void> {
  if (disabled.value) {
    return;
  }
  logLoading.value = true;
  try {
    const { data } = await http.get<Resp<Page<LlmCallLog>>>("/api/llm/calls", {
      params: { page: page.value, page_size: pageSize },
      silent: true,
    });
    logs.value = data.data.items;
    total.value = data.data.total;
  } catch (err) {
    if (!isDisabledError(err)) {
      ElMessage.error(err instanceof ApiError ? err.message : "日志加载失败");
    }
  } finally {
    logLoading.value = false;
  }
}

async function loadUsage(): Promise<void> {
  if (disabled.value) {
    return;
  }
  usageLoading.value = true;
  try {
    const { data } = await http.get<Resp<Page<LlmUsageDaily>>>(
      "/api/llm/usage/daily",
      {
        params: { page: usagePage.value, page_size: pageSize },
        silent: true,
      },
    );
    usage.value = data.data.items;
    usageTotal.value = data.data.total;
  } catch (err) {
    if (!isDisabledError(err)) {
      ElMessage.error(err instanceof ApiError ? err.message : "用量加载失败");
    }
  } finally {
    usageLoading.value = false;
  }
}

function onLogTab(name: string | number): void {
  if (name === "usage") {
    void loadUsage();
  } else {
    void loadLogs();
  }
}

function onPage(next: number): void {
  page.value = next;
  void loadLogs();
}

function onUsagePage(next: number): void {
  usagePage.value = next;
  void loadUsage();
}

async function reveal(role: "primary" | "fallback"): Promise<void> {
  try {
    const { data } = await http.get<Resp<{ role: string; api_key: string }>>(
      "/api/llm/config/secret",
      { params: { role } },
    );
    await ElMessageBox.alert(data.data.api_key || "（空）", "密钥原文");
  } catch {
    // 错误提示由请求拦截器统一弹出
  }
}

async function restore(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "确认恢复到上次保存并探测成功的配置？",
      "恢复配置",
    );
    const { data } = await http.post<Resp<LlmConfig>>("/api/llm/config/restore");
    applyConfig(data.data);
    ElMessage.success("已恢复");
  } catch {
    // 取消或错误提示由拦截器处理
  }
}

async function showLog(id: number): Promise<void> {
  try {
    const { data } = await http.get<Resp<LlmCallLogDetail>>(
      `/api/llm/calls/${id}`,
    );
    await ElMessageBox.alert(
      `提问：${data.data.prompt_text}\n\n回复：${data.data.response_text}`,
      "调用原文",
    );
  } catch {
    // 错误提示由请求拦截器统一弹出
  }
}

onMounted(load);
</script>

<style scoped>
.hint {
  color: var(--muted);
}
.llm-form {
  max-width: 720px;
}
</style>
