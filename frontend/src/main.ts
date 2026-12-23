import { createPinia } from "pinia";
import { createApp } from "vue";
import ElementPlus from "element-plus";
import zhCn from "element-plus/es/locale/lang/zh-cn";
import "element-plus/dist/index.css";
import "element-plus/theme-chalk/dark/css-vars.css";

import App from "./App.vue";
import { setUnauthorizedHandler } from "./api/http";
import { registerRoleDirective } from "./directives/role";
import router from "./router";
import { useAuthStore } from "./stores/auth";
import { useTabsStore } from "./stores/tabs";
import { useThemeStore } from "./stores/theme";
import "./styles/theme.css";
import "./styles/login.css";
import "./styles/admin.css";

const app = createApp(App);
const pinia = createPinia();
app.use(pinia);
app.use(router);
app.use(ElementPlus, { locale: zhCn });
registerRoleDirective(app);

const theme = useThemeStore(pinia);
theme.init();
theme.syncForPath(window.location.pathname);
setUnauthorizedHandler(() => {
  const auth = useAuthStore(pinia);
  const tabs = useTabsStore(pinia);
  auth.clearSession();
  tabs.reset();
  if (router.currentRoute.value.path !== "/login") {
    void router.replace({
      path: "/login",
      query: { redirect: router.currentRoute.value.fullPath },
    });
  }
});

app.mount("#app");
