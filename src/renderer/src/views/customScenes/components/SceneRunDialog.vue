<template>
  <vmos-dialog
    v-model="visible"
    :title="
      currentRun ? `执行场景 · ${currentRun.sceneName}` : `运行 · ${scene?.displayName || ''}`
    "
    width="1100px"
    class="scene-run-dialog"
  >
    <template v-if="!currentRun">
      <el-alert
        v-if="preparing"
        :title="preparingMessage"
        type="info"
        :closable="false"
        show-icon
        class="run-alert"
      />
      <el-alert
        v-else-if="environment && !environment.ok"
        :title="environment.message"
        type="error"
        :closable="false"
        show-icon
        class="run-alert"
      >
        <template v-if="environment.installCommand" #default>
          <div class="install-command">
            <code>{{ environment.installCommand }}</code>
            <el-button size="small" @click="copyInstallCommand">复制安装命令</el-button>
          </div>
        </template>
      </el-alert>

      <section class="selection-section">
        <div class="section-heading">
          <div>
            <h3>待执行容器</h3>
            <p v-if="selectedDevices.length === 0" class="selection-error">请选择执行的容器</p>
            <p v-else>已选择 {{ selectedDevices.length }} 个运行中的容器</p>
          </div>
          <el-button type="primary" plain @click="showDevicePicker = !showDevicePicker">
            {{ showDevicePicker ? '收起容器列表' : '选择容器' }}
          </el-button>
        </div>

        <div v-if="selectedDevices.length" class="selected-devices">
          <span v-for="device in selectedDevices" :key="device.id" class="selected-device-tooltip">
            <el-tooltip :content="deviceDisplayName(device)" placement="top" :show-after="200">
              <el-tag closable size="large" @close="toggleDevice(false, device)">
                {{ deviceDisplayName(device) }}
              </el-tag>
            </el-tooltip>
          </span>
        </div>

        <div v-show="showDevicePicker" class="device-picker">
          <el-input
            v-model="deviceSearch"
            clearable
            placeholder="搜索容器名称、ID 或主机地址"
            class="device-search"
          />
          <div class="device-grid">
            <div v-for="device in filteredDevices" :key="device.id" class="device-option-wrapper">
              <el-tooltip :content="deviceDisplayName(device)" placement="top" :show-after="200">
                <div
                  class="device-option"
                  :class="{ 'is-selected': selectedIds.includes(device.id) }"
                  @click="toggleDevice(!selectedIds.includes(device.id), device)"
                >
                  <el-checkbox
                    :model-value="selectedIds.includes(device.id)"
                    @click.stop
                    @change="(checked) => toggleDevice(Boolean(checked), device)"
                  />
                  <div class="device-option-info">
                    <strong>{{ deviceDisplayName(device) }}</strong>
                  </div>
                </div>
              </el-tooltip>
            </div>
          </div>
          <el-empty v-if="filteredDevices.length === 0" description="没有可执行的运行中容器" />
        </div>
      </section>

      <slot
        v-if="scene"
        name="runtime-form"
        :scene="scene"
        :register="registerRuntimeFormController"
      />

      <div class="run-options">
        <el-form-item label="请求超时">
          <el-input-number v-model="requestTimeout" :min="1" :max="600" />
          <span class="unit">秒</span>
        </el-form-item>
        <el-form-item label="并发上限">
          <el-input-number v-model="concurrency" :min="1" :max="20" />
          <span class="option-tip">超过上限的容器自动排队</span>
        </el-form-item>
      </div>
      <div class="screenshot-options">
        <el-checkbox v-model="keepScreenshots">保留每一步截图</el-checkbox>
        <div v-if="keepScreenshots" class="screenshot-path-row">
          <span class="screenshot-path-label">截图保存路径</span>
          <el-input v-model="screenshotStoragePath" readonly />
          <el-button @click="selectScreenshotStoragePath">选择目录</el-button>
        </div>
      </div>
    </template>

    <template v-else>
      <div class="run-summary">
        <div>
          <strong>{{ currentRun.total }}</strong
          ><span>总任务</span>
        </div>
        <div class="running">
          <strong>{{ statusCount('running') }}</strong
          ><span>运行中</span>
        </div>
        <div class="queued">
          <strong>{{ statusCount('queued') }}</strong
          ><span>排队</span>
        </div>
        <div class="success">
          <strong>{{ statusCount('success') }}</strong
          ><span>成功</span>
        </div>
        <div class="failed">
          <strong>{{ statusCount('failed') }}</strong
          ><span>失败</span>
        </div>
      </div>
      <el-scrollbar max-height="520px">
        <div class="task-list">
          <div v-for="task in tasks" :key="task.id" class="task-row">
            <div class="task-state">
              <span :class="['status-dot', task.status]" />
              <div>
                <strong>{{ task.deviceName }}</strong>
                <p>{{ task.deviceId }}</p>
              </div>
            </div>
            <el-tag :type="statusType(task.status)">{{ statusText(task.status) }}</el-tag>
            <span class="task-duration">{{ durationText(task) }}</span>
            <el-button size="small" @click="openLog(task.id)">查看日志</el-button>
            <el-button
              v-if="task.status === 'queued' || task.status === 'running'"
              size="small"
              type="danger"
              plain
              @click="stopTask(task.id)"
            >
              停止
            </el-button>
          </div>
        </div>
      </el-scrollbar>
    </template>

    <template #footer>
      <el-button @click="visible = false">{{ currentRun ? '后台运行' : '取消' }}</el-button>
      <el-button
        v-if="currentRun && (currentRun.status === 'queued' || currentRun.status === 'running')"
        type="danger"
        plain
        @click="stopRun"
      >
        停止全部
      </el-button>
      <el-button
        v-if="!currentRun"
        type="primary"
        :loading="preparing || starting"
        :disabled="preparing || selectedDevices.length === 0 || !environment?.ok"
        @click="startRun"
      >
        {{ preparing ? '准备中…' : starting ? '启动中…' : '执行' }}
      </el-button>
    </template>
  </vmos-dialog>
  <SceneLogDialog ref="logDialogRef" />
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ipc } from '@renderer/core/ipc'
import { useCloudTree, type TreeNode } from '@renderer/views/cloudPhone/hooks/useCloudTree'
import { CONFIG_EVENTS } from '@shared/ipc/config.types'
import { CONFIG_KEYS } from '@shared/constant'
import { SHARED_EVENTS } from '@shared/ipc/shared.types'
import { DeviceState, type Device } from '@shared/ipc/data.types'
import {
  CUSTOM_SCENE_EVENTS,
  type CustomSceneRecord,
  type SceneEnvironmentStatus,
  type SceneManifest,
  type SceneRunRecord,
  type SceneRunTaskRecord,
  type SceneTaskStatus
} from '@shared/ipc/customScene.types'
import SceneLogDialog from './SceneLogDialog.vue'
import type {
  RegisterSceneRunForm,
  SceneRunFormController
} from '@renderer/components/vmos_scripts/types'

