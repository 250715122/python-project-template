<template>
  <div class="admin-card">
    <div class="admin-card-h">
      <h2>用户列表</h2>
    </div>
    <div class="admin-card-b">
      <QueryTable
        :data="items"
        :loading="loading"
        :page="page"
        :page-size="pageSize"
        :total="total"
        @page-change="onPage"
      >
        <el-table-column prop="username" label="账号" min-width="120" />
        <el-table-column prop="display_name" label="显示名" min-width="140" />
        <el-table-column prop="email" label="邮箱" min-width="180" />
        <el-table-column label="角色" width="110">
          <template #default="{ row }">
            {{ row.role === "admin" ? "管理员" : "普通用户" }}
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            {{ row.is_active ? "启用" : "停用" }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="320">
          <template #default="{ row }">
            <el-button
              v-role="'admin'"
              size="small"
              :disabled="row.id === auth.user?.id"
              @click="toggleRole(row)"
            >
              {{ row.role === "admin" ? "设为普通用户" : "设为管理员" }}
            </el-button>
            <el-button
              v-role="'admin'"
              size="small"
              :type="row.is_active ? 'danger' : 'primary'"
              :disabled="row.id === auth.user?.id"
              @click="toggleActive(row)"
            >
              {{ row.is_active ? "停用" : "启用" }}
            </el-button>
            <el-button
              v-role="'admin'"
              size="small"
              :disabled="row.id === auth.user?.id"
              @click="resetPassword(row)"
            >
              重置密码
            </el-button>
          </template>
        </el-table-column>
      </QueryTable>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { onMounted, ref } from "vue";

import { http } from "@/api/http";
import type { Page, Resp, Role, UserOut } from "@/api/types";
import QueryTable from "@/components/QueryTable.vue";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const items = ref<UserOut[]>([]);
const total = ref(0);
const page = ref(1);
const pageSize = 20;
const loading = ref(false);

async function load(): Promise<void> {
  loading.value = true;
  try {
    const { data } = await http.get<Resp<Page<UserOut>>>("/api/users", {
      params: { page: page.value, page_size: pageSize },
    });
    items.value = data.data.items;
    total.value = data.data.total;
  } catch {
    items.value = [];
  } finally {
    loading.value = false;
  }
}

function onPage(next: number): void {
  page.value = next;
  void load();
}

async function toggleRole(row: UserOut): Promise<void> {
  const role: Role = row.role === "admin" ? "user" : "admin";
  try {
    await http.patch(`/api/users/${row.id}/role`, { role });
    ElMessage.success("角色已更新");
    await load();
  } catch {
    // 错误提示由请求拦截器统一弹出
  }
}

async function toggleActive(row: UserOut): Promise<void> {
  try {
    await http.patch(`/api/users/${row.id}/active`, {
      is_active: !row.is_active,
    });
    ElMessage.success(row.is_active ? "已停用" : "已启用");
    await load();
  } catch {
    // 错误提示由请求拦截器统一弹出
  }
}

async function resetPassword(row: UserOut): Promise<void> {
  try {
    const { value } = await ElMessageBox.prompt(
      "新密码至少 10 个字符。重置后该用户需重新登录并修改密码。",
      `重置 ${row.username} 的密码`,
      {
        inputType: "password",
        inputPlaceholder: "新密码",
        inputValidator: (text: string) =>
          text.length >= 10 || "密码至少 10 个字符",
      },
    );
    await http.patch(`/api/users/${row.id}/password`, {
      new_password: value,
    });
    ElMessage.success("密码已重置");
  } catch {
    // 取消或错误提示由拦截器处理
  }
}

onMounted(() => {
  void load();
});
</script>
