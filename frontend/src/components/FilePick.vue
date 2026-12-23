<template>
  <div class="file-pick">
    <el-button @click="input?.click()">{{ buttonText }}</el-button>
    <span class="file-name">{{ fileName || "未选择文件" }}</span>
    <input
      ref="input"
      class="file-input"
      type="file"
      :accept="accept"
      @change="onChange"
    />
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";

withDefaults(
  defineProps<{
    accept?: string;
    buttonText?: string;
  }>(),
  {
    accept: "",
    buttonText: "选择文件",
  },
);

const emit = defineEmits<{
  pick: [file: File];
}>();

const input = ref<HTMLInputElement | null>(null);
const fileName = ref("");

function onChange(event: Event): void {
  const target = event.target as HTMLInputElement;
  const file = target.files?.[0];
  if (!file) {
    return;
  }
  fileName.value = file.name;
  emit("pick", file);
}
</script>

<style scoped>
.file-pick {
  display: flex;
  align-items: center;
  gap: 12px;
}
.file-name {
  color: var(--muted);
  font-size: 13px;
}
.file-input {
  display: none;
}
</style>
