<template>
  <div class="admin-shell">
    <aside class="admin-side">
      <router-link class="admin-brand" to="/">
        <BrandLogo :full="false" />
        <span>
          {{ site.title }}
          <small>通用脚手架</small>
        </span>
      </router-link>
      <nav class="admin-nav">
        <router-link to="/" :class="{ on: route.path === '/' }">概览</router-link>
        <router-link to="/profile" :class="{ on: route.path === '/profile' }">个人中心</router-link>
        <router-link to="/chat" :class="{ on: route.path === '/chat' }">对话</router-link>
        <router-link
          v-if="auth.isAdmin"
          to="/users"
          :class="{ on: route.path === '/users' }"
        >
          用户管理
        </router-link>
        <router-link
          v-if="auth.isAdmin"
          to="/configs"
          :class="{ on: route.path === '/configs' }"
        >
          系统参数
        </router-link>
        <router-link
          v-if="auth.isAdmin"
          to="/audit"
          :class="{ on: route.path === '/audit' }"
        >
          审计日志
        </router-link>
        <router-link
          v-if="auth.isAdmin"
          to="/llm"
          :class="{ on: route.path === '/llm' }"
        >
          大模型
        </router-link>
        <router-link
          v-if="auth.isAdmin"
          to="/analytics"
          :class="{ on: route.path === '/analytics' }"
        >
          只读数据源
        </router-link>
      </nav>
      <div class="admin-side-foot">
        <div class="admin-me">
          <div class="admin-av">
            <img v-if="auth.user?.avatar" :src="auth.user.avatar" alt="" />
            <template v-else>{{ initial }}</template>
          </div>
          <div class="admin-me-text">
            <b>{{ auth.user?.display_name || auth.user?.username }}</b>
            <span>{{ auth.user?.role === "admin" ? "管理员" : "普通用户" }}</span>
          </div>
          <div class="admin-me-act">
            <button type="button" title="退出" @click="onLogout">出</button>
          </div>
        </div>
      </div>
    </aside>
    <div class="admin-main">
      <header class="admin-head">
        <div>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item :to="{ path: '/' }">管理后台</el-breadcrumb-item>
            <el-breadcrumb-item>{{ title }}</el-breadcrumb-item>
          </el-breadcrumb>
          <h1>{{ title }}</h1>
          <p>{{ subtitle }}</p>
        </div>
        <button type="button" class="theme-toggle" @click="theme.toggle()">
          {{ theme.dark ? "浅色" : "暗色" }}
        </button>
      </header>
      <div class="admin-tabs">
        <button
          v-for="item in tabs.items"
          :key="item.path"
          type="button"
          class="admin-tab"
          :class="{ on: route.path === item.path }"
          @click="router.push(item.path)"
        >
          <span>{{ item.title }}</span>
          <i
            v-if="tabs.items.length > 1"
            @click.stop="onCloseTab(item.path)"
          >×</i>
        </button>
      </div>
      <div class="admin-body">
        <router-view />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

import BrandLogo from "@/components/BrandLogo.vue";
import { useAuthStore } from "@/stores/auth";
import { useSiteStore } from "@/stores/site";
import { useTabsStore } from "@/stores/tabs";
import { useThemeStore } from "@/stores/theme";

const auth = useAuthStore();
const site = useSiteStore();
const tabs = useTabsStore();
const theme = useThemeStore();
const route = useRoute();
const router = useRouter();

const title = computed(() => String(route.meta.title || "管理后台"));
const subtitle = computed(() => String(route.meta.subtitle || ""));
const initial = computed(
  () => (auth.user?.display_name || auth.user?.username || "?").slice(0, 1),
);

watch(
  () => route.fullPath,
  () => {
    tabs.open(route);
  },
  { immediate: true },
);

async function onCloseTab(path: string): Promise<void> {
  const next = tabs.close(path);
  if (route.path === path && next) {
    await router.push(next);
  }
}

async function onLogout(): Promise<void> {
  const redirect = await auth.logout();
  tabs.reset();
  if (redirect) {
    window.location.href = redirect;
    return;
  }
  await router.replace("/login");
}
</script>
