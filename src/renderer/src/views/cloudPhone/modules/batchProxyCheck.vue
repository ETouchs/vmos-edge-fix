<template>
  <vmos-dialog
    v-model="visible"
    :title="t('cloudPhone.batchProxyCheckTitle')"
    width="760px"
    class="proxy-check-dialog"
    :show-close="!isProcessing"
    @closed="handleClose"
  >
    <div class="proxy-check-container">
      <div class="results-header">
        <div>
          <div class="results-title">{{ t('cloudPhone.batchProxyCheckResultTitle') }}</div>
          <div class="results-subtitle">{{ t('cloudPhone.batchProxyCheckTip') }}</div>
        </div>
        <div class="queue-status">
          <span>{{ t('cloudPhone.proxyCheckRunning') }} {{ taskSummary.processing }}</span>
          <span class="success"
            >{{ t('cloudPhone.proxyCheckPassed') }} {{ taskSummary.passed }}</span
          >
          <span class="error">{{ t('cloudPhone.proxyCheckIssue') }} {{ taskSummary.issue }}</span>
          <span>{{ t('cloudPhone.waiting') }} {{ taskSummary.waiting }}</span>
        </div>
      </div>

      <el-scrollbar max-height="440px">
        <el-collapse v-model="activeNames" class="results-collapse">
          <el-collapse-item
            v-for="(task, index) in taskList"
            :key="task.id"
            :name="task.id"
            :class="getResultClass(task)"
          >
            <template #title>
              <div class="result-item-title">
                <span class="result-index">{{ index + 1 }}.</span>
                <el-icon :class="getStatusIconClass(task)">
                  <component :is="getStatusIcon(task)" />
                </el-icon>
                <span class="device-info">
                  {{ task.meta?.device?.user_name }} - {{ task.meta?.device?.db_id }}
                </span>
                <span :class="['status-text', getResultState(task)]">
                  {{ getStatusText(task) }}
                </span>
              </div>
            </template>

            <div class="result-content">
              <div v-if="task.status === 'processing'" class="phase-message">
                {{ getPhaseText(task) }}
              </div>
              <div v-else-if="task.error" class="error-message">
                {{ getErrorMessage(task.error) }}
              </div>
              <div v-else-if="task.data" class="result-details">
                <div class="check-grid">
                  <div v-for="item in getCheckItems(task)" :key="item.key" class="check-item">
                    <div class="check-item-header">
                      <span>{{ item.label }}</span>
                      <span :class="['check-state', `check-state-${item.state}`]">
                        {{ getCheckStateText(item.state) }}
                      </span>
                    </div>
                    <div v-if="item.value" class="check-value">{{ item.value }}</div>
                    <div v-if="item.message" class="check-message">{{ item.message }}</div>
                  </div>
                </div>
              </div>
              <div v-else class="empty-message">{{ t('cloudPhone.waiting') }}</div>
            </div>
          </el-collapse-item>
        </el-collapse>
      </el-scrollbar>
    </div>

    <template #footer>
      <div class="dialog-footer-content">
        <div class="dialog-actions">
          <el-button :disabled="isProcessing" @click="handleClose">
            {{ t('cloudPhone.close') }}
          </el-button>
          <el-button type="primary" :loading="isProcessing" @click="startCheck">
            {{ t('cloudPhone.proxyCheckRetry') }}
          </el-button>
        </div>
      </div>
    </template>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { CircleCloseFilled, Loading, SuccessFilled } from '@element-plus/icons-vue'
import type { Device, Proxy } from '@shared/ipc/data.types'
import { API_CONFIG, buildApiUrl, getErrorMessage } from '@shared/api'
import { PROXY_EVENTS } from '@shared/ipc/proxy.types'
import { ipc } from '@renderer/core/ipc'
import { RequestQueue, type RequestTask } from '@renderer/utils/requestQueue'
import { useI18n } from 'vue-i18n'
import {
  buildProxySetParamsFromSnapshot,
  getDeviceProxy,
  replaceDeviceProxy,
  resolveLocalProxyChainForSnapshot,
  type DeviceProxySnapshot
} from '../utils/proxyDeviceApi'
import { checkGoogleConnectivity } from '../utils/googleConnectivity'

const { t } = useI18n()

const getProxyRecordLabels = (proxies: Proxy[]) =>
  proxies.map((proxy) => `${proxy.name || proxy.id} (ID: ${proxy.id})`).join('、')

type ProxyCheckPhase =
  | 'checking_proxy'
  | 'checking_google'
  | 'repairing_proxy'
  | 'rechecking_google'
type CheckState = 'pass' | 'fail' | 'skip' | 'unknown'