const visible = ref(false)
const scene = ref<CustomSceneRecord>()
const environment = ref<SceneEnvironmentStatus>()
const selectedIds = ref<string[]>([])
const showDevicePicker = ref(true)
const deviceSearch = ref('')
const concurrency = ref(5)
const requestTimeout = ref(30)
const keepScreenshots = ref(false)
const screenshotStoragePath = ref('')
const preparing = ref(false)
const preparingMessage = ref('')
const starting = ref(false)
const currentRun = ref<SceneRunRecord>()
const tasks = ref<SceneRunTaskRecord[]>([])
const logDialogRef = ref<InstanceType<typeof SceneLogDialog>>()
const runtimeFormController = ref<SceneRunFormController>()
const { treeData } = useCloudTree()

const allRunningDevices = computed(() => {
  const result: Device[] = []
  const collect = (nodes: TreeNode[]) => {
    for (const node of nodes) {
      if (node.type === 'device') {
        const device = node.originalData as Device
        if (device.state === DeviceState.StateRunning && device.host_ip) result.push(device)
      }
      if (node.children) collect(node.children)
    }
  }
  collect(treeData.value)
  return result
})

const filteredDevices = computed(() => {
  const query = deviceSearch.value.trim().toLowerCase()
  if (!query) return allRunningDevices.value
  return allRunningDevices.value.filter((device) =>
    [device.user_name, device.db_id, device.id, device.host_ip]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(query))
  )
})

const selectedDevices = computed(() =>
  allRunningDevices.value.filter((device) => selectedIds.value.includes(device.id))
)

const toggleDevice = (checked: boolean, device: Device) => {
  const set = new Set(selectedIds.value)
  if (checked) set.add(device.id)
  else set.delete(device.id)
  selectedIds.value = [...set]
}

const deviceDisplayName = (device: Device) => device.user_name || device.db_id || device.id

