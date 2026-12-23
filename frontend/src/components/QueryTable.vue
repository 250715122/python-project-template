<template>
  <div>
    <div v-if="$slots.toolbar" class="admin-toolbar query-toolbar">
      <slot name="toolbar" />
    </div>
    <el-table v-loading="loading" :data="data" stripe>
      <slot />
    </el-table>
    <div class="admin-toolbar" style="margin-top: 16px">
      <el-pagination
        :current-page="page"
        layout="total, prev, pager, next"
        :page-size="pageSize"
        :total="total"
        @current-change="onPage"
      />
    </div>
  </div>
</template>

<script setup lang="ts" generic="T">
defineProps<{
  data: T[];
  loading?: boolean;
  total: number;
  page: number;
  pageSize: number;
}>();

const emit = defineEmits<{
  pageChange: [page: number];
}>();

function onPage(next: number): void {
  emit("pageChange", next);
}
</script>

<style scoped>
.query-toolbar {
  justify-content: flex-start;
  gap: 8px;
}
</style>
