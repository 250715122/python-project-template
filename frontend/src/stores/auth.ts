import { defineStore } from "pinia";
import { computed, ref } from "vue";

import { http, setCsrfToken } from "@/api/http";
import type { AuthStatus, LoginResult, Resp, UserOut } from "@/api/types";

export const useAuthStore = defineStore("auth", () => {
  const user = ref<UserOut | null>(null);
  const status = ref<AuthStatus | null>(null);
  const ready = ref(false);

  const isAdmin = computed(() => user.value?.role === "admin");
  const mustChangePassword = computed(
    () => Boolean(user.value?.must_change_password),
  );

  async function loadStatus(): Promise<void> {
    const { data } = await http.get<Resp<AuthStatus>>("/api/auth/status", {
      silent: true,
    });
    status.value = data.data;
  }

  async function fetchMe(): Promise<boolean> {
    try {
      const { data } = await http.get<Resp<LoginResult>>("/api/auth/me", {
        silent: true,
      });
      user.value = data.data.user;
      setCsrfToken(data.data.csrf_token);
      return true;
    } catch {
      user.value = null;
      setCsrfToken("");
      return false;
    }
  }

  async function loginLocal(username: string, password: string): Promise<void> {
    const { data } = await http.post<Resp<LoginResult>>(
      "/api/auth/login",
      { username, password },
      { silent: true },
    );
    user.value = data.data.user;
    setCsrfToken(data.data.csrf_token);
  }

  async function changePassword(
    oldPassword: string,
    newPassword: string,
  ): Promise<void> {
    await http.post(
      "/api/auth/change-password",
      {
        old_password: oldPassword,
        new_password: newPassword,
      },
      { silent: true },
    );
    await fetchMe();
  }

  function clearSession(): void {
    user.value = null;
    setCsrfToken("");
  }

  async function logout(): Promise<string | null> {
    try {
      const { data } = await http.post<Resp<{ redirect_url: string | null }>>(
        "/api/auth/logout",
        {},
        { silent: true },
      );
      clearSession();
      return data.data.redirect_url;
    } catch {
      clearSession();
      return null;
    }
  }

  async function bootstrap(): Promise<void> {
    try {
      await loadStatus();
    } catch {
      status.value = {
        provider: "local",
        local_login_enabled: true,
        sso_login_url: null,
      };
    }
    await fetchMe();
    ready.value = true;
  }

  return {
    user,
    status,
    ready,
    isAdmin,
    mustChangePassword,
    loadStatus,
    fetchMe,
    loginLocal,
    changePassword,
    clearSession,
    logout,
    bootstrap,
  };
});
