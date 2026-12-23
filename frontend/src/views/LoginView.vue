<template>
  <div class="login-page">
    <section class="login-brand">
      <div class="login-logo">
        <BrandLogo />
        <i class="sep"></i>
        <span>{{ site.title }}</span>
      </div>
      <svg class="login-globe" viewBox="0 0 600 600" aria-hidden="true">
        <defs>
          <radialGradient id="gFill" cx="38%" cy="32%" r="75%">
            <stop offset="0" stop-color="#0f4d75" stop-opacity=".55" />
            <stop offset="1" stop-color="#04121f" stop-opacity=".2" />
          </radialGradient>
          <linearGradient id="gArc" x1="0" x2="1">
            <stop offset="0" stop-color="#2bc0ff" stop-opacity="0" />
            <stop offset=".5" stop-color="#2bc0ff" />
            <stop offset="1" stop-color="#7ee0ff" stop-opacity="0" />
          </linearGradient>
          <clipPath id="gClip"><circle cx="300" cy="300" r="200" /></clipPath>
        </defs>
        <circle class="orbit" cx="300" cy="300" r="270" stroke-dasharray="2 6" />
        <circle class="orbit" cx="300" cy="300" r="236" />
        <circle class="rim" cx="300" cy="300" r="200" />
        <g clip-path="url(#gClip)">
          <g class="grid">
            <ellipse cx="300" cy="300" rx="200" ry="60" />
            <ellipse cx="300" cy="300" rx="200" ry="125" />
            <line x1="100" y1="300" x2="500" y2="300" />
          </g>
          <g class="grid spin">
            <ellipse cx="300" cy="300" rx="60" ry="200" />
            <ellipse cx="300" cy="300" rx="125" ry="200" />
            <line x1="300" y1="100" x2="300" y2="500" />
          </g>
        </g>
        <path class="arc" d="M210 250 Q300 150 395 235" />
        <path class="arc" d="M395 235 Q440 330 350 395" />
        <circle class="dot" cx="210" cy="250" r="4" />
        <circle class="ping" cx="210" cy="250" r="6" />
        <circle class="dot" cx="395" cy="235" r="4" />
        <circle class="ping d2" cx="395" cy="235" r="6" />
        <circle class="dot" cx="350" cy="395" r="4" />
        <circle class="ping d3" cx="350" cy="395" r="6" />
      </svg>
      <div class="login-hero">
        <span class="login-eyebrow"><i></i>ADMIN CONSOLE</span>
        <h1>通用管理<br /><em>后台脚手架</em></h1>
        <p v-if="site.announcement">{{ site.announcement }}</p>
        <p v-else>本地账号与 Casdoor 统一认证共用同一套会话，登录后按角色进入管理功能。</p>
        <ul class="login-features">
          <li>统一身份认证，公司员工无需单独注册</li>
          <li>应急本地账号，便于排障与初始化</li>
          <li>管理员可管理用户角色与启用状态</li>
        </ul>
      </div>
      <div class="login-brand-foot">
        <span>内部系统 · 仅限授权员工访问</span>
        <span>© {{ year }} BLUETTI</span>
      </div>
    </section>

    <section class="login-panel">
      <div class="login-card-wrap">
        <div class="login-card">
          <h2>欢迎回来</h2>
          <p class="sub">{{ subtitle }}</p>

          <div v-if="showTabs" class="login-tabs" :data-mode="mode">
            <span class="thumb"></span>
            <button
              type="button"
              role="tab"
              :aria-selected="mode === 'sso'"
              @click="mode = 'sso'"
            >
              统一认证
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="mode === 'password'"
              @click="mode = 'password'"
            >
              账号登录
            </button>
          </div>

          <div class="login-notice err" :class="{ show: Boolean(error) }" role="status">
            {{ error }}
          </div>

          <div v-if="mode === 'sso' && auth.status?.sso_login_url" class="login-pane">
            <a class="login-btn" :href="auth.status.sso_login_url">统一身份认证登录</a>
            <div class="login-sso-meta">公司员工请使用统一账号登录，无需单独注册</div>
          </div>

          <form
            v-if="mode === 'password' && auth.status?.local_login_enabled"
            class="login-pane"
            @submit.prevent="onSubmit"
          >
            <label class="login-field">
              <span>账号</span>
              <div class="box">
                <input
                  v-model="username"
                  name="username"
                  autocomplete="username"
                  placeholder="请输入账号"
                  maxlength="64"
                  autocapitalize="none"
                  spellcheck="false"
                />
              </div>
            </label>
            <label class="login-field">
              <span>密码</span>
              <div class="box">
                <input
                  v-model="password"
                  name="password"
                  :type="showPassword ? 'text' : 'password'"
                  autocomplete="current-password"
                  placeholder="请输入密码"
                  maxlength="128"
                />
                <button
                  type="button"
                  class="login-eye"
                  :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                  @click="showPassword = !showPassword"
                >
                  {{ showPassword ? "隐" : "显" }}
                </button>
              </div>
            </label>
            <p class="login-form-foot">
              连续多次输错密码，账号将被临时锁定。忘记密码请联系管理员重置。
            </p>
            <button class="login-btn" type="submit" :disabled="submitting">
              {{ submitting ? "登录中…" : "登录" }}
            </button>
          </form>

          <div class="login-divider">登录须知</div>
          <ul class="login-tips">
            <li>在公共设备上使用后请及时退出。</li>
            <li>如无法登录或需开通权限，请联系系统管理员。</li>
          </ul>
        </div>
      </div>
      <p class="login-copyright">BLUETTI · 内部使用</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import { ApiError } from "@/api/http";
import BrandLogo from "@/components/BrandLogo.vue";
import { useAuthStore } from "@/stores/auth";
import { useSiteStore } from "@/stores/site";

const auth = useAuthStore();
const site = useSiteStore();
const router = useRouter();
const route = useRoute();
const year = new Date().getFullYear();
const username = ref("admin");
const password = ref("");
const showPassword = ref(false);
const submitting = ref(false);
const error = ref("");
const mode = ref<"sso" | "password">("password");

const showTabs = computed(
  () =>
    Boolean(auth.status?.sso_login_url) &&
    Boolean(auth.status?.local_login_enabled),
);
const subtitle = computed(() => {
  if (auth.status?.sso_login_url && auth.status.local_login_enabled) {
    return "请选择登录方式进入系统。";
  }
  if (auth.status?.sso_login_url) {
    return "请使用统一身份认证登录。";
  }
  return "请使用账号密码登录。";
});

onMounted(() => {
  if (auth.status?.sso_login_url) {
    mode.value = "sso";
  }
  const callbackError = route.query.error;
  if (typeof callbackError === "string" && callbackError) {
    error.value = callbackError;
  }
});

async function goHome(): Promise<void> {
  if (auth.mustChangePassword) {
    await router.replace("/password");
    return;
  }
  const redirect = typeof route.query.redirect === "string" ? route.query.redirect : "/";
  await router.replace(redirect);
}

async function onSubmit(): Promise<void> {
  error.value = "";
  submitting.value = true;
  try {
    await auth.loginLocal(username.value.trim(), password.value);
    await goHome();
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : "登录失败";
  } finally {
    submitting.value = false;
  }
}
</script>
