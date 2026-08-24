<template>
  <VmosDialog
    v-model="visible"
    class="start-progress-dialog"
    :title="t('cloudPhone.startProgressTitle')"
    width="720px"
    :show-close="!isProcessing"
    @closed="handleClosed"
  >
    <div class="start-task-list">
      <div v-for="task in taskList" :key="task.key" class="start-task-item">
        <div class="task-header">
          <span class="device-name">{{ getDeviceName(task.device) }}</span>
          <span class="device-id">{{ task.device.db_id || task.device.id }}</span>
        </div>

        <el-progress
          :percentage="task.percentage"
          :stroke-width="20"
          :status="getProgressStatus(task)"
          :text-inside="true"
        >
          <span>{{ getPhaseText(task) }}</span>
        </el-progress>

        <div v-if="task.error" class="task-error">{{ getFailureText(task) }}：{{ task.error }}</div>
      </div>
    </div>

    <template #footer>
      <el-button :disabled="isProcessing" @click="visible = false">
        {{ isProcessing ? t('cloudPhone.startProgressProcessing') : t('cloudPhone.close') }}
      </el-button>
    </template>
  </VmosDialog>
</template>

<script setup lang="ts">
import { ref, toRaw } from 'vue'
import { ElMessage } from 'element-plus'
import type { ProgressProps } from 'element-plus'
import { DATA_EVENTS, type Device, type Proxy } from '@shared/ipc/data.types'
import { getErrorMessage } from '@shared/api'
import { PROXY_EVENTS } from '@shared/ipc/proxy.types'
import { ipc } from '@renderer/core/ipc'
import { useI18n } from 'vue-i18n'
import {
  restoreProxyAfterDeviceStart,
  runWithConcurrency,
  type StartProxyRecoveryPhase
} from '../utils/startProxyRecovery'
import { isRequestTimeoutError } from '../utils/proxyOperationRetry'
import { bindProxiesToDevice } from '../services/proxyRuntimeService'

const { t } = useI18n()

type StartTaskPhase = 'starting' | StartProxyRecoveryPhase | 'proxy_skipped' | 'completed'
type StartTaskStatus = 'processing' | 'success' | 'error'
type StartFailureKind = 'start' | 'readiness' | 'proxy'

interface StartTask {
  key: string
  device: Device
  status: StartTaskStatus
  phase: StartTaskPhase
  percentage: number
  error?: string
  failureKind?: StartFailureKind
}

const MAX_RECOVERY_CONCURRENCY = 5
const visible = ref(false)
const isProcessing = ref(false)
const taskList = ref<StartTask[]>([])

const phasePercentages: Record<StartTaskPhase, number> = {
  starting: 10,
  waiting_device: 30,
  waiting_rom: 50,
  reading_proxy: 65,
  closing_proxy: 78,
  setting_proxy: 92,
  waiting_service: 92,
  proxy_skipped: 100,
  completed: 100
}

const phaseLabelKeys: Record<StartTaskPhase, string> = {
  starting: 'cloudPhone.startProgressStarting',
  waiting_device: 'cloudPhone.batchProxyPhaseWaitingDevice',
  waiting_rom: 'cloudPhone.batchProxyPhaseWaitingRom',
  reading_proxy: 'cloudPhone.startProgressReadingProxy',
  closing_proxy: 'cloudPhone.batchProxyPhaseClosing',
  setting_proxy: 'cloudPhone.batchProxyPhaseSetting',
  waiting_service: 'cloudPhone.batchProxyPhaseWaitingService',
  proxy_skipped: 'cloudPhone.startProgressProxySkipped',
  completed: 'cloudPhone.startProgressCompleted'
}

const getDeviceKey = (device: Device) => device.db_id || device.id

const getDeviceName = (device: Device) =>
  device.user_name || device.adi_name || device.db_id || device.id

const getProgressStatus = (task: StartTask): ProgressProps['status'] => {
  if (task.status === 'success') return 'success'
  if (task.status === 'error') return 'exception'
  return undefined
}

const getPhaseText = (task: StartTask) => t(phaseLabelKeys[task.phase])

const getFailureText = (task: StartTask) => {
  if (task.failureKind === 'start') return t('cloudPhone.startProgressStartFailed')
  if (task.failureKind === 'readiness') return t('cloudPhone.startProgressReadinessFailed')
  return t('cloudPhone.startProgressProxyFailed')
}

const updateTaskPhase = (task: StartTask, phase: StartTaskPhase) => {
  task.phase = phase
  task.percentage = Math.max(task.percentage, phasePercentages[phase])
  taskList.value = [...taskList.value]
}

const failTask = (task: StartTask, failureKind: StartFailureKind, error: unknown) => {
  task.status = 'error'
  task.failureKind = failureKind
  task.error = getErrorMessage(error) || t('cloudPhone.operationException')
  taskList.value = [...taskList.value]
}

const loadLocalProxies = async (): Promise<Proxy[]> => {
  try {
    const response = await ipc.invoke<Proxy[]>(PROXY_EVENTS.GET_PROXIES)
    return response.success ? response.data || [] : []
  } catch {
    return []
  }
}

