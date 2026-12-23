<template>
  <div class="admin-card">
    <div class="admin-card-h">
      <h2>个人信息</h2>
    </div>
    <div class="admin-card-b">
      <p>账号：{{ auth.user?.username }}</p>
      <p style="margin-top: 8px">显示名：{{ auth.user?.display_name }}</p>
      <p style="margin-top: 8px">邮箱：{{ auth.user?.email || "—" }}</p>
      <p style="margin-top: 8px">角色：{{ auth.user?.role }}</p>
      <p v-if="auth.status?.local_login_enabled" style="margin-top: 16px">
        <router-link to="/password">修改密码</router-link>
      </p>
      <div style="margin-top: 16px">
        <p class="hint">
          通用文件选择组件示例。当前脚手架未接入对象存储，选择结果不会上传。
        </p>
        <FilePick @pick="onPick" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";

import FilePick from "@/components/FilePick.vue";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();

function onPick(file: File): void {
  ElMessage.success(`已选择 ${file.name}`);
}
</script>

<style scoped>
.hint {
  margin: 0 0 8px;
  color: var(--muted);
  font-size: 13px;
}
</style>
