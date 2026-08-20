<template>
  <div class="proxy-manage-container">
    <aside class="group-sidebar">
      <div class="group-sidebar-header">
        <span>{{ t('proxy.proxyGroups') }}</span>
        <el-button link type="primary" :title="t('proxy.addGroup')" @click="handleAddGroup">
          <el-icon><Plus /></el-icon>
        </el-button>
      </div>
      <div class="group-list">
        <div
          role="button"
          tabindex="0"
          :class="['group-item', { active: selectedGroupId === ALL_GROUPS }]"
          @click="handleSelectGroup(ALL_GROUPS)"
          @keyup.enter="handleSelectGroup(ALL_GROUPS)"
        >
          <el-icon><Folder /></el-icon>
          <span>{{ t('proxy.allProxies') }}</span>
        </div>
        <div
          v-for="group in proxyGroups"
          :key="group.id"
          role="button"
          tabindex="0"
          :class="['group-item', { active: selectedGroupId === group.id }]"
          @click="handleSelectGroup(group.id)"
          @keyup.enter="handleSelectGroup(group.id)"
        >
          <el-icon><Folder /></el-icon>
          <span class="group-name" :title="group.name">{{ group.name }}</span>
          <el-dropdown
            trigger="click"
            @click.stop
            @command="(command) => handleGroupCommand(command, group)"
          >
            <el-button link class="group-more" @click.stop>
              <el-icon><MoreFilled /></el-icon>
            </el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="rename">{{ t('common.edit') }}</el-dropdown-item>
                <el-dropdown-item
                  command="delete"
                  divided
                  :disabled="group.id === DEFAULT_PROXY_GROUP_ID"
                >
                  {{ t('common.delete') }}
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </div>
    </aside>

    <main class="proxy-content">
      <!-- 查询表单 -->
      <div v-loading="loading" class="search-form-container">
        <el-form
          ref="searchFormRef"
          :model="searchForm"
          inline
          class="search-form"
          @submit.prevent
          @keyup.enter="handleSearch"
        >
          <el-form-item :label="t('proxy.name')" prop="name" class="form-item">
            <el-input
              v-model.trim="searchForm.name"
              :placeholder="t('proxy.namePlaceholder')"
              clearable
              class="search-input"
            />
          </el-form-item>
          <el-form-item :label="t('proxy.host')" prop="host" class="form-item">
            <el-input
              v-model.trim="searchForm.host"
              :placeholder="t('proxy.hostPlaceholder')"
              clearable
              class="search-input"
            />
          </el-form-item>
          <el-form-item class="form-item-actions">
            <el-button type="primary" :loading="loading" @click="handleSearch">
              <el-icon class="el-icon--left"><Search /></el-icon>
              {{ t('common.search') }}
            </el-button>
            <el-button :loading="loading" @click="handleReset">
              <el-icon class="el-icon--left"><Refresh /></el-icon>
              {{ t('common.reset') }}
            </el-button>
            <el-button type="primary" plain @click="showAddDialog">
              <el-icon class="el-icon--left"><Plus /></el-icon>
              {{ t('proxy.addProxy') }}
            </el-button>
            <el-button
              type="primary"
              plain
              :disabled="selection.length === 0"
              @click="showMoveDialog"
            >
              {{ t('proxy.moveToGroup') }}
            </el-button>
            <el-dropdown trigger="click" @command="handleMoreCommand">
              <el-button plain>
                {{ t('proxy.moreOperations') }}
                <el-icon class="el-icon--right"><ArrowDown /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item
                    command="batch-test"
                    :disabled="filteredProxies.length === 0 || batchTesting"
                  >
                    {{ selection.length ? t('proxy.testSelected') : t('proxy.testAll') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="refresh-usage" :disabled="usageRefreshing">
                    {{ t('proxy.refreshUsage') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="import-protocol">
                    {{ t('proxy.protocolImport') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="import-source">
                    {{ t('proxy.importSource') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="export">
                    {{ t('proxy.exportSource') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="batch-delete" divided>
                    {{ t('proxy.batchDelete') }}
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </el-form-item>
        </el-form>
      </div>

      <!-- 代理列表表格 -->
      <div class="table-container">
        <VmosTable
          :data="filteredProxies"
          :columns="columns"
          class="proxy-table"
          border
          :row-height="95"
          :header-height="45"
          selectable
          row-key="id"
          @selection-change="handleSelectionChange"
        >
        </VmosTable>
      </div>
    </main>

    <!-- 添加/编辑代理弹窗 -->
    <ProxyDialog ref="proxyDialogRef" @success="handleProxyDialogSuccess" />
    <ImportProxyDialog ref="importDialogRef" @success="handleImportDialogSuccess" />
    <ImportProxySourceDialog ref="importSourceDialogRef" @imported="handleImportDialogSuccess" />
    <ProxyBatchTestDialog ref="batchTestDialogRef" />
    <ProxyTestHistoryDialog ref="testHistoryDialogRef" />
    <ProxyUsageDialog ref="usageDialogRef" />
    <VmosDialog
      v-model="moveDialogVisible"
      :title="t('proxy.moveToGroup')"
      width="420px"
      @closed="moveTargetGroupId = ''"
    >
      <el-form label-position="top" @submit.prevent>
        <el-form-item :label="t('proxy.targetGroup')" required>
          <el-select
            v-model="moveTargetGroupId"
            :placeholder="t('proxy.selectTargetGroup')"
            style="width: 100%"
          >
            <el-option
              v-for="group in moveTargetGroups"
              :key="group.id"
              :label="group.name"
              :value="group.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="moveDialogVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="moveLoading" @click="handleBatchMove">
          {{ t('common.confirm') }}
        </el-button>
      </template>
    </VmosDialog>
  </div>
</template>

<script setup lang="tsx">
defineOptions({ name: 'Proxy' })
import { ref, computed, reactive, onActivated, onMounted } from 'vue'
import {
  Plus,
  Search,
  Refresh,
  Delete,
  Edit,
  ArrowDown,
  Clock,
  Folder,
  MoreFilled
} from '@element-plus/icons-vue'
import {
  ElMessage,
  ElMessageBox,
  ElForm,
  ElButton,
  ElTag,
  ElTooltip,
  TableV2FixedDir
} from 'element-plus'
import VmosTable from '@renderer/components/table/index.vue'
import ProxyDialog from './components/ProxyDialog.vue'
import ImportProxyDialog from './components/ImportProxyDialog.vue'
import ImportProxySourceDialog from './components/ImportProxySourceDialog.vue'
import ProxyBatchTestDialog from './components/ProxyBatchTestDialog.vue'
import ProxyTestHistoryDialog from './components/ProxyTestHistoryDialog.vue'
import ProxyUsageDialog from './components/ProxyUsageDialog.vue'
import { ipc } from '@renderer/core/ipc'
import { PROXY_EVENTS } from '@shared/ipc/proxy.types'
import { DATA_EVENTS, type Group, type Proxy } from '@shared/ipc/data.types'
import { formatHostForUrl, formatTime } from '@shared/api'
import { CopyText } from '@renderer/components'
import { useI18n } from 'vue-i18n'
const { t } = useI18n()

const ALL_GROUPS = '__all__'
const DEFAULT_PROXY_GROUP_ID = 'proxy_default'
const loading = ref(false)
const proxyDialogRef = ref<InstanceType<typeof ProxyDialog>>()
const importDialogRef = ref<InstanceType<typeof ImportProxyDialog>>()
const importSourceDialogRef = ref<InstanceType<typeof ImportProxySourceDialog>>()
const batchTestDialogRef = ref<InstanceType<typeof ProxyBatchTestDialog>>()
const testHistoryDialogRef = ref<InstanceType<typeof ProxyTestHistoryDialog>>()
const usageDialogRef = ref<InstanceType<typeof ProxyUsageDialog>>()
const searchFormRef = ref<InstanceType<typeof ElForm>>()
const searchForm = reactive({
  name: '',
  host: ''
})

const proxyList = ref<Proxy[]>([])
const selection = ref<Proxy[]>([])
const deleteLoading = ref(false)
const batchTesting = ref(false)
const groups = ref<Group[]>([])
const selectedGroupId = ref(ALL_GROUPS)
const moveDialogVisible = ref(false)
const moveTargetGroupId = ref('')
const moveLoading = ref(false)
const usageRefreshing = ref(false)

// ==========================================
// 计算属性
// ==========================================

const filteredProxies = computed(() => {
  return [...proxyList.value].sort((a, b) => {
    return (a.name || '').localeCompare(b.name || '', undefined, {
      numeric: true,
      sensitivity: 'base'
    })
  })
})

const proxyGroups = computed(() =>
  groups.value
    .filter((group) => group.type === 'proxy')
    .sort(
      (a, b) =>
        a.sortIndex - b.sortIndex ||
        a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' })
    )
)

const groupMap = computed(() => new Map(proxyGroups.value.map((group) => [group.id, group.name])))

const currentTargetGroupId = computed(() =>
  selectedGroupId.value === ALL_GROUPS ? DEFAULT_PROXY_GROUP_ID : selectedGroupId.value
)

const moveTargetGroups = computed(() =>
  proxyGroups.value.filter((group) => selection.value.some((proxy) => proxy.groupId !== group.id))
)

const columns = computed(() => [
  {
    key: 'groupId',
    dataKey: 'groupId',
    title: t('proxy.columnGroup'),
    width: 130,
    flexGrow: 1,
    cellRenderer: ({ cellData }) => groupMap.value.get(cellData as string) || '-'
  },
  {
    key: 'name',
    dataKey: 'name',
    title: t('proxy.columnName'),
    width: 180,
    flexGrow: 1,
    cellRenderer: ({ cellData, rowData }) => {
      const usage = rowData?.usageSummary || { historicalBindingCount: 0, currentBindingCount: 0 }
      const hasUsage = Boolean(usage.historicalBindingCount || usage.currentBindingCount)
      const usageTooltip = `${t('proxy.historicalBinding', {
        count: usage.historicalBindingCount
      })}，${t('proxy.currentBinding', { count: usage.currentBindingCount })}`
      return (
        <div class="proxy-name-cell">
          <CopyText text={cellData} />
          <ElTooltip content={usageTooltip} placement="top">
            <button
              type="button"
              class="proxy-name-usage"
              disabled={!hasUsage}
              onClick={(event) => {
                event.stopPropagation()
                if (hasUsage) handleUsageDetail(rowData)
              }}
            >
              ({usage.historicalBindingCount},{usage.currentBindingCount})
            </button>
          </ElTooltip>
        </div>
      )
    }
  },
  {
    key: 'protocol',
    dataKey: 'protocol',
    title: t('proxy.columnProxyInfo'),
    width: 220,
    flexGrow: 1,
    cellRenderer: ({ cellData, rowData }) => {
      return (
        <div class="proxy-info">
          <span>
            {t('proxy.protocol')}: {cellData || '-'}
          </span>
          <span>
            {t('proxy.host')}: <CopyText text={rowData?.host} />
          </span>
          <span>
            {t('proxy.port')}: {rowData?.port || '-'}
          </span>
        </div>
      )
    }
  },
  {
    key: 'ip',
    dataKey: 'ip',
    title: t('proxy.columnExitInfo'),
    width: 200,
    flexGrow: 1,
    cellRenderer: ({ cellData, rowData }) => {
      return (
        <div class="proxy-info">
          <span>
            {t('proxy.ip')}: <CopyText text={cellData} />
          </span>
          <span>
            {t('proxy.country')}: <CopyText text={rowData?.country} />
          </span>
          <span>
            {t('proxy.timezone')}: <CopyText text={rowData?.timezone} />
          </span>
          <span>
            {t('proxy.loc')}: <CopyText text={rowData?.loc} />
          </span>
        </div>
      )
    }
  },
  {
    key: 'lastCheckStatus',
    dataKey: 'lastCheckStatus',
    title: t('proxy.columnLastCheckStatus'),
    width: 220,
    flexGrow: 1,
    cellRenderer: ({ cellData, rowData }) =>
      cellData ? (
        <div class="check-status">
          <ElTag effect="light" type={cellData === 'success' ? 'success' : 'danger'} round>
            {cellData === 'success' ? t('proxy.statusNormal') : t('proxy.statusAbnormal')}
          </ElTag>
          {cellData === 'failed' && rowData.lastCheckError ? (
            <span class="check-error" title={rowData.lastCheckError}>
              {rowData.lastCheckError}
            </span>
          ) : null}
        </div>
      ) : (
        '-'
      )
  },
  {
    key: 'createTime',
    dataKey: 'createTime',
    title: t('proxy.columnCreateTime'),
    width: 150,
    flexGrow: 1,
    cellRenderer: ({ cellData }) => <CopyText text={formatTime(cellData as number)} />
  },
  {
    key: 'format',
    dataKey: 'format',
    title: t('proxy.columnFormat'),
    width: 380,
    flexGrow: 1,
    cellRenderer: ({ rowData }) => <CopyText text={formatProxy(rowData)} />
  },
  {
    key: 'action',
    title: t('proxy.columnAction'),
    width: 290,
    flexGrow: 1,
    fixed: TableV2FixedDir.RIGHT,
    align: 'center' as const,
    cellRenderer: ({ rowData }) => (
      <div style="display: flex; justify-content: center;">
        <ElButton
          type="info"
          size="small"
          icon={Clock}
          plain
          onClick={() => handleTestHistory(rowData)}
        >
          {t('proxy.testHistory')}
        </ElButton>
        <ElButton type="primary" size="small" icon={Edit} plain onClick={() => handleEdit(rowData)}>
          {t('common.edit')}
        </ElButton>
        <ElButton
          type="danger"
          size="small"
          plain
          icon={Delete}
          onClick={() => handleDelete(rowData)}
        >
          {t('common.delete')}
        </ElButton>
      </div>
    )
  }
])

// ==========================================
// 方法
// ==========================================

const formatProxy = (proxy: Proxy) => {
  const auth = proxy.username ? `${proxy.username}:${proxy.password}@` : ''
  const host = formatHostForUrl(proxy.host)

  switch (proxy.protocol) {
    case 'http':
      return `http://${auth}${host}:${proxy.port}`
    case 'https':
      return `https://${auth}${host}:${proxy.port}`
    case 'socks5':
      return `socks5://${auth}${host}:${proxy.port}`
    case 'vmess':
    case 'ss':
    case 'ssr':
    case 'vless':
      return proxy.rawLink
    default:
      return `${proxy.protocol}://${auth}${host}:${proxy.port}`
  }
}
const showAddDialog = () => {
  proxyDialogRef.value?.init(null, 'add', currentTargetGroupId.value)
}

const handleEdit = (row: Proxy) => {
  proxyDialogRef.value?.init(row, 'edit')
}

const handleDelete = async (row: Proxy) => {
  try {
    await ElMessageBox.confirm(
      t('proxy.deleteConfirmMessage', { name: row.name }),
      t('proxy.deleteConfirm'),
      {
        confirmButtonText: t('common.confirm'),
        cancelButtonText: t('common.cancel'),
        type: 'warning'
      }
    )

    const res = await ipc.invoke(PROXY_EVENTS.DELETE_PROXY, row.id)
    if (res.success) {
      ElMessage.success(t('common.deleteSuccess'))
      await loadProxies()
    } else {
      ElMessage.error(res.error || t('common.deleteFailed'))
    }
  } catch (error: any) {
    if (error !== 'cancel') {
      ElMessage.error(error?.message || t('common.deleteFailed'))
    }
  }
}

/**
 * 批量删除
 */
const handleBatchDelete = () => {
  if (!selection.value.length) return ElMessage.warning(t('proxy.batchDeleteSelectWarning'))

  if (deleteLoading.value) return

  return ElMessageBox.confirm(
    t('proxy.batchDeleteMessage', { count: selection.value.length }),
    t('proxy.batchDeleteConfirm'),
    {
      confirmButtonText: t('common.confirm'),
      cancelButtonText: t('common.cancel'),
      type: 'warning'
    }
  ).then(async () => {
    try {
      deleteLoading.value = true

      let successCount = 0
      let failCount = 0

      // 循环调用删除接口
      for (const item of selection.value) {
        try {
          const res = await ipc.invoke(PROXY_EVENTS.DELETE_PROXY, item.id)
          if (res.success) {
            successCount++
          } else {
            failCount++
          }
        } catch {
          failCount++
        }
      }

      if (failCount === 0) {
        ElMessage.success(t('proxy.batchDeleteSuccess', { count: successCount }))
      } else {
        ElMessage.warning(t('proxy.batchDeletePartial', { success: successCount, fail: failCount }))
      }

      selection.value = [] // 清空选择
      loadProxies()
    } finally {
      deleteLoading.value = false
    }
  })
}

const handleSelectionChange = (val: Proxy[]) => {
  selection.value = val
}

const handleBatchTest = async () => {
  if (batchTesting.value) return

  const targets = selection.value.length ? selection.value : filteredProxies.value
  if (!targets.length) {
    ElMessage.warning(t('proxy.noProxyToTest'))
    return
  }

  const taskId = crypto.randomUUID()
  batchTestDialogRef.value?.init(taskId, targets.length)
  batchTesting.value = true

  try {
    const res = await ipc.invoke(PROXY_EVENTS.BATCH_CHECK_PROXY, {
      taskId,
      proxyIds: targets.map((proxy) => proxy.id)
    })
    if (!res.success) {
      const error = res.error || t('proxy.batchTestFailed')
      batchTestDialogRef.value?.finishWithError(error)
      ElMessage.error(error)
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : t('proxy.batchTestFailed')
    batchTestDialogRef.value?.finishWithError(message)
    ElMessage.error(message)
  } finally {
    batchTesting.value = false
    await loadProxies()
  }
}

const handleTestHistory = (proxy: Proxy) => {
  testHistoryDialogRef.value?.init(proxy)
}

const handleUsageDetail = (proxy: Proxy) => {
  usageDialogRef.value?.init(proxy)
}

const handleRefreshUsage = async (silent = false) => {
  if (usageRefreshing.value) return
  usageRefreshing.value = true
  try {
    const res = await ipc.invoke(PROXY_EVENTS.RECONCILE_BINDINGS)
    if (!res.success) throw new Error(res.error || t('proxy.refreshUsageFailed'))
    await loadProxies()
    if (!silent) ElMessage.success(t('proxy.refreshUsageSuccess'))
  } catch (error) {
    if (!silent)
      ElMessage.error(error instanceof Error ? error.message : t('proxy.refreshUsageFailed'))
  } finally {
    usageRefreshing.value = false
  }
}

let lastAutoRefreshAt = 0
const autoRefreshUsage = () => {
  const now = Date.now()
  if (now - lastAutoRefreshAt < 2000) return
  lastAutoRefreshAt = now
  void handleRefreshUsage(true)
}

/**
 * 加载代理列表
 */
const loadProxies = async () => {
  loading.value = true
  try {
    const options: { name?: string; host?: string; groupId?: string } = {}

    // 如果有搜索关键词，添加到查询条件
    if (searchForm.name.trim()) {
      options.name = searchForm.name.trim()
    }

    // 如果有IP地址过滤，添加到查询条件
    if (searchForm.host.trim()) {
      options.host = searchForm.host.trim()
    }

    if (selectedGroupId.value !== ALL_GROUPS) {
      options.groupId = selectedGroupId.value
    }

    const res = await ipc.invoke<Proxy[]>(PROXY_EVENTS.QUERY_PROXIES, options)
    if (res.success && res.data) {
      proxyList.value = res.data
    } else {
      ElMessage.error(res.error || t('common.loadFailed'))
      proxyList.value = []
    }
  } catch (error: any) {
    ElMessage.error(error?.message || t('common.loadFailed'))
    proxyList.value = []
  } finally {
    selection.value = []
    loading.value = false
  }
}

const loadGroups = async () => {
  const res = await ipc.invoke<Group[]>(DATA_EVENTS.GET_GROUPS)
  if (!res.success || !res.data) {
    ElMessage.error(res.error || t('common.loadFailed'))
    groups.value = []
    return
  }
  groups.value = res.data
}

const validateGroupName = (value: string, currentId?: string): true | string => {
  const normalized = value.trim()
  if (!normalized) return t('proxy.groupNameRequired')
  if (normalized.length > 20) return t('proxy.groupNameTooLong')
  if (
    proxyGroups.value.some(
      (group) =>
        group.id !== currentId && group.name.toLocaleLowerCase() === normalized.toLocaleLowerCase()
    )
  ) {
    return t('proxy.groupNameDuplicate')
  }
  return true
}

const handleAddGroup = async () => {
  try {
    const { value } = await ElMessageBox.prompt(
      t('proxy.groupNamePlaceholder'),
      t('proxy.addGroup'),
      {
        confirmButtonText: t('common.confirm'),
        cancelButtonText: t('common.cancel'),
        inputValidator: (input) => validateGroupName(input)
      }
    )
    const res = await ipc.invoke<Group>(DATA_EVENTS.ADD_GROUP, {
      name: value.trim(),
      type: 'proxy'
    })
    if (!res.success || !res.data) {
      ElMessage.error(res.error || t('common.operationFailed'))
      return
    }
    await loadGroups()
    selectedGroupId.value = res.data.id
    await loadProxies()
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(error instanceof Error ? error.message : t('common.operationFailed'))
    }
  }
}

const handleRenameGroup = async (group: Group) => {
  try {
    const { value } = await ElMessageBox.prompt(
      t('proxy.groupNamePlaceholder'),
      t('proxy.renameGroup'),
      {
        inputValue: group.name,
        confirmButtonText: t('common.confirm'),
        cancelButtonText: t('common.cancel'),
        inputValidator: (input) => validateGroupName(input, group.id)
      }
    )
    const res = await ipc.invoke(DATA_EVENTS.UPDATE_GROUP, {
      id: group.id,
      name: value.trim()
    })
    if (!res.success) {
      ElMessage.error(res.error || t('common.operationFailed'))
      return
    }
    ElMessage.success(t('common.operationSuccess'))
    await loadGroups()
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(error instanceof Error ? error.message : t('common.operationFailed'))
    }
  }
}

const handleDeleteGroup = async (group: Group) => {
  try {
    await ElMessageBox.confirm(
      t('proxy.deleteGroupMessage', { name: group.name }),
      t('proxy.deleteGroup'),
      {
        confirmButtonText: t('common.confirm'),
        cancelButtonText: t('common.cancel'),
        type: 'warning'
      }
    )
    const res = await ipc.invoke(DATA_EVENTS.DELETE_GROUP, group.id)
    if (!res.success) {
      ElMessage.error(res.error || t('common.operationFailed'))
      return
    }
    if (selectedGroupId.value === group.id) {
      selectedGroupId.value = DEFAULT_PROXY_GROUP_ID
    }
    await Promise.all([loadGroups(), loadProxies()])
    ElMessage.success(t('common.operationSuccess'))
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(error instanceof Error ? error.message : t('common.operationFailed'))
    }
  }
}

const handleGroupCommand = (command: string, group: Group) => {
  if (command === 'rename') {
    void handleRenameGroup(group)
  } else if (command === 'delete' && group.id !== DEFAULT_PROXY_GROUP_ID) {
    void handleDeleteGroup(group)
  }
}

const handleSelectGroup = (groupId: string) => {
  if (selectedGroupId.value === groupId) return
  selectedGroupId.value = groupId
  void loadProxies()
}

const showMoveDialog = () => {
  if (!selection.value.length) {
    ElMessage.warning(t('proxy.selectProxyToMove'))
    return
  }
  if (!moveTargetGroups.value.length) {
    ElMessage.warning(t('proxy.noTargetGroup'))
    return
  }
  moveTargetGroupId.value = moveTargetGroups.value[0]?.id || ''
  moveDialogVisible.value = true
}

const handleBatchMove = async () => {
  if (!moveTargetGroupId.value || moveLoading.value) {
    if (!moveTargetGroupId.value) ElMessage.warning(t('proxy.selectTargetGroup'))
    return
  }
  moveLoading.value = true
  try {
    const res = await ipc.invoke<{ moved: number }>(PROXY_EVENTS.BATCH_MOVE_PROXIES, {
      proxyIds: selection.value.map((proxy) => proxy.id),
      groupId: moveTargetGroupId.value
    })
    if (!res.success || !res.data) {
      ElMessage.error(res.error || t('common.operationFailed'))
      return
    }
    ElMessage.success(t('proxy.moveSuccess', { count: res.data.moved }))
    moveDialogVisible.value = false
    await loadProxies()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('common.operationFailed'))
  } finally {
    moveLoading.value = false
  }
}

/**
 * 查询
 */
const handleSearch = () => {
  loadProxies()
}

/**
 * 重置查询条件
 */
const handleReset = () => {
  searchFormRef.value?.resetFields()
  loadProxies()
}

/**
 * 导入代理
 */
const triggerImport = () => {
  importDialogRef.value?.init(currentTargetGroupId.value)
}

const handleMoreCommand = (command: string) => {
  switch (command) {
    case 'batch-test':
      handleBatchTest()
      break
    case 'refresh-usage':
      handleRefreshUsage()
      break
    case 'import-protocol':
      triggerImport()
      break
    case 'import-source':
      importSourceDialogRef.value?.open(currentTargetGroupId.value)
      break
    case 'export':
      handleExport()
      break
    case 'batch-delete':
      handleBatchDelete()
      break
  }
}

const handleExport = async () => {
  try {
    const proxies = filteredProxies.value.map((proxy) => ({
      name: proxy.name,
      protocol: proxy.protocol,
      host: proxy.host,
      port: proxy.port,
      username: proxy.username,
      password: proxy.password,
      rawLink: proxy.rawLink,
      ip: proxy.ip,
      country: proxy.country,
      timezone: proxy.timezone,
      loc: proxy.loc
    }))
    const res = await ipc.invoke<{ filePath: string } | undefined>(PROXY_EVENTS.EXPORT_PROXIES, {
      proxies
    })
    if (!res.success) {
      ElMessage.error(res.error || t('proxy.exportFailed'))
    } else if (res.data?.filePath) {
      ElMessage.success(t('proxy.exportSuccess', { path: res.data.filePath }))
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('proxy.exportFailed'))
  }
}

const handleProxyDialogSuccess = () => {
  loadProxies()
}

const handleImportDialogSuccess = () => {
  loadProxies()
}

onMounted(async () => {
  await loadGroups()
  await loadProxies()
  autoRefreshUsage()
})

onActivated(autoRefreshUsage)
</script>

<style scoped lang="scss">
.proxy-manage-container {
  height: 100%;
  padding: 20px;
  background-color: var(--el-bg-color);
  display: flex;
  flex-direction: row;
  gap: 16px;
  box-sizing: border-box;
  overflow: hidden;
}

.group-sidebar {
  width: 220px;
  min-width: 220px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
  background: var(--el-bg-color);
}

.group-sidebar-header {
  height: 52px;
  padding: 0 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-shrink: 0;
  font-weight: 600;
  border-bottom: 1px solid var(--el-border-color);
}

.group-list {
  padding: 8px;
  overflow-y: auto;
}

.group-item {
  width: 100%;
  height: 40px;
  padding: 0 10px;
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--el-text-color-regular);
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  text-align: left;

  &:hover,
  &.active {
    color: var(--el-color-primary);
    background: var(--el-color-primary-light-9);
  }

  .group-name {
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .group-more {
    opacity: 0;
  }

  &:hover .group-more,
  &.active .group-more {
    opacity: 1;
  }
}

.proxy-content {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.operation-panel {
  display: flex;
  justify-content: space-between;
  align-items: center;
  background: var(--el-bg-color);
  padding: 16px 20px;
  border-radius: 6px;
  margin-bottom: 16px;
  border: 1px solid var(--el-border-color);
  flex-shrink: 0;

  .action-buttons {
    display: flex;
    gap: 12px;
    flex-shrink: 0;
  }
}

.list-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
  padding: 0 4px;
  flex-shrink: 0;

  .list-title {
    display: flex;
    align-items: center;
    font-size: 16px;
    font-weight: 600;
    color: var(--el-text-color-primary);

    .el-icon {
      margin-right: 8px;
      color: var(--el-color-primary);
      font-size: 18px;
    }
  }
}

.search-form-container {
  background: var(--el-bg-color);
  padding: 16px 20px;
  border-radius: 6px;
  margin-bottom: 16px;
  border: 1px solid var(--el-border-color);
  flex-shrink: 0;

  .search-form {
    margin: 0;
    display: flex;
    align-items: center;
    gap: 16px;

    .form-item {
      margin-bottom: 0;
      margin-right: 0;

      :deep(.el-form-item__label) {
        font-weight: normal;
        color: var(--el-text-color-regular);
        font-size: 14px;
        padding-right: 8px;
        width: auto;
      }

      :deep(.el-form-item__content) {
        margin-left: 0 !important;
      }
    }

    .form-item-actions {
      margin-left: auto;
      margin-bottom: 0;
      margin-right: 0;

      :deep(.el-form-item__content) {
        margin-left: 0 !important;
        display: flex;
        gap: 8px;
      }
    }

    .search-input {
      width: 200px;
    }

    :deep(.el-button) {
      padding: 8px 16px;
      font-size: 14px;
    }
  }
}

.table-container {
  flex: 1;
  min-height: 0;
  background: var(--el-bg-color);
  border-radius: 8px;
  border: 1px solid var(--el-border-color);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.proxy-table {
  :deep(.proxy-name-cell) {
    display: flex;
    align-items: center;
    gap: 4px;
    min-width: 0;

    .copy-text {
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }

  :deep(.proxy-name-usage) {
    flex-shrink: 0;
    padding: 0;
    border: 0;
    color: var(--el-color-primary);
    background: transparent;
    font: inherit;
    cursor: pointer;

    &:hover {
      text-decoration: underline;
    }

    &:disabled {
      color: var(--el-text-color-placeholder);
      cursor: default;
      text-decoration: none;
    }
  }

  :deep(.check-status) {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 6px;
    min-width: 0;
  }

  :deep(.check-error) {
    width: 100%;
    overflow: hidden;
    color: var(--el-color-danger);
    font-size: 12px;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  :deep(.proxy-info) {
    display: flex;
    flex-direction: column;
    font-size: 12px;
    min-width: 0;
    gap: 2px;
    color: var(--el-text-color-regular);
    span {
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
      flex-shrink: 0;
      .copy-text {
        flex: 1;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        min-width: 0;
        max-width: 100%;
        display: inline-block;
      }
    }
  }
}
</style>
