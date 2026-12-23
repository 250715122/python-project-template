<template>
  <div class="admin-card">
    <div class="admin-card-h">
      <h2>审计日志</h2>
    </div>
    <div class="admin-card-b">
      <el-tabs v-model="tab" @tab-change="onTab">
        <el-tab-pane label="登录日志" name="login" />
        <el-tab-pane label="操作日志" name="operation" />
        <el-tab-pane label="数据变更" name="change" />
        <el-tab-pane label="日汇总" name="daily" />
      </el-tabs>
      <QueryTable
        :data="rows"
        :loading="loading"
        :page="page"
        :page-size="pageSize"
        :total="total"
        @page-change="onPage"
      >
        <el-table-column
          v-for="col in columns"
          :key="col.prop"
          :prop="col.prop"
          :label="col.label"
          :min-width="col.width"
          show-overflow-tooltip
        />
        <el-table-column v-if="tab === 'change'" label="详情" width="90">
          <template #default="{ row }">
            <el-button size="small" @click="showDetail(row.id)">查看</el-button>
          </template>
        </el-table-column>
      </QueryTable>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ElMessageBox } from "element-plus";
import { computed, onMounted, ref } from "vue";

import { http } from "@/api/http";
import type {
  AuditDailySummary,
  DataChangeLog,
  LoginLog,
  OperationLog,
  Page,
  Resp,
} from "@/api/types";
import QueryTable from "@/components/QueryTable.vue";

const tab = ref<"login" | "operation" | "change" | "daily">("login");
const rows = ref<
  Array<LoginLog | OperationLog | DataChangeLog | AuditDailySummary>
>([]);
const total = ref(0);
const page = ref(1);
const pageSize = 20;
const loading = ref(false);

const columns = computed(() => {
  if (tab.value === "login") {
    return [
      { prop: "created_at", label: "时间", width: 180 },
      { prop: "username", label: "账号", width: 120 },
      { prop: "method", label: "方式", width: 90 },
      { prop: "ip", label: "IP", width: 120 },
      { prop: "success", label: "成功", width: 80 },
      { prop: "fail_reason", label: "失败原因", width: 160 },
    ];
  }
  if (tab.value === "operation") {
    return [
      { prop: "created_at", label: "时间", width: 180 },
      { prop: "actor_name", label: "操作人", width: 120 },
      { prop: "module", label: "模块", width: 120 },
      { prop: "action", label: "操作", width: 120 },
      { prop: "path", label: "路径", width: 180 },
      { prop: "success", label: "成功", width: 80 },
    ];
  }
  if (tab.value === "daily") {
    return [
      { prop: "stat_date", label: "日期", width: 120 },
      { prop: "category", label: "类别", width: 100 },
      { prop: "actor_name", label: "用户", width: 120 },
      { prop: "event", label: "事件", width: 180 },
      { prop: "total_count", label: "总数", width: 80 },
      { prop: "success_count", label: "成功", width: 80 },
      { prop: "failure_count", label: "失败", width: 80 },
      { prop: "duration_ms_sum", label: "总耗时ms", width: 110 },
      { prop: "duration_ms_max", label: "最大耗时ms", width: 120 },
    ];
  }
  return [
    { prop: "created_at", label: "时间", width: 180 },
    { prop: "table_name", label: "表", width: 140 },
    { prop: "row_id", label: "主键", width: 80 },
    { prop: "action", label: "动作", width: 90 },
    { prop: "actor_name", label: "操作人", width: 120 },
    { prop: "summary", label: "摘要", width: 200 },
  ];
});

async function load(): Promise<void> {
  loading.value = true;
  try {
    const path =
      tab.value === "login"
        ? "/api/audit/login-logs"
        : tab.value === "operation"
          ? "/api/audit/operation-logs"
          : tab.value === "change"
            ? "/api/audit/data-changes"
            : "/api/audit/daily-summary";
    const { data } = await http.get<
      Resp<
        Page<LoginLog | OperationLog | DataChangeLog | AuditDailySummary>
      >
    >(path, { params: { page: page.value, page_size: pageSize } });
    rows.value = data.data.items;
    total.value = data.data.total;
  } catch {
    rows.value = [];
  } finally {
    loading.value = false;
  }
}

function onPage(next: number): void {
  page.value = next;
  void load();
}

function onTab(): void {
  page.value = 1;
  void load();
}

async function showDetail(id: number): Promise<void> {
  try {
    const { data } = await http.get<Resp<DataChangeLog>>(
      `/api/audit/data-changes/${id}`,
    );
    const detail = data.data;
    await ElMessageBox.alert(
      JSON.stringify(
        { before: detail.before_data, after: detail.after_data },
        null,
        2,
      ),
      detail.summary,
    );
  } catch {
    // 错误提示由请求拦截器统一弹出
  }
}

onMounted(() => {
  void load();
});
</script>
