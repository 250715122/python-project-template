<template>
  <div class="login-page">
    <section class="login-brand">
      <div class="login-logo">
        <BrandLogo />
        <i class="sep"></i>
        <span>管理后台</span>
      </div>
      <div class="login-hero">
        <h1>请修改<br /><em>初始密码</em></h1>
        <p>首次登录或管理员重置后，需要先设置新密码才能继续使用系统。</p>
      </div>
    </section>
    <section class="login-panel">
      <div class="login-card-wrap">
        <div class="login-card">
          <h2>修改密码</h2>
          <p class="sub">新密码至少 10 个字符。</p>
          <div class="login-notice err" :class="{ show: Boolean(error) }">{{ error }}</div>
          <form class="login-pane" @submit.prevent="onSubmit">
            <label class="login-field">
              <span>当前密码</span>
              <div class="box">
                <input v-model="oldPassword" type="password" autocomplete="current-password" />
              </div>
            </label>
            <label class="login-field">
              <span>新密码</span>
              <div class="box">
                <input v-model="newPassword" type="password" autocomplete="new-password" />
              </div>
            </label>
            <label class="login-field">
              <span>确认新密码</span>
              <div class="box">
                <input v-model="confirm" type="password" autocomplete="new-password" />
              </div>
            </label>
            <button class="login-btn" type="submit" :disabled="submitting">
              {{ submitting ? "保存中…" : "保存并进入" }}
            </button>
            <button
              class="login-btn login-btn-secondary"
              type="button"
              :disabled="submitting"
              @click="onLogout"
            >
              退出登录
            </button>
          </form>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";

import { ApiError } from "@/api/http";
import BrandLogo from "@/components/BrandLogo.vue";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const router = useRouter();
const oldPassword = ref("");
const newPassword = ref("");
const confirm = ref("");
const error = ref("");
const submitting = ref(false);

async function onSubmit(): Promise<void> {
  error.value = "";
  if (newPassword.value.length < 10) {
    error.value = "密码至少 10 个字符";
    return;
  }
  if (newPassword.value !== confirm.value) {
    error.value = "两次输入的新密码不一致";
    return;
  }
  submitting.value = true;
  try {
    await auth.changePassword(oldPassword.value, newPassword.value);
    await router.replace("/");
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : "修改失败";
  } finally {
    submitting.value = false;
  }
}

async function onLogout(): Promise<void> {
  const redirect = await auth.logout();
  if (redirect) {
    window.location.href = redirect;
    return;
  }
  await router.replace("/login");
}
</script>
