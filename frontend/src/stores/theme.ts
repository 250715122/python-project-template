import { defineStore } from "pinia";
import { ref } from "vue";

const STORAGE_KEY = "admin-theme";

function readDark(): boolean {
  return localStorage.getItem(STORAGE_KEY) === "dark";
}

function applyDark(dark: boolean): void {
  document.documentElement.classList.toggle("dark", dark);
}

function persistDark(dark: boolean): void {
  localStorage.setItem(STORAGE_KEY, dark ? "dark" : "light");
}

function isAuthPage(path: string): boolean {
  return path === "/login" || path === "/password";
}

export const useThemeStore = defineStore("theme", () => {
  const dark = ref(readDark());

  function init(): void {
    dark.value = readDark();
    applyDark(dark.value);
  }

  function toggle(): void {
    dark.value = !dark.value;
    persistDark(dark.value);
    applyDark(dark.value);
  }

  function syncForPath(path: string): void {
    applyDark(!isAuthPage(path) && dark.value);
  }

  return { dark, init, toggle, syncForPath };
});
