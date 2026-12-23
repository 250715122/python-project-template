import type { App, Directive } from "vue";

import { useAuthStore } from "@/stores/auth";

const roleDirective: Directive<HTMLElement, string> = {
  mounted(el, binding) {
    const auth = useAuthStore();
    if (auth.user?.role !== binding.value) {
      el.style.display = "none";
    }
  },
  updated(el, binding) {
    const auth = useAuthStore();
    el.style.display = auth.user?.role === binding.value ? "" : "none";
  },
};

export function registerRoleDirective(app: App): void {
  app.directive("role", roleDirective);
}