interface CheckItem {
  key: 'configured' | 'google'
  label: string
  state: CheckState
  value?: string
  message?: string
}

interface ProxyCheckTaskData {
  hasIssue: boolean
  checks: {
    configured: CheckItem
    google: CheckItem
  }
}

const visible = ref(false)
const devices = ref<Device[]>([])
const localProxies = ref<Proxy[]>([])
const taskList = ref<RequestTask[]>([])
const activeNames = ref<number[]>([])
const isProcessing = ref(false)
const queue = new RequestQueue({ concurrency: 5 })

const taskSummary = computed(() => ({
  processing: taskList.value.filter((task) => task.status === 'processing').length,
  passed: taskList.value.filter((task) => task.status === 'success' && !task.data?.hasIssue).length,
  issue: taskList.value.filter(
    (task) =>
      task.status === 'error' ||
      task.status === 'cancelled' ||
      (task.status === 'success' && task.data?.hasIssue)
  ).length,
  waiting: taskList.value.filter((task) => task.status === 'waiting').length
}))

queue.on('change', (list: RequestTask[]) => {
  taskList.value = [...list]
})

queue.on('finish', () => {
  if (!isProcessing.value) return

  const issue = taskSummary.value.issue
  const passed = taskSummary.value.passed
  isProcessing.value = false
  activeNames.value = taskList.value
    .filter(
      (task) =>
        task.status === 'error' ||
        task.status === 'cancelled' ||
        (task.status === 'success' && task.data?.hasIssue)
    )
    .map((task) => task.id)

  if (issue > 0) {
    ElMessage.warning(t('cloudPhone.proxyCheckCompletedWithIssue', { passed, issue }))
  } else {
    ElMessage.success(t('cloudPhone.proxyCheckCompleted', { passed }))
  }
})

const phaseLabels: Record<ProxyCheckPhase, string> = {
  checking_proxy: 'cloudPhone.proxyCheckPhaseProxy',
  checking_google: 'cloudPhone.proxyCheckPhaseGoogle',
  repairing_proxy: 'cloudPhone.proxyCheckPhaseRepair',
  rechecking_google: 'cloudPhone.proxyCheckPhaseRecheckGoogle'
}

const updateTaskPhase = (task: RequestTask, phase: ProxyCheckPhase) => {
  task.phase = phase
  taskList.value = [...queue.getTasks()]
}

const createCheckItem = (
  key: CheckItem['key'],
  label: string,
  state: CheckState,
  value?: string,
  message?: string
): CheckItem => ({ key, label, state, value, message })

const createTaskData = (
  snapshot: DeviceProxySnapshot | undefined,
  googleConnected: boolean | undefined,
  googleError: string | undefined,
  proxyError?: string,
  repairError?: string
): ProxyCheckTaskData => {
  if (!snapshot) {
    return {
      hasIssue: true,
      checks: {
        configured: createCheckItem(
          'configured',
          t('cloudPhone.proxyCheckConfigured'),
          'unknown',
          undefined,
          proxyError
        ),
        google: createCheckItem(
          'google',
          t('cloudPhone.proxyCheckGoogle'),
          'unknown',
          undefined,
          t('cloudPhone.proxyCheckUnavailable')
        )
      }
    }
  }

  const configuredMessage =
    snapshot.healthy === undefined
      ? undefined
      : `${t('cloudPhone.proxyCheckHealth')}: ${snapshot.healthy ? 'true' : 'false'}`
  const googleFailureMessage = [repairError, googleError].filter(Boolean).join('；') || undefined

  return {
    hasIssue: !snapshot.enabled || googleConnected !== true,
    checks: {
      configured: createCheckItem(
        'configured',
        t('cloudPhone.proxyCheckConfigured'),
        snapshot.enabled ? 'pass' : 'fail',
        snapshot.enabled
          ? t('cloudPhone.proxyCheckConfiguredYes')
          : t('cloudPhone.proxyCheckConfiguredNo'),
        configuredMessage
      ),
      google: createCheckItem(
        'google',
        t('cloudPhone.proxyCheckGoogle'),
        !snapshot.enabled ? 'skip' : googleConnected ? 'pass' : 'fail',
        !snapshot.enabled
          ? undefined
          : googleConnected
            ? t('cloudPhone.googleConnectivitySuccess')
            : t('cloudPhone.googleConnectivityFailed'),
        !snapshot.enabled ? t('cloudPhone.proxyCheckSkippedNoProxy') : googleFailureMessage
      )
    }
  }
}