const open = async (record: CustomSceneRecord) => {
  scene.value = record
  currentRun.value = undefined
  tasks.value = []
  selectedIds.value = []
  showDevicePicker.value = true
  keepScreenshots.value = false
  environment.value = undefined
  preparing.value = true
  preparingMessage.value = '正在打开运行面板…'
  visible.value = true
  runtimeFormController.value?.reset()

  try {
    const manifest = JSON.parse(record.manifest) as SceneManifest
    requestTimeout.value = manifest.requestTimeoutDefault || 30

    preparingMessage.value = '正在加载运行参数…'
    const [concurrencyResult, screenshotPathResult] = await Promise.all([
      ipc.invoke<string>(CONFIG_EVENTS.GET_CONFIGS, CONFIG_KEYS.CUSTOM_SCENE_CONCURRENCY),
      ipc.invoke<string>(CONFIG_EVENTS.GET_CONFIGS, CONFIG_KEYS.SCREENSHOT_STORAGE_PATH)
    ])
    concurrency.value = Math.min(20, Math.max(1, Number(concurrencyResult.data) || 5))
    screenshotStoragePath.value = screenshotPathResult.data || ''

    preparingMessage.value = '正在检查场景运行环境…'
    const envResult = await ipc.invoke<SceneEnvironmentStatus>(
      CUSTOM_SCENE_EVENTS.CHECK_ENVIRONMENT,
      record.id
    )
    if (!envResult.success || !envResult.data) {
      throw new Error(envResult.error || '场景环境检测失败')
    }
    environment.value = envResult.data
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : String(error))
  } finally {
    preparing.value = false
    preparingMessage.value = ''
  }
}

const selectScreenshotStoragePath = async () => {
  const result = await ipc.invoke<string>(SHARED_EVENTS.SELECT_FILE, {
    properties: ['openDirectory']
  })
  if (!result.success || !result.data) return
  const saveResult = await ipc.invoke(CONFIG_EVENTS.SET_CONFIG, {
    key: CONFIG_KEYS.SCREENSHOT_STORAGE_PATH,
    value: result.data
  })
  if (!saveResult.success) {
    ElMessage.error(saveResult.error || '保存截图路径失败')
    return
  }
  screenshotStoragePath.value = result.data
}

const openExisting = async (run: SceneRunRecord) => {
  preparing.value = false
  preparingMessage.value = ''
  currentRun.value = run
  scene.value = undefined
  await refreshTasks()
  visible.value = true
}

const startRun = async () => {
  if (!scene.value || !environment.value?.ok || selectedDevices.value.length === 0) return
  starting.value = true
  try {
    await runtimeFormController.value?.validate()
    const runtimeParameters = runtimeFormController.value?.getRuntimeParameters()
    await ipc.invoke(CONFIG_EVENTS.SET_CONFIG, {
      key: CONFIG_KEYS.CUSTOM_SCENE_CONCURRENCY,
      value: String(concurrency.value)
    })
    const result = await ipc.invoke<SceneRunRecord>(CUSTOM_SCENE_EVENTS.START_RUN, {
      sceneId: scene.value.id,
      devices: selectedDevices.value.map((device) => ({
        id: String(device.db_id || device.id),
        user_name: String(device.user_name || device.db_id || device.id),
        host_ip: String(device.host_ip),
        state: DeviceState.StateRunning
      })),
      concurrency: concurrency.value,
      requestTimeout: requestTimeout.value,
      keepScreenshots: keepScreenshots.value,
      screenshotStoragePath: keepScreenshots.value ? screenshotStoragePath.value : undefined,
      runtimeParameters
    })
    if (!result.success || !result.data) throw new Error(result.error || '启动场景失败')
    currentRun.value = result.data
    await refreshTasks()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : String(error))
  } finally {
    starting.value = false
  }
}

const registerRuntimeFormController: RegisterSceneRunForm = (controller) => {
  runtimeFormController.value = controller || undefined
}

const refreshTasks = async () => {
  if (!currentRun.value) return
  const result = await ipc.invoke<SceneRunTaskRecord[]>(
    CUSTOM_SCENE_EVENTS.LIST_TASKS,
    currentRun.value.id
  )
  if (result.success) tasks.value = result.data || []
}

const stopTask = async (taskId: string) => {
  await ipc.invoke(CUSTOM_SCENE_EVENTS.STOP_TASK, taskId)
}

const stopRun = async () => {
  if (currentRun.value) await ipc.invoke(CUSTOM_SCENE_EVENTS.STOP_RUN, currentRun.value.id)
}

const openLog = (taskId: string) => logDialogRef.value?.open(tasks.value, taskId)
const copyInstallCommand = async () => {
  if (!environment.value?.installCommand) return
  await navigator.clipboard.writeText(environment.value.installCommand)
  ElMessage.success('安装命令已复制')
}

const statusCount = (status: SceneTaskStatus) =>
  tasks.value.filter((task) => task.status === status).length
