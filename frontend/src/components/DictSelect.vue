<template>
  <el-select
    :model-value="modelValue"
    :placeholder="placeholder"
    :style="{ width }"
    @update:model-value="onChange"
  >
    <el-option
      v-for="item in options"
      :key="item.value"
      :label="item.label"
      :value="item.value"
    />
  </el-select>
</template>

<script setup lang="ts">
export interface DictOption {
  label: string;
  value: string;
}

withDefaults(
  defineProps<{
    modelValue: string;
    options: DictOption[];
    placeholder?: string;
    width?: string;
  }>(),
  {
    placeholder: "请选择",
    width: "140px",
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
  change: [value: string];
}>();

function onChange(value: string): void {
  emit("update:modelValue", value);
  emit("change", value);
}
</script>