const runDeviceCheck = async (task: RequestTask): Promise<ProxyCheckTaskData> => {
  const device = task.meta.device as Device
  let snapshot: DeviceProxySnapshot | undefined
  let proxyError: string | undefined

  updateTaskPhase(task, 'checking_proxy')
  try {
    snapshot = await getDeviceProxy(device, task.controller.signal)
  } catch (error) {
    proxyError = getErrorMessage(error)
  }

  if (!snapshot) return createTaskData(undefined, undefined, proxyError)

  if (!snapshot.enabled) {
    return createTaskData(snapshot, undefined, undefined)
  }

  updateTaskPhase(task, 'checking_google')
  const googleResult = await checkGoogleConnectivity(device, task.controller.signal)
  if (googleResult.connected) {
    return createTaskData(snapshot, googleResult.connected, googleResult.error)
  }

  const localProxyResolution = resolveLocalProxyChainForSnapshot(snapshot, localProxies.value)
  if (localProxyResolution.status !== 'matched') {
    return createTaskData(
      snapshot,
      googleResult.connected,
      googleResult.error,
      undefined,
      localProxyResolution.status === 'ambiguous'
        ? t('cloudPhone.proxyCheckRepairProxyAmbiguous', {
            proxies: getProxyRecordLabels(localProxyResolution.proxies)
          })
        : t('cloudPhone.proxyCheckRepairProxyNotFound')
    )
  }
  const localProxyChain = localProxyResolution.chain

  const resetParams = buildProxySetParamsFromSnapshot(
    snapshot,
    localProxyChain.exitProxy,
    t('proxy.parseConfigFailed'),
    localProxyChain.transferProxy
  )
  if (!resetParams) {
    return createTaskData(
      snapshot,
      googleResult.connected,
      googleResult.error,
      undefined,
      t('cloudPhone.proxyCheckRepairConfigUnavailable')
    )
  }

  updateTaskPhase(task, 'repairing_proxy')
  try {
    await replaceDeviceProxy(device, resetParams, task.controller.signal, () =>
      updateTaskPhase(task, 'repairing_proxy')
    )

    updateTaskPhase(task, 'rechecking_google')
    const repairedSnapshot = await getDeviceProxy(device, task.controller.signal)
    const repairedGoogleResult = await checkGoogleConnectivity(device, task.controller.signal)
    return createTaskData(
      repairedSnapshot,
      repairedGoogleResult.connected,
      repairedGoogleResult.error
    )
  } catch (error) {
    return createTaskData(
      snapshot,
      false,
      googleResult.error,
      undefined,
      `${t('cloudPhone.proxyCheckRepairFailed')}: ${getErrorMessage(error)}`
    )
  }
}

const loadLocalProxies = async () => {
  try {
    const response = await ipc.invoke<Proxy[]>(PROXY_EVENTS.GET_PROXIES)
    localProxies.value = response.success ? response.data || [] : []
  } catch {
    localProxies.value = []
  }
}

const startCheck = async () => {
  if (isProcessing.value || !devices.value.length) return

  queue.clearAllTasks()
  taskList.value = []
  activeNames.value = []
  isProcessing.value = true
  await loadLocalProxies()

  devices.value.forEach((device) => {
    queue.add({
      url: buildApiUrl(
        device.host_ip || '',
        `${API_CONFIG.PATHS.GET_CLOUD_PHONE_PROXY}/${device.db_id || device.id}`
      ),
      method: 'GET',
      meta: { device },
      timeout: 2 * 60 * 1000,
      executor: (task) => runDeviceCheck(task)
    })
  })
}

const getResultState = (task: RequestTask) => {
  if (task.status === 'processing' || task.status === 'waiting') return task.status
  if (task.status === 'error' || task.status === 'cancelled' || task.data?.hasIssue) return 'error'
  return 'success'
}

const getStatusIcon = (task: RequestTask) => {
  const state = getResultState(task)
  if (state === 'processing' || state === 'waiting') return Loading
  return state === 'success' ? SuccessFilled : CircleCloseFilled
}

const getStatusIconClass = (task: RequestTask) =>
  `status-icon status-icon-${getResultState(task) === 'waiting' ? 'loading' : getResultState(task)}`

const getResultClass = (task: RequestTask) => `result-item result-item-${getResultState(task)}`

const getStatusText = (task: RequestTask) => {
  const state = getResultState(task)
  if (state === 'processing') return getPhaseText(task)
  if (state === 'waiting') return t('cloudPhone.waiting')
  return state === 'success' ? t('cloudPhone.proxyCheckPassed') : t('cloudPhone.proxyCheckIssue')
}

