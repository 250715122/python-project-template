<template>
  <div>
    <div class="admin-card">
      <div class="admin-card-h">
        <h2>运行时参数</h2>
        <div class="actions">
          <el-button size="small" @click="exportSnapshot">导出快照</el-button>
          <el-button size="small" @click="importOpen = true">导入快照</el-button>
        </div>
      </div>
      <div class="admin-card-b">
        <p class="hint">
          这里只改运行参数，保存后立即生效。数据库、Redis、密钥等启动配置见下方，改完需要重启。
        </p>
        <el-table v-loading="loading" :data="items" stripe>
          <el-table-column prop="group_name" label="分组" width="90" />
          <el-table-column prop="label" label="参数" min-width="150" />
          <el-table-column prop="description" label="说明" min-width="200" />
          <el-table-column label="来源" width="100">
            <template #default="{ row }">
              {{ sourceText(row.source) }}
            </template>
          </el-table-column>
          <el-table-column label="生效" width="90">
            <template #default="{ row }">
              {{ row.requires_restart ? "需重启" : "立即" }}
            </template>
          </el-table-column>
          <el-table-column label="当前值" min-width="160">
            <template #default="{ row }">
              <el-switch
                v-if="row.value_type === 'bool'"
                :model-value="row.value === 'true'"
                @change="(val: boolean) => save(row, val)"
              />
              <DictSelect
                v-else-if="row.value_type === 'enum'"
                :model-value="row.value"
                :options="enumOptions(row)"
                @change="(val: string) => save(row, val)"
              />
              <span v-else>{{ displayValue(row) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <el-button
                v-if="row.value_type === 'int' || row.value_type === 'str'"
                size="small"
                @click="edit(row)"
              >
                修改
              </el-button>
              <el-button size="small" @click="showHistory(row)">历史</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <div class="admin-card" style="margin-top: 16px">
      <div class="admin-card-h">
        <h2>部署配置</h2>
      </div>
      <div class="admin-card-b">
        <p class="hint">
          这些项来自环境变量，后台只读。密钥只显示是否已配置。修改后需要重启进程。
        </p>
        <el-table v-loading="bootLoading" :data="bootstrap" stripe>
          <el-table-column prop="group_name" label="分组" width="100" />
          <el-table-column prop="label" label="参数" min-width="150" />
          <el-table-column prop="key" label="环境变量" min-width="180" />
          <el-table-column prop="value" label="当前值" min-width="140" />
          <el-table-column label="生效" width="90">
            <template #default>需重启</template>
          </el-table-column>
          <el-table-column prop="description" label="说明" min-width="220" />
        </el-table>
      </div>
    </div>
  </div>

  <FormDialog
    v-model="dialogOpen"
    :title="editing?.label || '修改参数'"
    :saving="saving"
    @submit="submitEdit"
  >
    <p class="hint">{{ editing?.description }}</p>
    <el-input v-model="draft" />
  </FormDialog>

  <FormDialog
    v-model="importOpen"
    title="导入加密快照"
    :saving="importing"
    @submit="importSnapshot"
  >
    <p class="hint">粘贴此前导出的密文。需要与当前 APP_SECRET_KEY 一致。</p>
    <el-input v-model="importText" type="textarea" :rows="6" />
  </FormDialog>

  <el-dialog v-model="historyOpen" :title="historyTitle" width="760px">
    <el-table :data="history" stripe>
      <el-table-column prop="created_at" label="时间" min-width="170" />
      <el-table-column prop="actor_name" label="操作人" width="100" />
      <el-table-column prop="action" label="动作" width="90" />
      <el-table-column prop="old_value" label="旧值" min-width="120" />
      <el-table-column prop="new_value" label="新值" min-width="120" />
      <el-table-column label="操作" width="90">
        <template #default="{ row }">
          <el-button size="small" @click="rollback(row.id)">回滚</el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-dialog>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onMounted, ref } from "vue";

import { http } from "@/api/http";
import type {
  BootstrapConfigItem,
  ConfigHistoryItem,
  ConfigItem,
  ConfigSnapshot,
  Resp,
} from "@/api/types";
import DictSelect from "@/components/DictSelect.vue";
import FormDialog from "@/components/FormDialog.vue";
import { useSiteStore } from "@/stores/site";

const site = useSiteStore();
const items = ref<ConfigItem[]>([]);
const bootstrap = ref<BootstrapConfigItem[]>([]);
const loading = ref(false);
const bootLoading = ref(false);
const saving = ref(false);
const dialogOpen = ref(false);
const editing = ref<ConfigItem | null>(null);
const draft = ref("");
const importOpen = ref(false);
const importing = ref(false);
const importText = ref("");
const historyOpen = ref(false);
const historyKey = ref("");
const historyLabel = ref("");
const history = ref<ConfigHistoryItem[]>([]);

const historyTitle = computed(() =>
  historyLabel.value ? `${historyLabel.value} 变更历史` : "变更历史",
);

function sourceText(source: string): string {
  if (source === "database") {
    return "后台修改";
  }
  if (source === "code") {
    return "代码默认";
  }
  return "环境默认";
}

function displayValue(row: ConfigItem): string {
  if (row.value_type === "bool") {
    return row.value === "true" ? "是" : "否";
  }
  return row.value || "—";
}

function enumOptions(row: ConfigItem): Array<{ label: string; value: string }> {
  return row.choices.map((choice) => ({
    value: choice,
    label: choice === "admin" ? "管理员" : "普通用户",
  }));
}

async function load(): Promise<void> {
  loading.value = true;
  try {
    const { data } = await http.get<Resp<ConfigItem[]>>("/api/system/configs");
    items.value = data.data.map((item) => ({
      ...item,
      choices: item.choices ?? [],
    }));
  } catch {
    items.value = [];
  } finally {
    loading.value = false;
  }
}

async function loadBootstrap(): Promise<void> {
  bootLoading.value = true;
  try {
    const { data } = await http.get<Resp<BootstrapConfigItem[]>>(
      "/api/system/bootstrap-configs",
    );
    bootstrap.value = data.data;
  } catch {
    bootstrap.value = [];
  } finally {
    bootLoading.value = false;
  }
}

async function save(
  row: ConfigItem,
  value: string | number | boolean,
): Promise<void> {
  try {
    await http.patch(`/api/system/configs/${row.key}`, { value });
    ElMessage.success("已保存");
    await load();
    if (row.key === "site.title" || row.key === "site.announcement") {
      await site.load();
    }
  } catch {
    await load();
  }
}

function edit(row: ConfigItem): void {
  editing.value = row;
  draft.value = row.value;
  dialogOpen.value = true;
}

async function submitEdit(): Promise<void> {
  const row = editing.value;
  if (!row) {
    return;
  }
  saving.value = true;
  try {
    const next = row.value_type === "int" ? Number(draft.value) : draft.value;
    await save(row, next);
    dialogOpen.value = false;
  } finally {
    saving.value = false;
  }
}

async function showHistory(row: ConfigItem): Promise<void> {
  historyKey.value = row.key;
  historyLabel.value = row.label;
  const { data } = await http.get<Resp<ConfigHistoryItem[]>>(
    `/api/system/configs/${row.key}/history`,
  );
  history.value = data.data;
  historyOpen.value = true;
}

async function rollback(historyId: number): Promise<void> {
  try {
    await ElMessageBox.confirm("确认恢复到这条记录的旧值？", "回滚参数");
    await http.post(`/api/system/config-history/${historyId}/rollback`);
    ElMessage.success("已回滚");
    historyOpen.value = false;
    await load();
    if (
      historyKey.value === "site.title" ||
      historyKey.value === "site.announcement"
    ) {
      await site.load();
    }
  } catch {
    // 取消或错误提示由拦截器处理
  }
}

async function exportSnapshot(): Promise<void> {
  const { data } = await http.get<Resp<ConfigSnapshot>>(
    "/api/system/configs/export",
  );
  await ElMessageBox.alert(data.data.ciphertext, "加密快照", {
    confirmButtonText: "关闭",
  });
}

async function importSnapshot(): Promise<void> {
  importing.value = true;
  try {
    await http.post("/api/system/configs/import", {
      ciphertext: importText.value.trim(),
    });
    ElMessage.success("已导入");
    importOpen.value = false;
    importText.value = "";
    await load();
    await site.load();
  } catch {
    // 错误提示由请求拦截器统一弹出
  } finally {
    importing.value = false;
  }
}

onMounted(() => {
  void load();
  void loadBootstrap();
});
</script>

<style scoped>
.hint {
  margin: 0 0 16px;
  color: var(--muted);
  font-size: 13px;
}
.actions {
  display: flex;
  gap: 8px;
}
</style>
