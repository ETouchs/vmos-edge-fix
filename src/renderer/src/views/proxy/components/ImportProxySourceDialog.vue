<template>
  <vmos-dialog
    v-model="visible"
    :title="t('proxy.importSourceTitle')"
    width="800px"
    :show-close="!importing"
    append-to-body
    @closed="reset"
  >
    <el-upload
      v-if="items.length === 0"
      drag
      action=""
      accept=".json"
      :auto-upload="false"
      :show-file-list="false"
      :on-change="handleFileChange"
    >
      <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
      <div class="el-upload__text">
        {{ t('proxy.sourceDragFileTip') }} <em>{{ t('proxy.clickUpload') }}</em>
      </div>
      <template #tip>
        <div class="el-upload__tip">{{ t('proxy.sourceFileFormatTip') }}</div>
      </template>
    </el-upload>

    <template v-else>
      <div class="source-summary">
        <span>{{ t('proxy.sourceTotalCount', { count: items.length }) }}</span>
        <el-tag type="success">
          {{ t('proxy.sourceValidCount', { count: validItems.length }) }}
        </el-tag>
        <el-tag v-if="invalidItems.length" type="danger">
          {{ t('proxy.sourceInvalidCount', { count: invalidItems.length }) }}
        </el-tag>
        <el-button size="small" plain @click="reset">{{ t('proxy.reUpload') }}</el-button>
      </div>

      <el-table :data="items" height="380" border>
        <el-table-column type="index" width="60" />
        <el-table-column prop="name" :label="t('proxy.previewName')" min-width="150">
          <template #default="{ row }">{{ row.item?.name || '-' }}</template>
        </el-table-column>
        <el-table-column prop="protocol" :label="t('proxy.previewProtocol')" width="100">
          <template #default="{ row }">{{ row.item?.protocol || '-' }}</template>
        </el-table-column>
        <el-table-column prop="host" :label="t('proxy.previewHost')" min-width="160">
          <template #default="{ row }">{{ row.item?.host || '-' }}</template>
        </el-table-column>
        <el-table-column prop="port" :label="t('proxy.previewPort')" width="90">
          <template #default="{ row }">{{ row.item?.port ?? '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('proxy.previewStatus')" min-width="180">
          <template #default="{ row }">
            <el-tag v-if="row.valid" type="success" size="small">
              {{ t('proxy.sourceValid') }}
            </el-tag>
            <span v-else class="invalid-reason">{{ row.error }}</span>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <template #footer>
      <el-button :disabled="importing" @click="visible = false">{{ t('common.cancel') }}</el-button>
      <el-button
        type="primary"
        :disabled="validItems.length === 0"
        :loading="importing"
        @click="handleImport"
      >
        {{ t('proxy.confirmImport', { count: validItems.length }) }}
      </el-button>
    </template>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { computed, ref, toRaw } from 'vue'
import { ElMessage, type UploadFile } from 'element-plus'
import { UploadFilled } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import { ipc } from '@renderer/core/ipc'
import { PROXY_EVENTS } from '@shared/ipc/proxy.types'
import type { Proxy } from '@shared/ipc/data.types'

type SourceProxy = Omit<Proxy, 'id' | 'groupId' | 'createTime' | 'lastCheckStatus'>

interface ParsedItem {
  valid: boolean
  item?: SourceProxy
  error?: string
}

const VALID_PROTOCOLS: Proxy['protocol'][] = [
  'http',
  'https',
  'socks5',
  'vmess',
  'ss',
  'ssr',
  'vless'
]

const { t } = useI18n()
const emit = defineEmits<{ imported: [] }>()
const visible = ref(false)
const targetGroupId = ref('proxy_default')
const importing = ref(false)
const items = ref<ParsedItem[]>([])
const validItems = computed(() => items.value.filter((item) => item.valid && item.item))
const invalidItems = computed(() => items.value.filter((item) => !item.valid))

const asOptionalString = (value: unknown): string | undefined =>
  typeof value === 'string' && value ? value : undefined

const parseItem = (raw: unknown): ParsedItem => {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    return { valid: false, error: t('proxy.sourceInvalidObject') }
  }

  const source = raw as Record<string, unknown>
  if (!VALID_PROTOCOLS.includes(source.protocol as Proxy['protocol'])) {
    return { valid: false, error: t('proxy.sourceInvalidProtocol') }
  }
  if (!source.host || typeof source.host !== 'string') {
    return { valid: false, error: t('proxy.sourceInvalidHost') }
  }

  const port = Number(source.port)
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    return { valid: false, error: t('proxy.sourceInvalidPort') }
  }

  return {
    valid: true,
    item: {
      name: asOptionalString(source.name) ?? `${source.host}:${port}`,
      protocol: source.protocol as Proxy['protocol'],
      host: source.host,
      port,
      username: asOptionalString(source.username),
      password: asOptionalString(source.password),
      rawLink: asOptionalString(source.rawLink),
      ip: asOptionalString(source.ip),
      country: asOptionalString(source.country),
      timezone: asOptionalString(source.timezone),
      loc: asOptionalString(source.loc)
    }
  }
}

const readFile = (file: File): Promise<string> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(new Error(t('proxy.fileReadFailed')))
    reader.readAsText(file)
  })

const handleFileChange = async (uploadFile: UploadFile) => {
  const file = uploadFile.raw
  if (!file) return
  if (!file.name.toLowerCase().endsWith('.json')) {
    ElMessage.error(t('proxy.sourceJsonOnly'))
    return
  }

  try {
    const parsed = JSON.parse(await readFile(file))
    if (!Array.isArray(parsed)) {
      throw new Error(t('proxy.sourceRootArray'))
    }
    if (parsed.length === 0) {
      throw new Error(t('proxy.sourceArrayEmpty'))
    }
    items.value = parsed.map(parseItem)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('proxy.fileParseFailed'))
  }
}

const handleImport = async () => {
  if (!validItems.value.length || importing.value) return
  importing.value = true
  try {
    const res = await ipc.invoke<{ success: number; failed: number; errors: string[] }>(
      PROXY_EVENTS.BATCH_ADD_PROXY,
      validItems.value.map((entry) => ({
        ...toRaw(entry.item!),
        groupId: targetGroupId.value
      }))
    )
    if (!res.success || !res.data) {
      ElMessage.error(res.error || t('proxy.importFailed'))
      return
    }

    if (res.data.failed > 0) {
      ElMessage.warning(
        t('proxy.importPartial', { success: res.data.success, failed: res.data.failed })
      )
    } else {
      ElMessage.success(t('proxy.importSuccess', { count: res.data.success }))
    }
    emit('imported')
    visible.value = false
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('proxy.importSystemError'))
  } finally {
    importing.value = false
  }
}

const reset = () => {
  importing.value = false
  items.value = []
}

const open = (groupId: string = 'proxy_default') => {
  targetGroupId.value = groupId
  reset()
  visible.value = true
}

defineExpose({ open })
</script>

<style scoped lang="scss">
.source-summary {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;

  .el-button {
    margin-left: auto;
  }
}

.invalid-reason {
  color: var(--el-color-danger);
  font-size: 12px;
}
</style>