const getPhaseText = (task: RequestTask) => {
  const phase = task.phase as ProxyCheckPhase
  return phaseLabels[phase] ? t(phaseLabels[phase]) : t('cloudPhone.proxyCheckPhaseProxy')
}

const getCheckItems = (task: RequestTask): CheckItem[] => {
  const checks = (task.data as ProxyCheckTaskData | undefined)?.checks
  return checks ? [checks.configured, checks.google] : []
}

const getCheckStateText = (state: CheckState) => {
  switch (state) {
    case 'pass':
      return t('cloudPhone.proxyCheckStatusPass')
    case 'fail':
      return t('cloudPhone.proxyCheckStatusFail')
    case 'skip':
      return t('cloudPhone.proxyCheckStatusSkip')
    default:
      return t('cloudPhone.proxyCheckStatusUnknown')
  }
}

const handleClose = () => {
  if (isProcessing.value) return
  visible.value = false
  queue.clearAllTasks()
  taskList.value = []
  activeNames.value = []
  devices.value = []
  localProxies.value = []
}

const init = (targetDevices: Device[]) => {
  if (isProcessing.value) return
  devices.value = [...targetDevices]
  visible.value = true
  startCheck()
}

defineExpose({ init })
</script>

<style scoped>
:global(.proxy-check-dialog.el-dialog) {
  display: flex;
  max-height: calc(100vh - 32px);
  flex-direction: column;
  overflow: hidden;
}

:global(.proxy-check-dialog .el-dialog__body) {
  min-height: 0;
  overflow-y: auto;
}

.proxy-check-container {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.results-header,
.dialog-footer-content,
.result-item-title,
.check-item-header {
  display: flex;
  align-items: center;
}

.results-header,
.dialog-footer-content {
  justify-content: space-between;
  gap: 12px;
}

.results-title {
  font-size: 16px;
  font-weight: 600;
}

.results-subtitle {
  margin-top: 4px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.queue-status {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.queue-status .success,
.status-text.success,
.check-state-pass {
  color: var(--el-color-success);
}

.queue-status .error,
.status-text.error,
.check-state-fail,
.error-message {
  color: var(--el-color-danger);
}

.results-collapse {
  border: none;
}

.results-collapse :deep(.el-collapse-item) {
  margin-bottom: 8px;
  overflow: hidden;
  border: 1px solid var(--el-border-color);
  border-radius: 4px;
}

.results-collapse :deep(.el-collapse-item__header) {
  height: auto;
  min-height: 38px;
  padding: 8px 12px;
  line-height: 1.5;
  border: none;
  background: transparent;
}

.results-collapse :deep(.el-collapse-item__wrap) {
  border: none;
  background: var(--el-bg-color);
}

.result-item-title {
  flex: 1;
  gap: 8px;
  font-size: 13px;
}

.result-index {
  min-width: 28px;
}

.device-info {
  flex: 1;
}

.status-text {
  margin-left: auto;
  margin-right: 8px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.status-icon-processing {
  color: var(--el-color-primary);
  animation: rotating 2s linear infinite;
}

.status-icon-success {
  color: var(--el-color-success);
}

.status-icon-error {
  color: var(--el-color-danger);
}

.status-icon-loading {
  color: var(--el-text-color-secondary);
}

.result-item-processing,
.result-item-waiting {
  background: var(--el-color-primary-light-9);
}

.result-item-error {
  background: var(--el-color-danger-light-9);
}

.result-content {
  padding: 0 12px 12px;
  font-size: 13px;
}

.phase-message,
.empty-message,
.error-message {
  padding: 10px;
  border-top: 1px solid var(--el-border-color);
}

.phase-message,
.empty-message {
  color: var(--el-text-color-secondary);
}

.check-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  padding-top: 8px;
}

.check-item {
  min-height: 92px;
  padding: 10px;
  border: 1px solid var(--el-border-color-light);
  border-radius: 5px;
  background: var(--el-fill-color-lighter);
}

.check-item-header {
  justify-content: space-between;
  gap: 8px;
  font-weight: 500;
}

.check-state {
  font-size: 12px;
  white-space: nowrap;
}

.check-state-skip,
.check-state-unknown,
.check-value,
.check-message {
  color: var(--el-text-color-secondary);
}

.check-value {
  margin-top: 12px;
  word-break: break-all;
}

.check-message {
  margin-top: 8px;
  font-size: 12px;
  line-height: 1.5;
  word-break: break-word;
}

.dialog-actions {
  display: flex;
  gap: 8px;
  margin-left: auto;
}

@keyframes rotating {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 680px) {
  .results-header {
    align-items: flex-start;
    flex-direction: column;
  }

  .check-grid {
    grid-template-columns: 1fr;
  }
}
</style>