const getProxyRecordLabels = (proxies: Proxy[]) =>
  proxies.map((proxy) => `${proxy.name || proxy.id} (ID: ${proxy.id})`).join('、')

const recoverStartedTask = async (task: StartTask, proxies: Proxy[]) => {
  try {
    const result = await restoreProxyAfterDeviceStart({
      device: task.device,
      proxies,
      parseConfigFailedMessage: t('proxy.parseConfigFailed'),
      onPhase: (phase) => updateTaskPhase(task, phase)
    })

    if (result.status === 'proxy_not_found') {
      failTask(task, 'proxy', t('cloudPhone.proxyCheckRepairProxyNotFound'))
      return
    }
    if (result.status === 'proxy_ambiguous') {
      failTask(
        task,
        'proxy',
        t('cloudPhone.proxyCheckRepairProxyAmbiguous', {
          proxies: getProxyRecordLabels(result.proxies)
        })
      )
      return
    }
    if (result.status === 'config_unavailable') {
      failTask(task, 'proxy', t('cloudPhone.proxyCheckRepairConfigUnavailable'))
      return
    }

    if (result.status === 'restored') {
      await bindProxiesToDevice(
        [result.chain.exitProxy.id, result.chain.transferProxy?.id],
        task.device
      )
    }

    task.status = 'success'
    task.error = undefined
    updateTaskPhase(task, result.status === 'skipped' ? 'proxy_skipped' : 'completed')
  } catch (error) {
    const failureKind: StartFailureKind =
      task.phase === 'waiting_device' || task.phase === 'waiting_rom' ? 'readiness' : 'proxy'
    const failure =
      task.phase === 'reading_proxy' && isRequestTimeoutError(error)
        ? t('cloudPhone.startProgressReadingProxyTimeout')
        : error
    failTask(task, failureKind, failure)
  }
}

const executeStart = async (targetDevices: Device[]) => {
  isProcessing.value = true
  const proxyListPromise = loadLocalProxies()

  try {
    const response = await ipc.invoke<{ startedDevices: Device[]; failedDevices: Device[] }>(
      DATA_EVENTS.DEVICE_STARTED,
      targetDevices.map((device) => toRaw(device))
    )

    if (!response.success || !response.data) {
      taskList.value.forEach((task) =>
        failTask(task, 'start', response.error || t('cloudPhone.startFailed'))
      )
      return
    }

    const startedDeviceMap = new Map(
      response.data.startedDevices.map((device) => [getDeviceKey(device), device])
    )
    const startedTasks: StartTask[] = []

    taskList.value.forEach((task) => {
      const startedDevice = startedDeviceMap.get(task.key)
      if (!startedDevice) {
        failTask(task, 'start', t('cloudPhone.startFailed'))
        return
      }

      task.device = {
        ...task.device,
        ...startedDevice,
        host_ip: startedDevice.host_ip || task.device.host_ip
      }
      startedTasks.push(task)
    })

    const proxies = await proxyListPromise
    await runWithConcurrency(startedTasks, MAX_RECOVERY_CONCURRENCY, (task) =>
      recoverStartedTask(task, proxies)
    )
  } catch (error) {
    taskList.value
      .filter((task) => task.status === 'processing')
      .forEach((task) => failTask(task, 'start', error))
  } finally {
    isProcessing.value = false
    const failed = taskList.value.filter((task) => task.status === 'error').length
    if (failed > 0) {
      ElMessage.warning(
        t('cloudPhone.startProgressFinishedWithIssue', {
          success: taskList.value.length - failed,
          fail: failed
        })
      )
    } else {
      ElMessage.success(t('cloudPhone.startSuccess', { count: taskList.value.length }))
    }
  }
}

const handleClosed = () => {
  if (isProcessing.value) return
  taskList.value = []
}

const init = (targetDevices: Device[]) => {
  if (isProcessing.value || !targetDevices.length) return

  taskList.value = targetDevices.map((device) => ({
    key: getDeviceKey(device),
    device: { ...device },
    status: 'processing',
    phase: 'starting',
    percentage: phasePercentages.starting
  }))
  visible.value = true
  void executeStart(targetDevices)
}

defineExpose({ init })
</script>

<style scoped>
:global(.start-progress-dialog.el-dialog) {
  display: flex;
  max-height: calc(100vh - 40px);
  flex-direction: column;
}

:global(.start-progress-dialog .el-dialog__body) {
  min-height: 0;
  overflow-y: auto;
}

.start-task-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.start-task-item {
  padding: 12px;
  border: 1px solid var(--el-border-color-light);
  border-radius: 6px;
  background: var(--el-fill-color-lighter);
}

.task-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}

.device-name {
  min-width: 0;
  overflow: hidden;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.device-id {
  flex-shrink: 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.task-error {
  margin-top: 8px;
  color: var(--el-color-danger);
  font-size: 12px;
  line-height: 1.5;
  word-break: break-word;
}

:deep(.el-progress-bar__innerText) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
