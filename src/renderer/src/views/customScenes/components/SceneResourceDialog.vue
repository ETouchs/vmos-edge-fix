<template>
  <vmos-dialog
    v-model="visible"
    :title="`查看${resource?.name || '场景资源'} · ${scene?.displayName || ''}`"
    width="1100px"
  >
    <el-alert
      v-if="resource?.description"
      :title="resource.description"
      type="info"
      :closable="false"
      show-icon
      class="resource-description"
    />
    <el-table v-loading="loading" :data="rows" height="520" empty-text="暂无数据" border>
      <el-table-column
        v-for="column in columns"
        :key="column.key"
        :prop="column.key"
        :label="column.label"
        min-width="180"
        show-overflow-tooltip
      >
        <template #default="{ row }">
          {{ formatCell(row[column.key]) }}
        </template>
      </el-table-column>
    </el-table>
    <div class="resource-pagination">
      <span>共 {{ total }} 条</span>
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :page-sizes="[20, 50, 100, 200]"
        :total="total"
        layout="sizes, prev, pager, next"
        @current-change="load"
        @size-change="handlePageSizeChange"
      />
    </div>
    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
      <el-button :loading="loading" @click="load()">刷新</el-button>
    </template>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ipc } from '@renderer/core/ipc'
import {
  CUSTOM_SCENE_EVENTS,
  type CustomSceneRecord,
  type SceneResourceManifest,
  type SceneResourceView,
  type SceneResourceViewerColumn
} from '@shared/ipc/customScene.types'

const visible = ref(false)
const loading = ref(false)
const scene = ref<CustomSceneRecord>()
const resource = ref<SceneResourceManifest>()
const columns = ref<SceneResourceViewerColumn[]>([])
const rows = ref<Array<Record<string, string | number | null>>>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)

const open = async (record: CustomSceneRecord, definition: SceneResourceManifest) => {
  scene.value = record
  resource.value = definition
  page.value = 1
  rows.value = []
  columns.value = []
  total.value = 0
  visible.value = true
  await load()
}

const load = async () => {
  if (!scene.value || !resource.value) return
  loading.value = true
  try {
    const result = await ipc.invoke<SceneResourceView>(CUSTOM_SCENE_EVENTS.VIEW_RESOURCE, {
      sceneId: scene.value.id,
      resourceId: resource.value.id,
      page: page.value,
      pageSize: pageSize.value
    })
    if (!result.success || !result.data) {
      throw new Error(result.error || `查看${resource.value.name}失败`)
    }
    columns.value = result.data.columns
    rows.value = result.data.rows
    total.value = result.data.total
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : String(error))
  } finally {
    loading.value = false
  }
}

const handlePageSizeChange = async () => {
  page.value = 1
  await load()
}

const formatCell = (value: string | number | null) => {
  if (value === null || value === undefined || value === '') return '--'
  if (typeof value !== 'string') return String(value)
  if (value.startsWith('[')) {
    try {
      const parsed = JSON.parse(value)
      if (Array.isArray(parsed)) return parsed.join(' / ')
    } catch {
      // Hook 返回的普通文本按原值展示。
    }
  }
  return value
}

defineExpose({ open })
</script>

<style scoped>
.resource-description {
  margin-bottom: 12px;
}

.resource-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 14px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
</style>
