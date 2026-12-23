<template>
  <div>
    <div class="admin-kpis">
      <div class="admin-card admin-kpi">
        <span>当前账号</span>
        <b>{{ auth.user?.username }}</b>
      </div>
      <div class="admin-card admin-kpi">
        <span>角色</span>
        <b>{{ auth.user?.role === "admin" ? "管理员" : "普通用户" }}</b>
      </div>
      <div class="admin-card admin-kpi">
        <span>登录方式</span>
        <b>{{ overview?.auth_provider === "casdoor" ? "Casdoor" : "本地账号" }}</b>
      </div>
    </div>
    <div v-if="overview?.site.announcement" class="admin-card" style="margin-top: 16px">
      <div class="admin-card-h">
        <h2>站点公告</h2>
      </div>
      <div class="admin-card-b">
        <p>{{ overview.site.announcement }}</p>
      </div>
    </div>
    <div class="admin-card" style="margin-top: 16px">
      <div class="admin-card-h">
        <h2>会话状态</h2>
      </div>
      <div class="admin-card-b">
        <p>显示名：{{ auth.user?.display_name }}</p>
        <p style="margin-top: 8px">邮箱：{{ auth.user?.email || "—" }}</p>
        <p style="margin-top: 8px">
          上次登录：{{ auth.user?.last_login_at || "—" }}
        </p>
      </div>
    </div>
    <div class="admin-card" style="margin-top: 16px">
      <div class="admin-card-h">
        <h2>能力状态</h2>
      </div>
      <div class="admin-card-b">
        <el-table :data="overview?.capabilities || []" stripe>
          <el-table-column prop="name" label="能力" min-width="140" />
          <el-table-column label="启用" width="100">
            <template #default="{ row }">
              {{ row.enabled ? "是" : "否" }}
            </template>
          </el-table-column>
          <el-table-column label="状态" width="120">
            <template #default="{ row }">
              {{ readyText(row.ready) }}
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";

import { http } from "@/api/http";
import type { OverviewOut, Resp } from "@/api/types";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const overview = ref<OverviewOut | null>(null);

function readyText(ready: string): string {
  if (ready === "ok") return "正常";
  if (ready === "down") return "不可用";
  if (ready === "on") return "已启用";
  return "未启用";
}

onMounted(async () => {
  try {
    const { data } = await http.get<Resp<OverviewOut>>("/api/system/overview");
    overview.value = data.data;
  } catch {
    overview.value = null;
  }
});
</script>
