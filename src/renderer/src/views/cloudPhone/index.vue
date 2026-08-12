<template>
  <div class="cloud-phone-page">
    <!-- 左侧边栏 -->
    <aside class="cloud-phone-sidebar">
      <!-- 搜索框 -->
      <div class="sidebar-search">
        <el-input v-model="searchText" @input="onQueryChanged" :placeholder="t('cloudPhone.namePlaceholder')"
          :prefix-icon="Search" clearable />
      </div>

      <!-- 操作按钮 -->
      <div class="sidebar-actions">
        <el-button text :icon="Plus" @click="addGroupRef?.init(groupingMode)"> {{ t('cloudPhone.addGroup') }}
        </el-button>
        <el-button text :icon="Plus" @click="addHostRef?.init()"> {{ t('host.addHost') }} </el-button>
      </div>

      <div class="sidebar-tree-controls">
        <div class="active-only-control">
          <span>{{ t('cloudPhone.activeDevicesOnly') }}</span>
          <el-switch v-model="activeOnly" size="small" @change="handleActiveOnlyChange" />
        </div>
        <div class="tree-expand-actions">
          <el-tooltip
            :content="t(isAllTreeExpanded ? 'cloudPhone.collapseAll' : 'cloudPhone.expandAll')"
            placement="top"
          >
            <el-button
              text
              circle
              :icon="isAllTreeExpanded ? ArrowDownBold : ArrowRightBold"
              @click="handleToggleExpandAll"
            />
          </el-tooltip>
        </div>
      </div>

      <!-- 设备树 -->
      <div class="sidebar-tree" ref="sidebarTreeRef">
        <el-tree-v2 ref="treeRef" :height="treeHeight" :data="displayTreeData" v-if="isTreeDataLoaded"
          :props="defaultProps" :default-expanded-keys="expandedKeys" :filter-method="filterMethod"
          @node-expand="handleNodeExpand" @node-collapse="handleNodeCollapse" show-checkbox :indent="6" :item-size="44"
          @check="handleCheckChange">
          <template #default="{ data }">
            <div class="tree-node">
              <span v-if="data.type !== 'group'" class="status-dot" :class="getNodeStatusClass(data)"></span>
              <el-icon v-if="data.type === 'group'" class="node-icon group-icon">
                <Folder />
              </el-icon>
              <svg-icon name="host" v-else-if="data.type === 'host'" class="node-icon host-icon" />

              <div class="node-label" :title="formatTreeLabel(data)">
                <template v-if="data.type === 'group'">
                  <span class="label-text">{{ formatTreeLabel(data) }} ({{ data.children?.length || 0 }})</span>
                </template>
                <template v-else-if="data.type === 'host'">
                  <span class="label-text">{{ formatTreeLabel(data) }} ({{ data.children?.length || 0 }})</span>
                </template>
                <template v-else-if="data.type === 'device'">
                  <div class="label-device">
                    <div class="label-device-content">
                      <span class="label-text">{{ formatTreeLabel(data) }}</span>
                      <span v-if="getDeviceIpAdb(data.originalData as Device)" class="label-subtext"
                        :title="getDeviceIpAdb(data.originalData as Device)"
                        @click.stop="handleCopyIpAdb(data.originalData as Device)">
                        {{ getDeviceIpAdb(data.originalData as Device) }}
                      </span>
                    </div>
                    <div class="node-label-tool" @click.stop>
                      <el-dropdown v-if="(data.originalData as Device).state !== DeviceState.StateOffline"
                        trigger="click"
                        @command="(command) => handleDeviceDropdownClick(command, [data.originalData as Device])">
                        <el-icon class="tool-icon" size="14">
                          <MoreFilled />
                        </el-icon>
                        <template #dropdown>
                          <el-dropdown-menu class="device-actions-menu">
                            <el-dropdown-item v-for="item in getDeviceMenuItems(data.originalData as Device)"
                              :key="item.command" :command="item.command" :divided="item.divided">{{ item.label
                              }}</el-dropdown-item>
                          </el-dropdown-menu>
                        </template>
                      </el-dropdown>
                    </div>
                  </div>
                </template>

                <div class="node-label-tool" @click.stop v-if="data.type !== 'device'">
                  <template v-if="data.type === 'group'">
                    <el-icon class="tool-icon" size="14"
                      :title="groupingMode === 'host' ? t('cloudPhone.addHostToGroup') : t('cloudPhone.createDevice')"
                      @click="groupingMode === 'host'
                        ? moveGroupRef?.init(data.originalData as Group, 'host')
                        : handleCreateCloud()">
                      <Plus />
                    </el-icon>
                    <el-icon v-if="groupingMode === 'device'" class="tool-icon" size="14"
                      :title="t('cloudPhone.moveDeviceToGroup', { name: data.originalData.name })"
                      @click="moveGroupRef?.init(data.originalData as Group, 'device')">
                      <ArrowRight />
                    </el-icon>
                    <el-icon class="tool-icon" size="14" :title="t('cloudPhone.editGroup')"
                      @click="updateGroupRef?.init(data.originalData as Group)">
                      <Edit />
                    </el-icon>
                    <el-icon class="tool-icon" size="14" :title="t('cloudPhone.deleteGroup')" v-if="
                      data.originalData.id !== 'default' &&
                      data.originalData.id !== 'device_default'
                    " @click="handleDeleteGroup(data.originalData as Group)">
                      <Delete />
                    </el-icon>
                  </template>
                  <template v-else-if="data.type === 'host' && (data.originalData as Host).status === HostState.Online">
                    <el-icon class="tool-icon" v-if="(data.originalData as Host).status === HostState.Online" size="14"
                      :title="t('cloudPhone.restart')" @click="handleShutdownHost(data.originalData as Host)">
                      <RefreshRight />
                    </el-icon>
                    <el-icon class="tool-icon" size="14" :title="t('cloudPhone.createButton')"
                      @click="createCloudRef?.init(data.originalData as Host)">
                      <Plus />
                    </el-icon>
                  </template>
                </div>
              </div>
            </div>
          </template>
        </el-tree-v2>
      </div>
    </aside>

    <!-- 右侧主内容区 -->
    <div class="cloud-phone-main">
      <!-- 顶部操作栏 -->
      <div class="page-toolbar">
        <div class="toolbar-left">
          <el-checkbox v-model="selectAll" :indeterminate="isIndeterminate" @change="handleToolbarSelectAll">{{
            t('cloudPhone.selectAll') }}</el-checkbox>
          <el-button text @click="handleInvertSelection">{{ t('cloudPhone.invertSelection') }}</el-button>
          <span class="selected-count">{{ selectedCount }} {{ t('cloudPhone.selected') }}</span>
          <el-button text @click="handleCancelSelection">{{ t('cloudPhone.cancelSelection') }}</el-button>

          <el-button text :class="{ 'is-active': isBatchPanelExpanded }" @click="toggleBatchPanel">
            <el-icon>
              <Operation />
            </el-icon>&nbsp;{{ t('cloudPhone.batchOperation') }}
            <el-icon class="expand-icon" :class="{ 'is-expanded': isBatchPanelExpanded }">
              <ArrowDown />
            </el-icon>
          </el-button>

          <div class="group-control-switch" :class="{ 'is-active': isGroupControl }">
            <el-icon class="group-control-icon">
              <Connection />
            </el-icon>
            <span class="group-control-label">{{ t('cloudPhone.groupControl') }}</span>
            <el-switch :model-value="isGroupControl" size="small" @change="setGroupControl" />
          </div>

          <el-divider direction="vertical" />
          <el-select v-model="deviceTypeFilter" :placeholder="t('cloudPhone.typeFilter')" style="width: 120px"
            size="small" clearable>
            <template #prefix>
              <el-icon>
                <Filter />
              </el-icon>
            </template>
            <el-option v-for="(value, key) in DeviceTypeMap" :key="key" :label="value" :value="key" />
          </el-select>
          <el-select v-model="deviceFilter" :placeholder="t('cloudPhone.statusFilter')" style="width: 160px"
            size="small" collapse-tags multiple collapse-tags-tooltip clearable>
            <template #prefix>
              <el-icon>
                <Filter />
              </el-icon>
            </template>
            <el-option v-for="(label, state) in DeviceStateMap" :key="state" :label="label" :value="state">
              <div style="
                  display: flex;
                  align-items: center;
                  justify-content: space-between;
                  width: 100%;
                ">
                <span>{{ label }}</span>
                <el-tag :style="{ backgroundColor: DeviceStateColorMap[state] }" effect="dark" round
                  style="width: 6px; height: 6px; padding: 0; border: none" />
              </div>
            </el-option>
          </el-select>
        </div>

        <div class="toolbar-right">
          <el-button :icon="Refresh" circle @click="handleRefresh" />
          <el-dropdown trigger="click" @command="handleViewModeCommand">
            <el-button :icon="Grid" circle />
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="list">
                  <el-icon v-if="viewMode === 'list'">
                    <Check />
                  </el-icon> {{ t('cloudPhone.listMode') }}
                </el-dropdown-item>
                <el-dropdown-item command="grid">
                  <el-icon v-if="viewMode === 'grid'">
                    <Check />
                  </el-icon> {{ t('cloudPhone.gridMode') }}
                </el-dropdown-item>
                <template v-if="viewMode === 'grid'">
                  <el-dropdown-item command="grid-landscape" divided>
                    <el-icon v-if="gridOrientation === 'landscape'">
                      <Check />
                    </el-icon> {{ t('cloudPhone.landscape') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="grid-portrait">
                    <el-icon v-if="gridOrientation === 'portrait'">
                      <Check />
                    </el-icon> {{ t('cloudPhone.portrait') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="grid-large" divided>
                    <el-icon v-if="gridSize === 'large'">
                      <Check />
                    </el-icon> {{ t('cloudPhone.largeView') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="grid-medium">
                    <el-icon v-if="gridSize === 'medium'">
                      <Check />
                    </el-icon> {{ t('cloudPhone.mediumView') }}
                  </el-dropdown-item>
                  <el-dropdown-item command="grid-small">
                    <el-icon v-if="gridSize === 'small'">
                      <Check />
                    </el-icon> {{ t('cloudPhone.smallView') }}
                  </el-dropdown-item>
                </template>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>

        <!-- 批量操作面板 -->
        <div ref="batchPanelRef" class="batch-operations-panel" :class="{ 'is-expanded': isBatchPanelExpanded }">
          <div class="batch-operations-content">
            <el-dropdown v-for="group in batchOperationGroups" :key="group.label" trigger="hover"
              @command="(command) => handleDeviceDropdownClick(command, selectedRows as Device[])">
              <el-button text class="batch-operation-btn batch-operation-group-btn">
                {{ group.label }}
                <el-icon class="batch-operation-group-arrow">
                  <ArrowDown />
                </el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu class="batch-operation-menu">
                  <el-dropdown-item v-for="item in group.items" :key="item.command" :command="item.command"
                    :class="{ 'is-danger': item.command === 'delete' }">
                    <svg-icon :name="item.icon || item.command" style="margin-right: 5px" />
                    {{ item.label }}
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </div>
      </div>

      <!-- 数据表格 -->
      <div class="page-content" :style="{
        transform: isBatchPanelExpanded ? `translateY(${batchPanelHeight}px)` : 'translateY(0)',
        paddingBottom: isBatchPanelExpanded ? `${batchPanelHeight}px` : '0px'
      }">
        <VmosTable v-if="viewMode === 'list'" ref="tableRef" :data="tableData" :columns="columns" selectable
          :row-height="40" :header-height="45" row-key="id" :selected-ids="selectedIds"
          @selection-change="handleSelectionChange" />
        <CloudGrid v-else :data="tableData" :selected-ids="selectedIds" :size="gridSize" :orientation="gridOrientation"
          :get-menu-items="getDeviceMenuItems" :is-group-control="isGroupControl"
          @selection-change="handleGridSelectionChange" @command="handleGridCommand"
          @open-window="handleOpenGroupWindow" />
      </div>
    </div>

    <!-- 弹窗组件 -->
    <AddGroup ref="addGroupRef" />
    <AddHost ref="addHostRef" />
    <UpdateGroup ref="updateGroupRef" />
    <MoveGroup ref="moveGroupRef" />
    <UpdateDeviceName ref="updateDeviceNameRef" />
    <UpdateImage ref="updateImageRef" />
    <NewMachine ref="newMachineRef" />
    <DeviceClone ref="deviceCloneRef" />
    <CreateCloud ref="createCloudRef" />
    <DeviceInfo ref="deviceInfoRef" />
    <BackupDialog ref="backupDialogRef" />
    <SetProxy ref="setProxyRef" />
    <BatchProxy ref="batchProxyRef" />
    <BatchProxyCheck ref="batchProxyCheckRef" />
    <StartProgress ref="startProgressRef" />
    <SetTimeZoneLanguage ref="setTimeZoneLanguageRef" />
    <ExecCommand ref="execCommandRef" />
    <BatchExecuteScript ref="batchExecuteScriptRef" />
    <BatchCloseScript ref="batchCloseScriptRef" />
    <BatchInstall ref="batchInstallRef" />
    <ModifyPosition ref="modifyPositionRef" />
    <ModifySystemProperties ref="modifySystemPropertiesRef" />
    <CopyInfoDialog ref="copyInfoRef" />
  </div>
</template>

<script setup lang="tsx">
import { ref, computed, watch, onUnmounted, nextTick, toRaw } from 'vue'
import {
  Refresh,
  Grid,
  Search,
  Plus,
  Folder,
  ArrowRightBold,
  ArrowDownBold,
  MoreFilled,
  Iphone,
  VideoPlay,
  Operation,
  Check,
  RefreshRight,
  ArrowDown,
  ArrowRight,
  Filter,
  Connection
} from '@element-plus/icons-vue'
import {
  ElButton,
  ElDropdown,
  ElDropdownMenu,
  ElDropdownItem,
  ElIcon,
  ElTag,
  TableV2FixedDir,
  ElMessage,
  ElMessageBox,
  ElSelect,
  ElOption,
  ElCheckbox
} from 'element-plus'
import VmosTable from '@renderer/components/table/index.vue'
import CloudGrid from './components/CloudGrid.vue'
import { CLOUD_CLOSE } from '@renderer/core/ipc'
import { useResizeObserver } from '@renderer/hooks/useResizeObserver'
import { type Group, type Device, DeviceState, type Host, HostState } from '@shared/ipc/data.types'
import { DeviceStateColorMap } from '@renderer/utils/constant'
import { getDeviceStateText, getDeviceTypeText } from '@renderer/utils/i18n-maps'
import AddGroup from './modules/addGroup.vue'
import AddHost from './modules/addHost.vue'
import UpdateGroup from './modules/updateGroup.vue'
import MoveGroup from './modules/moveGroup.vue'
import UpdateDeviceName from './modules/updateDeviceName.vue'
import UpdateImage from './modules/updateImage.vue'
import NewMachine from './modules/newMachine.vue'
import DeviceClone from './modules/deviceClone.vue'
import CreateCloud from './components/CreateCloud.vue'
import BatchInstall from './modules/batchInstall.vue'
import SetProxy from './modules/setProxy.vue'
import BatchProxy from './modules/batchProxy.vue'
import BatchProxyCheck from './modules/batchProxyCheck.vue'
import StartProgress from './modules/startProgress.vue'
import { copyToClipboard } from '@renderer/utils/index'
import { ipc } from '@renderer/core/ipc'
import { DATA_EVENTS } from '@shared/ipc/data.types'
// Hooks
import { useCloudTree, defaultProps, type TreeNode } from './hooks/useCloudTree'
import { useCloudSelection } from './hooks/useCloudSelection'
import { useCloudOperations } from './hooks/useCloudOperations'
import { useGroupControl } from './hooks/useGroupControl'
import { CopyText } from '@renderer/components'
import DeviceInfo from './modules/deviceInfo.vue'
import BackupDialog from './modules/backupDialog.vue'
import SetTimeZoneLanguage from './modules/setTimeZoneLanguage.vue'
import ExecCommand from './modules/execCommand.vue'
import BatchExecuteScript from './modules/batchExecuteScript.vue'
import BatchCloseScript from './modules/batchCloseScript.vue'
import { MacvlanPortMap, DeviceType } from '@renderer/utils/constant'
import { useModeView } from './hooks/useModeView'
import ModifyPosition from './modules/modifyPosition.vue'
import ModifySystemProperties from './modules/modifySystemProperties.vue'
import CopyInfoDialog from './modules/copyInfoDialog.vue'
import { useI18n } from 'vue-i18n'
import { formatHostPort } from '@shared/api'

const { t } = useI18n()

defineOptions({ name: 'Cloud' })

// ==========================================
// 状态与引用 (Refs)
// ==========================================

// 弹窗组件引用
const addGroupRef = ref<InstanceType<typeof AddGroup>>()
const addHostRef = ref<InstanceType<typeof AddHost>>()
const updateGroupRef = ref<InstanceType<typeof UpdateGroup>>()
const moveGroupRef = ref<InstanceType<typeof MoveGroup>>()
const updateDeviceNameRef = ref<InstanceType<typeof UpdateDeviceName>>()
const updateImageRef = ref<InstanceType<typeof UpdateImage>>()
const newMachineRef = ref<InstanceType<typeof NewMachine>>()
const deviceCloneRef = ref<InstanceType<typeof DeviceClone>>()
const createCloudRef = ref<InstanceType<typeof CreateCloud>>()
const deviceInfoRef = ref<InstanceType<typeof DeviceInfo>>()
const backupDialogRef = ref<InstanceType<typeof BackupDialog>>()
const setProxyRef = ref<InstanceType<typeof SetProxy>>()
const batchProxyRef = ref<InstanceType<typeof BatchProxy>>()
const batchProxyCheckRef = ref<InstanceType<typeof BatchProxyCheck>>()
const startProgressRef = ref<InstanceType<typeof StartProgress>>()
const modifyPositionRef = ref<InstanceType<typeof ModifyPosition>>()
const setTimeZoneLanguageRef = ref<InstanceType<typeof SetTimeZoneLanguage>>()
const modifySystemPropertiesRef = ref<InstanceType<typeof ModifySystemProperties>>()
const execCommandRef = ref<InstanceType<typeof ExecCommand>>()
const batchExecuteScriptRef = ref<InstanceType<typeof BatchExecuteScript>>()
const batchCloseScriptRef = ref<InstanceType<typeof BatchCloseScript>>()
const batchInstallRef = ref<InstanceType<typeof BatchInstall>>()
const copyInfoRef = ref<InstanceType<typeof CopyInfoDialog>>()
// 表格引用
const tableRef = ref<InstanceType<typeof VmosTable>>()
const sidebarTreeRef = ref<HTMLElement>()
const batchPanelRef = ref<HTMLElement>()
const { viewMode, gridSize, gridOrientation } = useModeView()

const deviceFilter = ref<string[]>([])
const deviceTypeFilter = ref<string>('')

// 响应式的设备状态映射（根据当前语言动态生成）
const DeviceStateMap = computed(() => {
  return {
    [DeviceState.StateCreating]: getDeviceStateText(DeviceState.StateCreating),
    [DeviceState.StateStarting]: getDeviceStateText(DeviceState.StateStarting),
    [DeviceState.StateRunning]: getDeviceStateText(DeviceState.StateRunning),
    [DeviceState.StatePendingBackup]: getDeviceStateText(DeviceState.StatePendingBackup),
    [DeviceState.StateBackingUp]: getDeviceStateText(DeviceState.StateBackingUp),
    [DeviceState.StateDownloading]: getDeviceStateText(DeviceState.StateDownloading),
    [DeviceState.StateStopping]: getDeviceStateText(DeviceState.StateStopping),
    [DeviceState.StateStopped]: getDeviceStateText(DeviceState.StateStopped),
    [DeviceState.StatePaused]: getDeviceStateText(DeviceState.StatePaused),
    [DeviceState.StateExited]: getDeviceStateText(DeviceState.StateExited),
    [DeviceState.StateDeleting]: getDeviceStateText(DeviceState.StateDeleting),
    [DeviceState.StateUpgrading]: getDeviceStateText(DeviceState.StateUpgrading),
    [DeviceState.StateFailed]: getDeviceStateText(DeviceState.StateFailed),
    [DeviceState.StateRebooting]: getDeviceStateText(DeviceState.StateRebooting),
    [DeviceState.StateRebuilding]: getDeviceStateText(DeviceState.StateRebuilding),
    [DeviceState.StateRenewing]: getDeviceStateText(DeviceState.StateRenewing),
    [DeviceState.StateOffline]: getDeviceStateText(DeviceState.StateOffline)
  }
})

// 响应式的设备类型映射（根据当前语言动态生成）
const DeviceTypeMap = computed(() => {
  return {
    [DeviceType.VIRTUAL]: getDeviceTypeText(DeviceType.VIRTUAL),
    [DeviceType.REAL]: getDeviceTypeText(DeviceType.REAL)
  }
})
const treeHeight = ref(500)
const isBatchPanelExpanded = ref(true)
const batchPanelHeight = ref(0)

// ==========================================
// Hooks 初始化
// ==========================================

const onDataChangedHandler = ref<() => void>()
const {
  treeRef,
  displayTreeData,
  searchText,
  isTreeDataLoaded,
  expandedKeys,
  activeOnly,
  visibleDeviceIds,
  hostIpMap,
  allHostsMap,
  loadTree,
  onQueryChanged,
  filterMethod,
  getNodeStatusClass,
  formatTreeLabel,
  groupingMode,
  getVisibleExpandableKeys,
  getAncestorKeys,
  getRunningCountByHostIp
} = useCloudTree(() => onDataChangedHandler.value?.())

// 监听节点展开/折叠，同步 expandedKeys，防止数据刷新时重置为初始状态
const handleNodeExpand = (data: TreeNode) => {
  if (data?.id && !expandedKeys.value.includes(data.id)) {
    expandedKeys.value.push(data.id)
  }
}

const handleNodeCollapse = (data: TreeNode) => {
  if (data?.id) {
    const index = expandedKeys.value.indexOf(data.id)
    if (index > -1) {
      expandedKeys.value.splice(index, 1)
    }
  }
}

const {
  tableData,
  selectedRows,
  selectedCount,
  selectedIds,
  selectAll,
  isIndeterminate,
  handleCheckChange,
  handleSelectionChange,
  handleToolbarSelectAll,
  handleInvertSelection,
  handleCancelSelection,
  handleGridSelectionChange,
  clearHiddenDevices,
  syncCheckedKeys
} = useCloudSelection(treeRef, deviceFilter, deviceTypeFilter, viewMode, tableRef)

const expandedKeysBeforeActiveOnly = ref<string[] | null>(null)
const previousVisibleActiveDeviceIds = ref<Set<string>>(new Set())
const isAllTreeExpanded = computed(() => {
  const expandableKeys = getVisibleExpandableKeys()
  return expandableKeys.length > 0 && expandableKeys.every((key) => expandedKeys.value.includes(key))
})

const applyExpandedKeys = (keys: Iterable<string>) => {
  const nextKeys = Array.from(new Set(keys))
  expandedKeys.value = nextKeys
  treeRef.value?.setExpandedKeys(nextKeys)
}

const syncActiveOnlyTreeState = () => {
  if (!activeOnly.value) return

  const currentVisibleIds = new Set(visibleDeviceIds.value)
  const newlyVisibleIds = Array.from(currentVisibleIds).filter(
    (id) => !previousVisibleActiveDeviceIds.value.has(id)
  )

  clearHiddenDevices(currentVisibleIds)

  if (newlyVisibleIds.length > 0) {
    applyExpandedKeys([...expandedKeys.value, ...getAncestorKeys(newlyVisibleIds)])
  }

  previousVisibleActiveDeviceIds.value = currentVisibleIds
}

const handleActiveOnlyChange = (enabled: boolean) => {
  if (enabled) {
    expandedKeysBeforeActiveOnly.value = [...expandedKeys.value]
    previousVisibleActiveDeviceIds.value = new Set()

    nextTick(() => {
      clearHiddenDevices(visibleDeviceIds.value)
      applyExpandedKeys(getVisibleExpandableKeys())
      previousVisibleActiveDeviceIds.value = new Set(visibleDeviceIds.value)
      handleCheckChange()
      syncCheckedKeys()
    })
    return
  }

  const restoredExpandedKeys = expandedKeysBeforeActiveOnly.value || []
  expandedKeysBeforeActiveOnly.value = null
  previousVisibleActiveDeviceIds.value = new Set()

  nextTick(() => {
    applyExpandedKeys(restoredExpandedKeys)
    handleCheckChange()
    syncCheckedKeys()
  })
}

const handleExpandAll = () => {
  applyExpandedKeys(getVisibleExpandableKeys())
}

const handleCollapseAll = () => {
  applyExpandedKeys([])
}

const handleToggleExpandAll = () => {
  if (isAllTreeExpanded.value) {
    handleCollapseAll()
  } else {
    handleExpandAll()
  }
}

// 连接回调：当 Tree 数据变更（如实时更新、删除）时触发
// 1. handleCheckChange: 重新计算 tableData，确保表格显示正确
// 2. syncCheckedKeys: 确保 Tree 内部选中状态与 checkedKeys 同步
onDataChangedHandler.value = () => {
  nextTick(() => {
    syncActiveOnlyTreeState()
    handleCheckChange()
    syncCheckedKeys()
  })
}

const {
  handleCommand,
  handleDeviceDropdownClick,
  handleOpenWindow,
  getDeviceMenuItems,
  getBatchOperationItems
} = useCloudOperations(
  {
    hostIpMap,
    allHostsMap,
    getRunningCountByHostIp
  },
  {
    updateDeviceNameRef,
    deviceInfoRef,
    backupDialogRef,
    updateImageRef,
    newMachineRef,
    deviceCloneRef,
    setProxyRef,
    batchProxyRef,
    batchProxyCheckRef,
    startProgressRef,
    setTimeZoneLanguageRef,
    modifySystemPropertiesRef,
    execCommandRef,
    batchInstallRef,
    batchExecuteScriptRef,
    batchCloseScriptRef,
    modifyPositionRef,
    copyInfoRef
  }
)

const batchOperationGroups = computed(() => {
  const itemMap = new Map(
    getBatchOperationItems(selectedRows.value).map((item) => [item.command, item])
  )
  const groups = [
    {
      label: t('cloudPhone.batchOperationProxyNetwork'),
      commands: ['batch-set-proxy', 'batch-close-proxy', 'batch-proxy-check']
    },
    {
      label: t('cloudPhone.batchOperationFile'),
      commands: ['batch-install', 'batch-upload']
    },
    {
      label: t('cloudPhone.batchOperationRunControl'),
      commands: ['start', 'restart', 'shutdown', 'delete']
    },
    {
      label: t('cloudPhone.batchOperationDeviceManagement'),
      commands: ['backup', 'renew', 'reset', 'modify-location', 'modify-system-properties']
    },
    {
      label: t('cloudPhone.batchOperationScript'),
      commands: ['execute-command', 'batch-execute-script', 'close-script-execution']
    },
    {
      label: t('cloudPhone.batchOperationWindowInfo'),
      commands: ['copy-info', 'cast', 'sort', 'close-window']
    }
  ]

  return groups.map((group) => ({
    label: group.label,
    items: group.commands.flatMap((command) => {
      const item = itemMap.get(command)
      return item ? [item] : []
    })
  }))
})

const { isGroupControl } = useGroupControl(selectedRows)

const setGroupControl = (value: boolean) => {
  if (value) {
    // 检查是否勾选了下次不在提示
    const skipWarning = localStorage.getItem('skipGroupControlWarning') === 'true'
    if (skipWarning) {
      executeGroupControl()
      return
    }

    const doNotShowAgain = ref(false)
    ElMessageBox({
      title: t('common.tips'),
      message: () => (
        <div>
          <div>{t('cloudPhone.groupControlWarning')}</div>
          <div style="margin-top: 10px">
            <ElCheckbox
              modelValue={doNotShowAgain.value}
              onUpdate:modelValue={(val: boolean) => (doNotShowAgain.value = val)}
            >
              {t('common.doNotShowAgain')}
            </ElCheckbox>
          </div>
        </div>
      ),
      showCancelButton: true,
      confirmButtonText: t('common.confirm'),
      cancelButtonText: t('common.cancel'),
      type: 'warning'
    }).then(() => {
      if (doNotShowAgain.value) {
        localStorage.setItem('skipGroupControlWarning', 'true')
      }
      executeGroupControl()
    }).catch(() => {
      // 用户点击取消或关闭弹窗
    })
  } else {
    // 通知后端关闭群控
    ipc.send(DATA_EVENTS.SET_GROUP_CONTROL, false)
    isGroupControl.value = false
  }
}

const executeGroupControl = () => {
  // 调用一键关闭
  ipc.send(CLOUD_CLOSE, { closeAll: true })
  // 通知后端开启群控
  ipc.send(DATA_EVENTS.SET_GROUP_CONTROL, true)
  isGroupControl.value = true
}

// ==========================================
// 剩余逻辑 (UI交互)
// ==========================================

// 监听筛选条件变化，重新触发过滤和表格更新
watch(
  () => deviceFilter.value,
  () => {
    handleCheckChange()
  }
)

watch(
  () => deviceTypeFilter.value,
  () => {
    handleCheckChange()
  }
)

const handleRefresh = async () => {
  await loadTree()
  onDataChangedHandler.value?.()
}

const handleCreateCloud = () => {
  createCloudRef.value?.init(Array.from(allHostsMap.values()))
}

const handleOpenGroupWindow = (device: Device) => {
  if (isGroupControl.value) {
    handleOpenWindow(device)
  } else {
    handleOpenWindow(device)
  }
}

const handleDeleteGroup = (group: Group) => {
  ElMessageBox.confirm(
    t('cloudPhone.deleteGroupConfirm', { name: group.name }),
    t('common.tips'),
    {
      confirmButtonText: t('common.confirm'),
      cancelButtonText: t('common.cancel'),
      type: 'warning'
    }
  ).then(async () => {
    const res = await ipc.invoke(DATA_EVENTS.DELETE_GROUP, group.id)
    if (res.success) {
      ElMessage.success(t('cloudPhone.deleteGroupSuccess'))
    } else {
      ElMessage.error(res.error || t('cloudPhone.deleteGroupFailed'))
    }
  })
}

const handleGridCommand = (command: string, device: Device) => {
  handleCommand(command, [device])
}

const toggleBatchPanel = () => {
  isBatchPanelExpanded.value = !isBatchPanelExpanded.value
}

const handleViewModeCommand = (command: string) => {
  if (command === 'list') {
    viewMode.value = 'list'
  } else if (command === 'grid') {
    viewMode.value = 'grid'
  } else if (command === 'grid-portrait') {
    gridOrientation.value = 'portrait'
  } else if (command === 'grid-landscape') {
    gridOrientation.value = 'landscape'
  } else if (command === 'grid-large') {
    gridSize.value = 'large'
  } else if (command === 'grid-medium') {
    gridSize.value = 'medium'
  } else if (command === 'grid-small') {
    gridSize.value = 'small'
  }
}

const handleShutdownHost = async (host: Host) => {
  try {
    await ElMessageBox.confirm(
      t('cloudPhone.restartHostConfirm', { ip: host.ip }),
      t('common.tips'),
      {
        confirmButtonText: t('common.confirm'),
        cancelButtonText: t('common.cancel'),
        type: 'warning'
      }
    )

    const res = await ipc.invoke(DATA_EVENTS.RESTART_HOST, toRaw(host))
    if (res.success) {
      ElMessage.success(t('cloudPhone.restartHostSuccess'))
      loadTree()
    } else {
      ElMessage.error(res.error || t('common.operationFailed'))
    }
  } catch (error: any) {
    if (error !== 'cancel') {
      ElMessage.error(error?.message || t('common.operationFailed'))
    }
  }
}

/**
 * 获取设备的IP和ADB显示文本
 */
const getDeviceIpAdb = (device: Device): string => {
  if (!device) return ''

  if (device.network_mode === 'macvlan') {
    if (device.state !== DeviceState.StateRunning) {
      return '-'
    }
    const ip = device.ip || ''
    const adbPort = MacvlanPortMap.adb
    return ip && adbPort ? formatHostPort(ip, adbPort) : ''
  } else {
    const hostIp = device.host_ip || ''
    const adb = device.adb
    return hostIp && adb ? formatHostPort(hostIp, adb) : ''
  }
}

/**
 * 复制设备的IP和ADB信息
 */
const handleCopyIpAdb = (device: Device) => {
  const text = getDeviceIpAdb(device)
  if (text) {
    copyToClipboard(text, () => ElMessage.success(t('common.copySuccess')))
  }
}
// 使用封装的 hook 监听高度变化
const { cleanup: cleanupTreeObserver } = useResizeObserver(sidebarTreeRef, {
  throttleTime: 100,
  onResize: (entry) => {
    treeHeight.value = entry.contentRect.height
  }
})

// 监听批量操作面板高度变化，动态计算表格偏移
const { cleanup: cleanupPanelObserver } = useResizeObserver(batchPanelRef, {
  throttleTime: 50,
  onResize: (entry) => {
    // 只有当面板展开时才更新高度
    if (isBatchPanelExpanded.value) {
      batchPanelHeight.value = entry.contentRect.height
    }
  }
})

// 监听展开状态变化，立即更新高度
watch(
  isBatchPanelExpanded,
  (expanded) => {
    if (expanded && batchPanelRef.value) {
      // 使用 nextTick 确保 DOM 已更新
      nextTick(() => {
        const height = batchPanelRef.value?.offsetHeight || 0
        batchPanelHeight.value = height
      })
    } else {
      batchPanelHeight.value = 0
    }
  },
  { immediate: true }
)

onUnmounted(() => {
  cleanupTreeObserver()
  cleanupPanelObserver()
})

// 表格列定义
const columns = computed(() => [
  {
    key: 'db_id',
    dataKey: 'db_id',
    title: t('cloudPhone.deviceId'),
    width: 180,
    flexGrow: 1,
    cellRenderer: ({ cellData }) => <CopyText text={cellData} />
  },
  {
    key: 'user_name',
    dataKey: 'user_name',
    title: t('cloudPhone.deviceName'),
    width: 150,
    flexGrow: 1,
    cellRenderer: ({ cellData }) => <CopyText text={cellData} />
  },
  {
    key: 'device_type',
    dataKey: 'device_type',
    title: t('cloudPhone.deviceType'),
    align: 'center' as const,
    width: 80,
    flexGrow: 1,
    cellRenderer: ({ cellData }) => (
      <CopyText
        text={
          cellData === DeviceType.VIRTUAL
            ? DeviceTypeMap.value[DeviceType.VIRTUAL]
            : DeviceTypeMap.value[DeviceType.REAL]
        }
        color={cellData === DeviceType.VIRTUAL ? 'var(--el-color-primary)' : 'var(--el-color-success)'}
      />
    )
  },
  {
    key: 'adb',
    dataKey: 'adb',
    title: t('cloudPhone.adbPort'),
    width: 160,
    // @ts-ignore
    cellRenderer: ({ cellData, rowData }: { cellData: string; rowData: Device }) => (
      <CopyText text={getDeviceIpAdb(rowData)} color="var(--el-color-primary)" />
    )
  },

  {
    key: 'state',
    dataKey: 'state',
    title: t('cloudPhone.status'),
    width: 80,
    flexGrow: 1,
    cellRenderer: ({ cellData }: { cellData: DeviceState }) => (
      <CopyText text={DeviceStateMap.value[cellData]} color={DeviceStateColorMap[cellData]} />
    )
  },
  {
    key: 'aosp_version',
    dataKey: 'aosp_version',
    title: t('cloudPhone.androidVersion'),
    width: 120,
    flexGrow: 1,
    cellRenderer: ({ cellData }) => <CopyText text={`Android ${cellData}`} color="var(--el-color-primary)" />
  },
  {
    key: 'image',
    dataKey: 'image',
    title: t('cloudPhone.imageVersion'),
    width: 290,
    cellRenderer: ({ cellData }) => <CopyText text={cellData.replace(/:latest$/, '')} />
  },
  {
    key: 'created',
    dataKey: 'created',
    title: t('cloudPhone.createTime'),
    width: 180,
    flexGrow: 1
  },
  {
    key: 'operations',
    title: t('cloudPhone.action'),
    width: 160,
    fixed: TableV2FixedDir.RIGHT,
    cellRenderer: ({ rowData }: { rowData: Device }) => {
      if (rowData.state === DeviceState.StateOffline) {
        return <span style="color: var(--el-text-color-secondary); font-size: 13px;">-</span>
      }
      return (
        <div style="display: flex; align-items: center; gap: 12px;">
          <ElButton
            type="primary"
            link
            icon={rowData.state === DeviceState.StateStopped ? VideoPlay : Iphone}
            disabled={
              rowData.state !== DeviceState.StateStopped &&
              rowData.state !== DeviceState.StateRunning
            }
            onClick={() =>
              rowData.state === DeviceState.StateStopped
                ? handleCommand('start', [rowData])
                : handleOpenGroupWindow(rowData)
            }
            style="font-size: 13px;"
          >
            {rowData.state === DeviceState.StateStopped ? t('cloudPhone.powerOn') : t('cloudPhone.openWindow')}
          </ElButton>
          <ElDropdown
            trigger="click"
            onCommand={(command: string) => handleDeviceDropdownClick(command, [rowData])}
          >
            {{
              default: () => (
                <ElButton text circle style="width: 24px; height: 24px; min-height: 24px;">
                  <ElIcon color="var(--el-text-color-secondary)" size={16}>
                    <MoreFilled />
                  </ElIcon>
                </ElButton>
              ),
              dropdown: () => (
                <ElDropdownMenu class="device-actions-menu">
                  {getDeviceMenuItems(rowData).map((item) => (
                    <ElDropdownItem command={item.command} divided={item.divided}>
                      {item.label}
                    </ElDropdownItem>
                  ))}
                </ElDropdownMenu>
              )
            }}
          </ElDropdown>
        </div>
      )
    }
  }
])
</script>

<style scoped lang="scss">
/* 保持原有样式 */
.cloud-phone-page {
  width: 100%;
  height: 100%;
  display: flex;
  background: var(--el-bg-color);

  /* 禁用页面内所有复选框动画，提升大批量操作流畅度 */
  :deep(.el-checkbox) {

    .el-checkbox__input,
    .el-checkbox__inner,
    .el-checkbox__inner::after {
      transition: none !important;
      animation: none !important;
    }
  }
}

/* ... 来自原有的样式 ... */
/* 侧边栏样式 */
.cloud-phone-sidebar {
  width: 300px;
  display: flex;
  flex-direction: column;
  background: var(--el-bg-color);
  border-right: 1px solid var(--el-border-color);
  overflow: hidden;
}

.sidebar-search {
  padding: 16px;
  border-bottom: 1px solid var(--el-border-color);
}

.sidebar-actions {
  display: flex;
  gap: 8px;
  padding: 3px 0px;
  border-bottom: 1px solid var(--el-border-color);
}

.sidebar-actions .el-button {
  flex: 1;
  font-size: 13px;
}

.sidebar-tree-controls {
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  background: var(--el-fill-color-lighter);
  border-bottom: 1px solid var(--el-border-color-light);
}

.active-only-control,
.tree-expand-actions {
  display: flex;
  align-items: center;
}

.active-only-control {
  gap: 8px;
  color: var(--el-text-color-regular);
  font-size: 12px;
}

.tree-expand-actions {
  gap: 2px;

  :deep(.el-button) {
    width: 24px;
    height: 24px;
    min-height: 24px;
    color: var(--el-text-color-secondary);

    &:hover {
      color: var(--el-color-primary);
      background: var(--el-color-primary-light-9);
    }
  }
}

.sidebar-tree {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}

.tree-node {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 14px;
  padding: 6px 8px;
  /* 增加内边距，让间距更大 */
  width: 100%;
  /* Ensure full width */
  overflow: hidden;
  /* Prevent overflow */
}

.node-icon {
  color: var(--el-text-color-secondary);
  font-size: 16px;
  flex-shrink: 0;
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
  margin-right: 4px;
  /* Add some space */
}

.status-dot.online {
  background-color: var(--el-color-success);
  animation: breathing 2s infinite ease-in-out;
}

@keyframes breathing {
  0% {
    box-shadow: 0 0 0 0 rgba(103, 194, 58, 0.7);
  }

  50% {
    box-shadow: 0 0 6px 2px rgba(103, 194, 58, 0.4);
  }

  100% {
    box-shadow: 0 0 0 0 rgba(103, 194, 58, 0.7);
  }
}

.status-dot.offline {
  background-color: var(--el-color-danger);
}

.status-dot.stopped {
  background-color: var(--el-text-color-secondary);
}

.node-label {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  overflow: hidden;
  /* For text ellipsis */
  min-width: 0;
  /* Flexbox trick for ellipsis */
  box-sizing: border-box;
}

.label-text {
  display: block;
  /* 很重要 */
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  min-width: 0;
  font-size: 14px;
}

.label-device-content .label-text {
  font-size: 12px;
}

.label-device {
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
  flex: 1;
  min-width: 0;
  padding: 2px 6px;
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
  gap: 6px;
}

.label-device:hover {
  border-color: var(--el-text-color-placeholder);
  background-color: var(--el-bg-color-page);
}

.label-device-content {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
}

.label-device .node-label-tool {
  opacity: 1;
  flex-shrink: 0;
}

.label-subtext {
  font-size: 10px;
  color: var(--el-text-color-regular);
  border-radius: 3px;
  background-color: transparent;
  border: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
  transition: all 0.2s ease;
  display: inline-block;
  width: fit-content;
  max-width: 100%;
  line-height: 1.4;
}

.label-subtext:hover {
  color: var(--el-color-primary);
}

.node-label-tool {
  display: flex;
  align-items: center;
  gap: 5px;
  opacity: 0;
  transition: opacity 0.2s ease;
  flex-shrink: 0;
}

.tree-node:hover .node-label-tool {
  opacity: 1;
}

.tool-icon {
  cursor: pointer;
  color: var(--el-color-primary);
  margin: 2px;
}

.tool-icon:hover {
  background-color: var(--el-fill-color-light);
  color: var(--el-color-primary);
}

.node-count {
  font-size: 14px;
}

:deep(.el-tree-node__content) {
  height: 44px;
  padding: 0 8px;
}

:deep(.el-tree-node__content:hover) {
  background-color: var(--el-bg-color-page);
}

:deep(.el-tree-node.is-current > .el-tree-node__content) {
  background-color: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
}

/* 主内容区样式 */
.cloud-phone-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.page-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
  border-bottom: 1px solid var(--el-border-color);
  position: relative;
  z-index: 1;
}

.toolbar-left .el-button.is-active {
  color: var(--el-color-primary);
  background-color: var(--el-color-primary-light-9);
}

.expand-icon {
  margin-left: 4px;
  transition: transform 0.3s ease;
  font-size: 12px;
}

.expand-icon.is-expanded {
  transform: rotate(180deg);
}

.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.selected-count {
  color: var(--el-color-primary);
  font-size: 14px;
  flex-shrink: 0;
  font-weight: 500;
}

/* 群控开关样式 */
.group-control-switch {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 6px 14px;
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.2s ease;
  user-select: none;
  font-size: 14px;
  color: var(--el-text-color-regular);
  background-color: transparent;
  border: 1px solid transparent;
  height: 32px;
  box-sizing: border-box;
}

.group-control-switch:hover {
  background-color: var(--el-bg-color-page);
  color: var(--el-color-primary);
}

.group-control-switch.is-active {
  color: var(--el-color-primary);
  background-color: var(--el-color-primary-light-9);
  border-color: var(--el-color-primary-light-6);
}

.group-control-switch.is-active:hover {
  background-color: var(--el-color-primary-light-8);
  border-color: var(--el-color-primary-light-5);
}

.group-control-icon {
  font-size: 16px;
  transition: color 0.2s ease;
  flex-shrink: 0;
}

.group-control-switch:hover .group-control-icon,
.group-control-switch.is-active .group-control-icon {
  color: var(--el-color-primary);
}

.group-control-label {
  font-size: 14px;
  white-space: nowrap;
  transition: color 0.2s ease;
  font-weight: 400;
  line-height: 1;
}

.group-control-switch.is-active .group-control-label {
  font-weight: 500;
}

/* 调整开关样式以匹配整体风格 */
// .group-control-switch :deep(.el-switch) {
//   margin-left: 0;
// }

// .group-control-switch :deep(.el-switch__core) {
//   width: 36px;
//   height: 20px;
// }

// .group-control-switch :deep(.el-switch__core::after) {
//   width: 16px;
//   height: 16px;
// }

/* 批量操作面板样式 - 使用绝对定位脱离文档流，避免影响表格布局计算 */
.batch-operations-panel {
  position: absolute;
  top: 100%;
  left: 0;
  right: 0;
  border-bottom: 1px solid var(--el-border-color);
  z-index: 10;
  overflow: hidden;
  /* 使用 transform 和 opacity 做动画，不触发重排 */
  transform: translateY(-100%);
  opacity: 0;
  pointer-events: none;
}

.batch-operations-panel.is-expanded {
  transform: translateY(0);
  opacity: 1;
  pointer-events: auto;
}

.batch-operations-content {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  padding: 3.5px 8px;
  box-sizing: border-box;
}

.batch-operation-btn {
  font-size: 12px;
  margin-left: 2px !important;
}

.batch-operation-btn:hover {
  color: var(--el-color-primary);
}

.batch-operation-group-btn {
  padding-inline: 8px;
}

.batch-operation-group-arrow {
  margin-left: 4px;
  font-size: 12px;
}

.page-content {
  flex: 1;
  overflow: hidden;
  /* 使用 transform 偏移，不触发重排，避免表格重新计算 */
  transform: translateY(0);
  transition: transform 0.3s ease;
  padding: 5px;
  box-sizing: border-box;
}

/* 偏移量通过内联样式动态设置，不再使用 CSS 类 */

.more-icon {
  cursor: pointer;
  font-size: 18px;
  padding: 4px;
  transition: color 0.3s;
}

.more-icon:hover {
  color: var(--el-color-primary);
}
</style>

<style lang="scss">
.device-actions-menu {
  max-height: 45vh;
  overflow-y: auto;
}

.batch-operation-menu {
  min-width: 150px;
}

.batch-operation-menu .is-danger {
  color: var(--el-color-danger);
}

.batch-operation-menu .is-danger:hover,
.batch-operation-menu .is-danger:focus {
  color: var(--el-color-danger);
  background-color: var(--el-color-danger-light-9);
}
</style>
