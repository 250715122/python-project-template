<template>
  <div class="admin-card">
    <div class="admin-card-h">
      <h2>只读数据源</h2>
      <el-button size="small" :loading="pinging" :disabled="disabled" @click="ping">
        探测连通性
      </el-button>
    </div>
    <div class="admin-card-b">
      <p v-if="disabled" class="hint">只读数据源未启用。</p>
      <template v-else-if="status">
        <p>查询超时：{{ status.query_timeout }} 秒</p>
        <p style="margin-top: 8px">最大返回行数：{{ status.max_rows }}</p>
        <p style="margin-top: 8px">慢查询阈值：{{ status.slow_query_ms }} ms</p>
        <p style="margin-top: 8px">
          结果热缓存：{{
            status.cache_enabled
              ? `${status.cache_ttl} 秒`
              : "未启用（需打开 Redis）"
          }}
        </p>
        <p v-if="pingOk !== null" style="margin-top: 8px">
          最近探测：{{ pingOk ? "成功" : "失败" }}
        </p>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import { onMounted, ref } from "vue";

import { ApiError, http } from "@/api/http";
import type { AnalyticsPing, AnalyticsStatus, Resp } from "@/api/types";

const disabled = ref(true);
const pinging = ref(false);
const pingOk = ref<boolean | null>(null);
const status = ref<AnalyticsStatus | null>(null);

function isDisabledError(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    (err.httpStatus === 404 || err.httpStatus === 503)
  );
}

async function load(): Promise<void> {
  try {
    const { data } = await http.get<Resp<AnalyticsStatus>>(
      "/api/analytics/status",
      { silent: true },
    );
    status.value = data.data;
    disabled.value = false;
  } catch (err) {
    if (isDisabledError(err)) {
      disabled.value = true;
      return;
    }
    ElMessage.error(err instanceof ApiError ? err.message : "加载失败");
  }
}

async function ping(): Promise<void> {
  pinging.value = true;
  try {
    const { data } = await http.get<Resp<AnalyticsPing>>("/api/analytics/ping");
    pingOk.value = data.data.ok === 1;
    ElMessage.success(pingOk.value ? "只读数据源可用" : "探测未返回预期结果");
  } catch {
    pingOk.value = false;
  } finally {
    pinging.value = false;
  }
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.hint {
  color: var(--muted);
}
</style>
