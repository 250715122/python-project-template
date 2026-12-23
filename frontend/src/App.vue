<template>
  <router-view />
</template>

<script setup lang="ts">
import { onMounted } from "vue";
import { useRouter } from "vue-router";

import { useSiteStore } from "@/stores/site";
import { useThemeStore } from "@/stores/theme";

const site = useSiteStore();
const theme = useThemeStore();
const router = useRouter();

onMounted(() => {
  theme.init();
  theme.syncForPath(router.currentRoute.value.path);
  void site.load();
});
</script>
