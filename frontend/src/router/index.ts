import { createRouter, createWebHistory } from "vue-router";

import { useAuthStore } from "@/stores/auth";
import { useThemeStore } from "@/stores/theme";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: "/login",
      component: () => import("@/views/LoginView.vue"),
      meta: { public: true },
    },
    {
      path: "/password",
      component: () => import("@/views/PasswordView.vue"),
      meta: { password: true },
    },
    {
      path: "/",
      component: () => import("@/layouts/AdminLayout.vue"),
      children: [
        {
          path: "",
          component: () => import("@/views/HomeView.vue"),
          meta: { title: "概览", subtitle: "当前登录与会话状态" },
        },
        {
          path: "profile",
          component: () => import("@/views/ProfileView.vue"),
          meta: { title: "个人中心", subtitle: "账号资料" },
        },
        {
          path: "users",
          component: () => import("@/views/UsersView.vue"),
          meta: {
            title: "用户管理",
            subtitle: "角色与启用状态",
            roles: ["admin"],
          },
        },
        {
          path: "configs",
          component: () => import("@/views/ConfigView.vue"),
          meta: {
            title: "系统参数",
            subtitle: "运行时可调，保存后立即生效",
            roles: ["admin"],
          },
        },
        {
          path: "audit",
          component: () => import("@/views/AuditView.vue"),
          meta: {
            title: "审计日志",
            subtitle: "登录、操作与数据变更",
            roles: ["admin"],
          },
        },
        {
          path: "chat",
          component: () => import("@/views/ChatView.vue"),
          meta: { title: "对话", subtitle: "流式大模型对话" },
        },
        {
          path: "llm",
          component: () => import("@/views/LlmAdminView.vue"),
          meta: {
            title: "大模型",
            subtitle: "通道、主备与调用日志",
            roles: ["admin"],
          },
        },
        {
          path: "analytics",
          component: () => import("@/views/AnalyticsView.vue"),
          meta: {
            title: "只读数据源",
            subtitle: "连通性与查询保护参数",
            roles: ["admin"],
          },
        },
        {
          path: ":pathMatch(.*)*",
          component: () => import("@/views/NotFoundView.vue"),
          meta: { title: "页面不存在", subtitle: "请从左侧菜单重新进入" },
        },
      ],
    },
  ],
});

router.beforeEach(async (to) => {
  const auth = useAuthStore();
  if (!auth.ready) {
    await auth.bootstrap();
  }
  if (to.meta.public) {
    if (auth.user) {
      return auth.mustChangePassword ? "/password" : "/";
    }
    return true;
  }
  if (!auth.user) {
    return { path: "/login", query: { redirect: to.fullPath } };
  }
  if (auth.mustChangePassword && !to.meta.password) {
    return "/password";
  }
  const roles = to.matched
    .map((record) => record.meta.roles)
    .find((item): item is string[] => Array.isArray(item));
  if (roles && auth.user && !roles.includes(auth.user.role)) {
    return "/";
  }
  return true;
});

router.afterEach((to) => {
  useThemeStore().syncForPath(to.path);
});

export default router;