const statusText = (status: SceneTaskStatus) =>
  ({
    queued: '排队',
    running: '运行中',
    success: '成功',
    failed: '失败',
    stopped: '已停止',
    interrupted: '意外中断'
  })[status]
const statusType = (status: SceneTaskStatus) => {
  if (status === 'success') return 'success'
  if (status === 'failed' || status === 'interrupted') return 'danger'
  if (status === 'running') return 'primary'
  return 'info'
}
const durationText = (task: SceneRunTaskRecord) => {
  if (!task.startTime) return '--'
  const end = task.endTime || Date.now()
  return `${Math.max(0, Math.floor((end - task.startTime) / 1000))}s`
}

const stopRunUpdated = ipc.on<SceneRunRecord>(CUSTOM_SCENE_EVENTS.RUN_UPDATED, (run) => {
  if (currentRun.value?.id === run.id) currentRun.value = run
})
const stopTaskUpdated = ipc.on<SceneRunTaskRecord>(CUSTOM_SCENE_EVENTS.TASK_UPDATED, (task) => {
  if (currentRun.value?.id !== task.runId) return
  const index = tasks.value.findIndex((item) => item.id === task.id)
  if (index >= 0) tasks.value[index] = task
  else tasks.value.push(task)
})

onUnmounted(() => {
  stopRunUpdated()
  stopTaskUpdated()
})

defineExpose({ open, openExisting })
</script>

<style scoped>
.run-alert {
  margin-bottom: 14px;
}
.install-command {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}
.install-command code {
  flex: 1;
  padding: 7px;
  border-radius: 4px;
  background: var(--el-fill-color);
  overflow-wrap: anywhere;
}
.selection-section {
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
  padding: 14px;
}
.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.section-heading h3 {
  margin-bottom: 4px;
}
.section-heading p {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.section-heading .selection-error {
  color: var(--el-color-danger);
}
.selected-devices {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.selected-device-tooltip {
  display: inline-flex;
  max-width: 100%;
}
.device-picker {
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--el-border-color-lighter);
}
.device-search {
  width: 360px;
  margin-bottom: 12px;
}
.device-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, 126px);
  gap: 12px;
  max-height: 330px;
  overflow-y: auto;
  align-items: start;
}
.device-option {
  display: flex;
  width: 126px;
  min-height: 64px;
  box-sizing: border-box;
  align-items: center;
  gap: 8px;
  padding: 10px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  background: var(--el-bg-color);
  cursor: pointer;
  transition:
    border-color 0.2s,
    box-shadow 0.2s;
}
.device-option-wrapper {
  width: 126px;
}
.device-option:hover,
.device-option.is-selected {
  border-color: var(--el-color-primary);
  box-shadow: 0 0 0 1px var(--el-color-primary-light-5);
}
.device-option-info {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.device-option-info strong {
  display: block;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--el-text-color-primary);
  font-size: 13px;
}
.run-options {
  display: flex;
  gap: 48px;
  margin-top: 16px;
}
.screenshot-options {
  display: flex;
  align-items: center;
  gap: 20px;
  margin-top: 14px;
}
.screenshot-path-row {
  display: flex;
  min-width: 0;
  flex: 1;
  align-items: center;
  gap: 8px;
}
.screenshot-path-row :deep(.el-input) {
  flex: 1;
}
.screenshot-path-label {
  flex: 0 0 auto;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.run-options :deep(.el-form-item) {
  margin-bottom: 0;
}
.unit,
.option-tip {
  margin-left: 8px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.run-summary {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 12px;
  margin-bottom: 16px;
}
.run-summary > div {
  display: flex;
  flex-direction: column;
  padding: 14px;
  border-radius: 8px;
  background: var(--el-fill-color-light);
}
.run-summary strong {
  font-size: 24px;
}
.run-summary span {
  color: var(--el-text-color-secondary);
}
.run-summary .success strong {
  color: var(--el-color-success);
}
.run-summary .failed strong {
  color: var(--el-color-danger);
}
.task-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.task-row {
  display: grid;
  grid-template-columns: minmax(260px, 1fr) 90px 70px 84px 70px;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 7px;
}
.task-state {
  display: flex;
  align-items: center;
  gap: 10px;
}
.task-state p {
  color: var(--el-text-color-secondary);
  font-size: 11px;
}
.status-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--el-text-color-placeholder);
}
.status-dot.running {
  background: var(--el-color-primary);
}
.status-dot.success {
  background: var(--el-color-success);
}
.status-dot.failed,
.status-dot.interrupted {
  background: var(--el-color-danger);
}
.task-duration {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
