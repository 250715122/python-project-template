import { defineStore } from "pinia";
import { ref } from "vue";

import { http } from "@/api/http";
import type { Resp, SiteInfo } from "@/api/types";

const DEFAULT_TITLE = "管理后台";

export const useSiteStore = defineStore("site", () => {
  const title = ref(DEFAULT_TITLE);
  const announcement = ref("");

  async function load(): Promise<void> {
    try {
      const { data } = await http.get<Resp<SiteInfo>>("/api/system/site", {
        silent: true,
      });
      title.value = data.data.title.trim() || DEFAULT_TITLE;
      announcement.value = data.data.announcement;
    } catch {
      title.value = DEFAULT_TITLE;
      announcement.value = "";
    }
    document.title = title.value;
  }

  return { title, announcement, load };
});
