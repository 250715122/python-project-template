import { defineStore } from "pinia";
import { ref } from "vue";
import type { RouteLocationNormalizedLoaded } from "vue-router";

export interface TabItem {
  path: string;
  title: string;
}

export const useTabsStore = defineStore("tabs", () => {
  const items = ref<TabItem[]>([{ path: "/", title: "概览" }]);

  function open(route: RouteLocationNormalizedLoaded): void {
    if (route.meta.public || route.meta.password) {
      return;
    }
    const path = route.path;
    const title = String(route.meta.title || "未命名");
    const existing = items.value.find((item) => item.path === path);
    if (existing) {
      existing.title = title;
      return;
    }
    items.value.push({ path, title });
  }

  function close(path: string): string | null {
    if (items.value.length <= 1) {
      return null;
    }
    const index = items.value.findIndex((item) => item.path === path);
    if (index < 0) {
      return null;
    }
    items.value.splice(index, 1);
    const fallback = items.value[Math.max(0, index - 1)];
    return fallback?.path ?? "/";
  }

  function reset(): void {
    items.value = [{ path: "/", title: "概览" }];
  }

  return { items, open, close, reset };
});
