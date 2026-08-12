<template>
  <VmosDialog
    v-model="visible"
    class="batch-proxy-dialog"
    :title="dialogTitle"
    width="700px"
    :show-close="!isProcessing && !checking"
    @closed="handleClose"
  >
    <template #header>
      <span>{{ baseDialogTitle }}</span>
      <template v-if="isSetMode && !proxyEngineVisible">
        <span>：</span>
        <span class="proxy-engine-title-mode">{{ defaultProxyEngineTitle }}</span>
      </template>
    </template>
    <section v-if="showExecutionResult" class="results-container">
      <div class="results-header">
        <div>
          <div class="results-title">{{ resultTitle }}</div>
          <div class="results-subtitle">{{ t('cloudPhone.batchProxyResultTip') }}</div>
        </div>
        <div class="queue-status">
          <span>{{ t('cloudPhone.executing') }} {{ taskSummary.processing }}</span>
          <span class="success"
            >{{ t('cloudPhone.executeSuccess') }} {{ taskSummary.success }}</span
          >
          <span class="error">{{ t('cloudPhone.executeFailed') }} {{ taskSummary.error }}</span>
          <span>{{ t('cloudPhone.waiting') }} {{ taskSummary.waiting }}</span>
        </div>
      </div>

      <el-scrollbar max-height="360px">
        <el-collapse v-model="activeNames">
          <el-collapse-item
            v-for="(task, index) in taskList"
            :key="task.id"
            :name="task.id"
            :class="`result-item result-${task.status}`"
          >
            <template #title>
              <span class="result-index">{{ index + 1 }}.</span>
              <span class="device-info">
                {{ task.meta?.device?.user_name }} - {{ task.meta?.device?.db_id }}
              </span>
              <el-tag
                size="small"
                :type="
                  task.status === 'success'
                    ? 'success'
                    : task.status === 'error' || task.status === 'cancelled'
                      ? 'danger'
                      : 'info'
                "
              >
                {{ getStatusText(task) }}
              </el-tag>
            </template>
            <pre v-if="task.error" class="result-message error-message">{{
              getErrorMessage(task.error)
            }}</pre>
            <pre v-else class="result-message">{{
              task.data?.message || t('cloudPhone.noOutput')
            }}</pre>
          </el-collapse-item>
        </el-collapse>
      </el-scrollbar>
    </section>

    <el-form
      v-else-if="isSetMode"
      :model="proxyForm"
      label-position="top"
      class="proxy-form"
      @submit.prevent
    >
      <div class="assign-mode-bar">
        <el-radio-group
          v-model="assignMode"
          size="small"
          :disabled="isFormReadonly"
          @change="handleAssignModeChange"
        >
          <el-radio-button value="uniform">{{
            t('cloudPhone.batchProxyAssignUniform')
          }}</el-radio-button>
          <el-radio-button value="one-to-one">{{
            t('cloudPhone.batchProxyAssignOneToOne')
          }}</el-radio-button>
        </el-radio-group>
        <span>{{ t('cloudPhone.batchProxyDeviceCount', { count: devices.length }) }}</span>
      </div>

      <el-form-item v-if="proxyEngineVisible">
        <template #label>
          <span class="field-label">
            {{ t('cloudPhone.engineType') }}
            <el-tooltip placement="top" popper-class="proxy-engine-tip-popper">
              <template #content>
                <div class="proxy-engine-tip">
                  <div>
                    <strong>{{ t('cloudPhone.engineStandard') }}</strong
                    >：{{ t('cloudPhone.engineStandardDesc') }}
                  </div>
                  <div>
                    <strong>{{ t('cloudPhone.engineEnhanced') }}</strong
                    >：{{ t('cloudPhone.engineEnhancedDesc') }}
                  </div>
                </div>
              </template>
              <el-icon class="tip-icon"><QuestionFilled /></el-icon>
            </el-tooltip>
          </span>
        </template>
        <el-radio-group v-model="proxyForm.engineType" :disabled="isFormReadonly">
          <el-radio :value="0">{{ t('cloudPhone.engineStandard') }}</el-radio>
          <el-radio :value="1">{{ t('cloudPhone.engineEnhanced') }}</el-radio>
        </el-radio-group>
      </el-form-item>

      <template v-if="isOneToOne">
        <el-table :data="devices" row-key="db_id" max-height="300" size="small">
          <el-table-column
            prop="user_name"
            :label="t('cloudPhone.batchProxyDeviceName')"
            min-width="150"
          />
          <el-table-column :label="t('cloudPhone.batchProxySelectProxy')" min-width="260">
            <template #default="{ row }">
              <ProxyCascader
                :model-value="deviceProxyMap[row.db_id || '']"
                :groups="proxyGroups"
                :proxies="proxyList"
                :disabled="isFormReadonly"
                :placeholder="t('cloudPhone.batchProxySelectProxy')"
                show-usage
                @update:model-value="(value) => updateDeviceProxy(row.db_id || '', value)"
                @usage-detail="handleUsageDetail"
              />
            </template>
          </el-table-column>
          <el-table-column :label="t('common.action')" width="90" align="center">
            <template #default="{ row }">
              <el-button
                link
                type="primary"
                :loading="checkingDevices.has(row.db_id || '')"
                :disabled="isFormReadonly || !deviceProxyMap[row.db_id || '']"
                @click="handleCheckDeviceProxy(row)"
              >
                {{ t('cloudPhone.proxyTest') }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </template>

      <div v-else class="proxy-source-card">
        <div class="proxy-source-header">
          <el-radio-group
            v-model="proxyMode"
            size="small"
            :disabled="isFormReadonly"
            @change="handleProxyModeChange"
          >
            <el-radio-button value="select">{{ t('cloudPhone.proxyModeSelect') }}</el-radio-button>
            <el-radio-button value="custom">{{ t('cloudPhone.proxyModeCustom') }}</el-radio-button>
          </el-radio-group>
          <el-link
            v-if="proxyMode === 'select' && !isFormReadonly"
            type="primary"
            :underline="false"
            @click="handleProxyLinkClick"
          >
            {{ t('cloudPhone.goToProxyManagement') }}
          </el-link>
        </div>

        <template v-if="proxyMode === 'select'">
          <el-form-item>
            <ProxyCascader
              v-model="proxyForm.id"
              :groups="proxyGroups"
              :proxies="proxyList"
              :disabled="isFormReadonly"
              :placeholder="t('cloudPhone.selectProxyPlaceholder')"
              show-usage
              @change="testResult = null"
              @usage-detail="handleUsageDetail"
            />
          </el-form-item>

          <div v-if="selectedProxy" class="exit-info-card">
            <strong class="exit-info-title">{{ t('cloudPhone.exitInfo') }}</strong>
            <div class="exit-info-grid">
              <span>{{ t('proxy.ip') }}：{{ selectedProxy.ip || '-' }}</span>
              <span>{{ t('cloudPhone.regionLabel') }}{{ selectedProxy.country || '-' }}</span>
              <span>{{ t('cloudPhone.timezoneLabel') }}{{ selectedProxy.timezone || '-' }}</span>
              <span>{{ t('cloudPhone.locLabel') }}{{ selectedProxy.loc || '-' }}</span>
            </div>
          </div>
        </template>

        <template v-else>
          <el-form-item :label="t('cloudPhone.customProxyName')">
            <el-input
              v-model="customProxyName"
              :placeholder="t('cloudPhone.customProxyNamePlaceholder')"
            />
          </el-form-item>
          <el-form-item :label="t('cloudPhone.customProxyLink')" required>
            <el-input
              v-model="customProxyRawLink"
              type="textarea"
              :rows="3"
              :disabled="isFormReadonly"
              :placeholder="t('proxy.parsePlaceholder')"
              @input="handleCustomProxyInput"
            />
          </el-form-item>
          <el-alert
            v-if="customParseError"
            :title="t('cloudPhone.parseFailed')"
            type="error"
            :closable="false"
          />
          <div v-else-if="parsedCustomProxy" class="parsed-proxy">
            {{ parsedCustomProxy.protocol }}://{{ parsedCustomProxy.host }}:{{
              parsedCustomProxy.port
            }}
          </div>
          <div v-if="customProxyInfo" class="exit-info-card">
            <strong class="exit-info-title">{{ t('cloudPhone.exitInfo') }}</strong>
            <div class="exit-info-grid">
              <span>{{ t('proxy.ip') }}：{{ customProxyInfo.ip || '-' }}</span>
              <span>{{ t('cloudPhone.regionLabel') }}{{ customProxyInfo.country || '-' }}</span>
              <span>{{ t('cloudPhone.timezoneLabel') }}{{ customProxyInfo.timezone || '-' }}</span>
              <span>{{ t('cloudPhone.locLabel') }}{{ customProxyInfo.loc || '-' }}</span>
            </div>
          </div>
        </template>
      </div>

      <div class="settings-card">
        <div class="switch-row">
          <span class="field-label">
            {{ t('cloudPhone.proxyDns') }}
            <el-tooltip :content="t('cloudPhone.proxyDnsTip')" placement="top">
              <el-icon class="tip-icon"><QuestionFilled /></el-icon>
            </el-tooltip>
          </span>
          <el-switch v-model="proxyForm.dnsOverProxyDisabled" :disabled="isFormReadonly" />
        </div>
        <div class="switch-row">
          <span>{{ t('cloudPhone.enableUdp') }}</span>
          <el-switch v-model="proxyForm.udpDisabled" :disabled="isFormReadonly" />
        </div>
        <div class="switch-row">
          <span>{{ t('cloudPhone.transferAgent') }}</span>
          <el-switch
            v-model="proxyForm.isTransferAgent"
            :disabled="isFormReadonly"
            @change="
              (value) => {
                if (!value) proxyForm.transferAgentId = ''
              }
            "
          />
        </div>
        <ProxyCascader
          v-if="proxyForm.isTransferAgent"
          v-model="proxyForm.transferAgentId"
          :groups="proxyGroups"
          :proxies="proxyList"
          :disabled="isFormReadonly"
          :placeholder="t('cloudPhone.selectTransferAgent')"
        />
      </div>

      <div class="ip-simulator-card">
        <div class="switch-row">
          <span class="field-label">
            {{ t('cloudPhone.ipSimulator') }}
            <el-tooltip
              :content="
                hasCountryInfo
                  ? t('cloudPhone.ipSimulatorTip')
                  : t('cloudPhone.proxyCountryRequired')
              "
              placement="top"
            >
              <el-icon class="tip-icon"><QuestionFilled /></el-icon>
            </el-tooltip>
          </span>
          <el-switch
            :model-value="proxyForm.ipSimulatorDisabled"
            :disabled="isFormReadonly"
            @update:model-value="handleIpSimulatorChange"
          />
        </div>
        <div
          v-if="proxyForm.ipSimulatorDisabled && hasCountryInfo"
          class="switch-row ip-restart-row"
        >
          <span class="field-label">
            {{ t('cloudPhone.batchProxyIsStart') }}
            <el-tooltip :content="t('cloudPhone.batchProxyIsStartTip')" placement="top">
              <el-icon class="tip-icon"><QuestionFilled /></el-icon>
            </el-tooltip>
          </span>
          <el-switch v-model="isRestart" :disabled="isFormReadonly" />
        </div>
        <div v-if="proxyForm.ipSimulatorDisabled" class="ip-simulator-hint">
          {{ t('cloudPhone.ipSimulatorTip') }}
        </div>
      </div>

      <el-alert
        :title="
          isOneToOne
            ? t('cloudPhone.batchProxyOneToOneTip', { count: devices.length })
            : t('cloudPhone.batchProxyTip', { count: devices.length })
        "
        type="info"
        show-icon
        :closable="false"
      />

      <div v-if="testResult" :class="['test-result', testResult.success ? 'success' : 'error']">
        {{
          testResult.success
            ? t('cloudPhone.testPassed')
            : `${t('cloudPhone.testFailed')} ${testResult.error || ''}`
        }}
      </div>
    </el-form>

    <div v-else class="close-confirm">
      {{ t('cloudPhone.batchCloseProxyConfirm', { count: devices.length }) }}
    </div>

    <template #footer>
      <div class="dialog-footer">
        <div>
          <template v-if="isSetMode && !showExecutionResult && !isOneToOne">
            <span class="check-strategy-label">{{ t('cloudPhone.checkStrategy') }}</span>
            <el-select
              v-model="checkStrategy"
              size="small"
              :disabled="isFormReadonly"
              style="width: 150px; margin-right: 8px"
              @change="handleCheckStrategyChange"
            >
              <el-option
                v-for="item in ProxyCheckStrategyList"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
            <el-button
              size="small"
              plain
              type="primary"
              :loading="checking"
              :disabled="isFormReadonly"
              @click="handleCheckProxy"
            >
              <el-icon class="el-icon--left"><Connection /></el-icon>
              {{ t('cloudPhone.proxyTest') }}
            </el-button>
          </template>
        </div>
        <div>
          <el-button :disabled="isProcessing || checking" @click="visible = false">
            {{ isExecuted ? t('cloudPhone.close') : t('common.cancel') }}
          </el-button>
          <el-button
            v-if="!isExecuted"
            type="primary"
            :loading="isProcessing"
            :disabled="checking"
            @click="handleSubmit"
          >
            {{ t('common.confirm') }}
          </el-button>
          <el-button v-else type="primary" :disabled="isProcessing" @click="handleReset">
            {{ t('cloudPhone.reExecute') }}
          </el-button>
        </div>
      </div>
    </template>
  </VmosDialog>
  <ProxyUsageDialog ref="usageDialogRef" />
</template>

<script setup lang="ts">
import { computed, ref, toRaw } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Connection, QuestionFilled } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { ipc } from '@renderer/core/ipc'
import { RequestQueue, type RequestTask } from '@renderer/utils/requestQueue'
import { ProxyCheckStrategyList } from '@renderer/utils/constant'
import { request, buildApiUrl, API_CONFIG, getErrorMessage } from '@shared/api'
import { PROXY_EVENTS } from '@shared/ipc/proxy.types'
import { CONFIG_EVENTS } from '@shared/ipc/config.types'
import {
  CONFIG_KEYS,
  DEFAULT_PROXY_ENGINE_TYPE,
  DEFAULT_PROXY_ENGINE_VISIBLE,
  parseProxyEngineType,
  parseProxyEngineVisible,
  type ProxyEngineType
} from '@shared/constant'
import { DATA_EVENTS, type Device, type Group, type Proxy } from '@shared/ipc/data.types'
import ProxyCascader from '@renderer/components/proxyCascader/index.vue'
import ProxyUsageDialog from '@renderer/views/proxy/components/ProxyUsageDialog.vue'
import {
  buildCustomProxyPayload,
  buildProxyPayload,
  createDefaultProxyForm,
  parseCustomProxy,
  resolveProxyEngineType,
  toProxyCheckPayload,
  type ParsedProxy
} from '../utils/proxyPayload'
import {
  applyDeviceProxy,
  type ProxyOperationPhase
} from '../utils/proxyDeviceApi'
import { checkGoogleConnectivity } from '../utils/googleConnectivity'
import {
  applyDeviceSimulationProfile,
  hasProxyCountry,
  summarizeMissingProxyCountries,
  type ProxySimulationProfile
} from '../utils/proxySimulation'

type Mode = 'set' | 'close'
type AssignMode = 'uniform' | 'one-to-one'
type ProxyMode = 'select' | 'custom'
type BatchProxyPhase = ProxyOperationPhase | 'checking_google'

const { t } = useI18n()
const router = useRouter()
const visible = ref(false)
const mode = ref<Mode>('set')
const devices = ref<Device[]>([])
const proxyList = ref<Proxy[]>([])
const usageDialogRef = ref<InstanceType<typeof ProxyUsageDialog>>()
const proxyGroups = ref<Group[]>([])
const proxyForm = ref(createDefaultProxyForm())
const proxyEngineVisible = ref(DEFAULT_PROXY_ENGINE_VISIBLE)
const defaultProxyEngineType = ref<ProxyEngineType>(DEFAULT_PROXY_ENGINE_TYPE)
const checkStrategy = ref('default')
const testResult = ref<{ success: boolean; data?: any; error?: string } | null>(null)
const checking = ref(false)
const isProcessing = ref(false)
const isExecuted = ref(false)
const isRestart = ref(false)
const taskList = ref<RequestTask[]>([])
const activeNames = ref<number[]>([])
const assignMode = ref<AssignMode>('uniform')
const proxyMode = ref<ProxyMode>('select')
const deviceProxyMap = ref<Record<string, string>>({})
const checkingDevices = ref(new Set<string>())
const customProxyName = ref('')
const customProxyRawLink = ref('')
const parsedCustomProxy = ref<ParsedProxy | null>(null)
const customParseError = ref(false)
const customProxyInfo = ref<Record<string, any> | null>(null)
let customParseTimer: ReturnType<typeof setTimeout> | undefined
let customProxySavePromise: Promise<string | undefined> | undefined

const queue = new RequestQueue({ concurrency: 5 })
const isSetMode = computed(() => mode.value === 'set')
const isOneToOne = computed(() => assignMode.value === 'one-to-one')
const showExecutionResult = computed(() => isExecuted.value || taskList.value.length > 0)
const isFormReadonly = computed(() => isProcessing.value || isExecuted.value)
const selectedProxy = computed(() => proxyList.value.find((item) => item.id === proxyForm.value.id))
const handleUsageDetail = (proxy: Proxy) => {
  usageDialogRef.value?.init(proxy)
}
const hasCountryInfo = computed(() => {
  if (isOneToOne.value) {
    const proxyIds = devices.value.map((device) => deviceProxyMap.value[device.db_id || ''])
    if (proxyIds.some((proxyId) => !proxyId)) return false
    return summarizeMissingProxyCountries(proxyIds, proxyList.value).deviceCount === 0
  }
  if (proxyMode.value === 'custom') return hasProxyCountry(customProxyInfo.value)
  return hasProxyCountry(selectedProxy.value)
})
const handleIpSimulatorChange = (value: boolean) => {
  if (value && !hasCountryInfo.value) {
    ElMessage.warning(t('cloudPhone.proxyCountryRequired'))
    return
  }
  proxyForm.value.ipSimulatorDisabled = value
  if (!value) isRestart.value = false
}
const baseDialogTitle = computed(() =>
  isSetMode.value ? t('cloudPhone.batchSetProxyTitle') : t('cloudPhone.batchCloseProxyTitle')
)
const defaultProxyEngineTitle = computed(() =>
  defaultProxyEngineType.value === 1
    ? t('settings.proxyEngineEnhanced')
    : t('settings.proxyEngineStandard')
)
const dialogTitle = computed(() =>
  isSetMode.value && !proxyEngineVisible.value
    ? `${baseDialogTitle.value}：${defaultProxyEngineTitle.value}`
    : baseDialogTitle.value
)
const resultTitle = computed(() =>
  isSetMode.value
    ? t('cloudPhone.batchSetProxyResultTitle')
    : t('cloudPhone.batchCloseProxyResultTitle')
)
const taskSummary = computed(() => ({
  processing: taskList.value.filter((task) => task.status === 'processing').length,
  success: taskList.value.filter((task) => task.status === 'success').length,
  error: taskList.value.filter((task) => ['error', 'cancelled'].includes(task.status)).length,
  waiting: taskList.value.filter((task) => task.status === 'waiting').length
}))

queue.on('change', (list: RequestTask[]) => {
  taskList.value = [...list]
})

queue.on('finish', () => {
  if (!isProcessing.value) return
  const success = taskSummary.value.success
  const fail = taskSummary.value.error
  if (fail > 0) {
    ElMessage.warning(t('cloudPhone.executeCompleted', { success, fail }))
    activeNames.value = taskList.value
      .filter((task) => ['error', 'cancelled'].includes(task.status))
      .map((task) => task.id)
  } else {
    ElMessage.success(
      isSetMode.value
        ? t('cloudPhone.batchSetProxyCompleted', { success })
        : t('cloudPhone.batchCloseProxyCompleted', { success })
    )
  }
  isProcessing.value = false
})

const phaseLabelKeys: Record<BatchProxyPhase, string> = {
  closing_proxy: 'cloudPhone.batchProxyPhaseClosing',
  setting_proxy: 'cloudPhone.batchProxyPhaseSetting',
  restarting: 'cloudPhone.batchProxyPhaseRestarting',
  waiting_device: 'cloudPhone.batchProxyPhaseWaitingDevice',
  waiting_rom: 'cloudPhone.batchProxyPhaseWaitingRom',
  waiting_service: 'cloudPhone.batchProxyPhaseWaitingService',
  applying_device_profile: 'cloudPhone.proxyPhaseApplyingDeviceProfile',
  checking_google: 'cloudPhone.batchProxyPhaseCheckingGoogle'
}

const updateTaskPhase = (
  task: RequestTask,
  phase: BatchProxyPhase,
  phaseMessage?: string
) => {
  task.phase = phase
  task.phaseMessage = phaseMessage
  taskList.value = [...queue.getTasks()]
}

const getStatusText = (task: RequestTask) => {
  if (task.status === 'success') return t('cloudPhone.batchProxyPhaseSuccess')
  if (task.status === 'error' || task.status === 'cancelled')
    return t('cloudPhone.executeFailed')
  if (task.status === 'processing' && task.phase && task.phase in phaseLabelKeys) {
    return t(phaseLabelKeys[task.phase as BatchProxyPhase])
  }
  if (task.status === 'processing') return t('cloudPhone.executing')
  return t('cloudPhone.waiting')
}

const resetFormState = () => {
  proxyForm.value = createDefaultProxyForm(defaultProxyEngineType.value)
  testResult.value = null
  isRestart.value = false
  assignMode.value = 'uniform'
  proxyMode.value = 'select'
  deviceProxyMap.value = {}
  checkingDevices.value = new Set()
  customProxyName.value = ''
  customProxyRawLink.value = ''
  parsedCustomProxy.value = null
  customParseError.value = false
  customProxyInfo.value = null
  customProxySavePromise = undefined
}

const resetExecutionState = () => {
  queue.clearAllTasks()
  isExecuted.value = false
  isProcessing.value = false
  activeNames.value = []
}

const handleClose = () => {
  if (customParseTimer) clearTimeout(customParseTimer)
  resetExecutionState()
  resetFormState()
  checking.value = false
  devices.value = []
  proxyList.value = []
  visible.value = false
}

const handleReset = () => {
  if (isProcessing.value) return
  resetExecutionState()
  testResult.value = null
}

const handleAssignModeChange = () => {
  proxyForm.value = createDefaultProxyForm(defaultProxyEngineType.value)
  proxyForm.value.ipSimulatorDisabled = false
  isRestart.value = false
  deviceProxyMap.value = {}
  testResult.value = null
}

const handleProxyModeChange = () => {
  proxyForm.value.ipSimulatorDisabled = false
  isRestart.value = false
  testResult.value = null
  customProxyInfo.value = null
}

const handleProxyLinkClick = () => {
  visible.value = false
  router.push('/proxy')
}

const updateDeviceProxy = (dbId: string, proxyId: string) => {
  deviceProxyMap.value = { ...deviceProxyMap.value, [dbId]: proxyId }
}

const handleCustomProxyInput = () => {
  if (customParseTimer) clearTimeout(customParseTimer)
  customParseTimer = setTimeout(() => {
    const value = customProxyRawLink.value.trim()
    if (!value) {
      parsedCustomProxy.value = null
      customParseError.value = false
      return
    }
    try {
      parsedCustomProxy.value = parseCustomProxy(value)
      customParseError.value = false
    } catch {
      parsedCustomProxy.value = null
      customParseError.value = true
    }
    testResult.value = null
    customProxyInfo.value = null
  }, 300)
}

const buildCheckPayload = () => {
  const proxies: any[] = []
  if (proxyForm.value.isTransferAgent && proxyForm.value.transferAgentId) {
    const transferAgent = proxyList.value.find(
      (item) => item.id === proxyForm.value.transferAgentId
    )
    if (transferAgent) proxies.push(toProxyCheckPayload(transferAgent))
  }

  if (proxyMode.value === 'custom') {
    if (!parsedCustomProxy.value) throw new Error(t('cloudPhone.parseFailed'))
    proxies.push(toProxyCheckPayload(parsedCustomProxy.value as any))
  } else {
    if (!selectedProxy.value) throw new Error(t('cloudPhone.fillRequiredFields'))
    proxies.push(toProxyCheckPayload(selectedProxy.value))
  }
  return proxies.length > 1 ? proxies : proxies[0]
}

const updateProxyExitInfo = async (proxy: Proxy, data: any) => {
  const rawProxy = toRaw(proxy)
  const updates = {
    ip: data?.ip || rawProxy.ip,
    country: data?.country || rawProxy.country,
    timezone: data?.timezone || rawProxy.timezone,
    loc: data?.loc || rawProxy.loc,
    lastCheckStatus: 'success' as const
  }
  const res: any = await ipc.invoke(PROXY_EVENTS.UPDATE_PROXY, {
    id: rawProxy.id,
    isCheck: false,
    updates
  })
  if (res.success) {
    proxyList.value = proxyList.value.map((item) =>
      item.id === rawProxy.id ? { ...item, ...updates } : item
    )
  }
}

const handleCheckProxy = async () => {
  if (checking.value || isProcessing.value) return
  try {
    checking.value = true
    testResult.value = null
    const res: any = await ipc.invoke(PROXY_EVENTS.CHECK_PROXY, buildCheckPayload())
    if (!res.success) {
      testResult.value = {
        success: false,
        error: res.error || t('cloudPhone.testProxyFailed')
      }
      return
    }

    const data = res?.data?.data || {}
    testResult.value = { success: true, data }
    if (proxyMode.value === 'custom') {
      customProxyInfo.value = data
      return
    }

    const proxy = selectedProxy.value
    if (!proxy) return
    const changed =
      (data.ip && data.ip !== proxy.ip) ||
      (data.country && data.country !== proxy.country) ||
      (data.timezone && data.timezone !== proxy.timezone) ||
      (data.loc && data.loc !== proxy.loc)
    if (changed) {
      ElMessageBox.confirm(t('cloudPhone.proxyExitInfoChanged'), t('common.tips'), {
        type: 'warning'
      }).then(async () => {
        await updateProxyExitInfo(proxy, data)
        ElMessage.success(t('cloudPhone.updateProxyExitInfoSuccess'))
      })
    }
  } catch (error) {
    testResult.value = { success: false, error: getErrorMessage(error) }
  } finally {
    checking.value = false
  }
}

const handleCheckDeviceProxy = async (device: Device) => {
  const dbId = device.db_id || ''
  if (!dbId || checkingDevices.value.has(dbId)) return
  const proxy = proxyList.value.find((item) => item.id === deviceProxyMap.value[dbId])
  if (!proxy) return

  checkingDevices.value = new Set(checkingDevices.value).add(dbId)
  try {
    const res: any = await ipc.invoke(PROXY_EVENTS.CHECK_PROXY, toProxyCheckPayload(proxy))
    if (!res.success) throw new Error(res.error || t('cloudPhone.testProxyFailed'))
    await updateProxyExitInfo(proxy, res?.data?.data || {})
    ElMessage.success(t('cloudPhone.testPassed'))
  } catch (error) {
    ElMessage.error(getErrorMessage(error) || t('cloudPhone.testProxyFailed'))
  } finally {
    const next = new Set(checkingDevices.value)
    next.delete(dbId)
    checkingDevices.value = next
  }
}

const validateSetForm = () => {
  if (isOneToOne.value) {
    if (devices.value.some((device) => !deviceProxyMap.value[device.db_id || ''])) {
      throw new Error(t('cloudPhone.batchProxyNotAllAssigned'))
    }
  } else if (proxyMode.value === 'custom') {
    if (!parsedCustomProxy.value) throw new Error(t('cloudPhone.parseFailed'))
  } else if (!proxyForm.value.id) {
    throw new Error(t('cloudPhone.selectProxyPlaceholder'))
  }

  if (proxyForm.value.isTransferAgent && !proxyForm.value.transferAgentId) {
    throw new Error(t('cloudPhone.selectTransferAgent'))
  }

  if (!proxyForm.value.ipSimulatorDisabled) return

  if (isOneToOne.value) {
    const proxyIds = devices.value.map((device) => deviceProxyMap.value[device.db_id || ''])
    const missing = summarizeMissingProxyCountries(proxyIds, proxyList.value)
    if (missing.deviceCount > 0) {
      throw new Error(
        t('cloudPhone.batchProxyCountryRequired', {
          proxyCount: missing.proxyCount,
          deviceCount: missing.deviceCount
        })
      )
    }
    return
  }

  const hasCountry =
    proxyMode.value === 'custom'
      ? hasProxyCountry(customProxyInfo.value)
      : hasProxyCountry(selectedProxy.value)
  if (!hasCountry) {
    throw new Error(
      t('cloudPhone.batchProxyCountryRequired', {
        proxyCount: 1,
        deviceCount: devices.value.length
      })
    )
  }
}

const enqueueSetProxyTasks = () => {
  const formSnapshot = {
    ...proxyForm.value,
    engineType: resolveProxyEngineType(
      proxyEngineVisible.value,
      proxyForm.value.engineType,
      defaultProxyEngineType.value
    )
  }
  const proxySnapshot = [...proxyList.value]
  const proxyMapSnapshot = { ...deviceProxyMap.value }
  const parsedSnapshot = parsedCustomProxy.value ? { ...parsedCustomProxy.value } : null
  const customInfoSnapshot = customProxyInfo.value ? { ...customProxyInfo.value } : null
  const customProxyIdPromise = customProxySavePromise
  const useCustomProxy = !isOneToOne.value && proxyMode.value === 'custom'
  const restartSnapshot = formSnapshot.ipSimulatorDisabled ? isRestart.value : false

  devices.value.forEach((device) => {
    queue.add({
      url: buildApiUrl(device.host_ip || '', `${API_CONFIG.PATHS.SET_PROXY}/${device.db_id || ''}`),
      method: 'POST',
      timeout: 2 * 60 * 1000,
      meta: { device },
      executor: async (task) => {
        const deviceForm = isOneToOne.value
          ? { ...formSnapshot, id: proxyMapSnapshot[device.db_id || ''] }
          : formSnapshot
        const params =
          useCustomProxy && parsedSnapshot
            ? buildCustomProxyPayload(
                parsedSnapshot,
                deviceForm,
                customInfoSnapshot,
                proxySnapshot,
                t('proxy.parseConfigFailed'),
                false
              )
            : buildProxyPayload(deviceForm, proxySnapshot, t('proxy.parseConfigFailed'), false)

        const simulationProfile =
          params.extraData?.enabled === true
            ? (params.extraData as ProxySimulationProfile)
            : undefined

        await applyDeviceProxy({
          device: task.meta.device,
          params,
          restartRequired: restartSnapshot,
          signal: task.controller.signal,
          onPhase: (phase) => updateTaskPhase(task, phase),
          beforeRestart: simulationProfile
            ? async () => {
                updateTaskPhase(task, 'applying_device_profile')
                await applyDeviceSimulationProfile(task.meta.device, simulationProfile, {
                  applyGps: false,
                  signal: task.controller.signal
                })
              }
            : undefined,
          restart: async () => {
            const restartRes = await ipc.invoke<{
              restartedDevices: Device[]
              failedDevices: Device[]
            }>(DATA_EVENTS.DEVICE_RESTARTED, [toRaw(task.meta.device)])

            if (
              !restartRes.success ||
              !restartRes.data?.restartedDevices?.length ||
              restartRes.data.failedDevices.length
            ) {
              throw new Error(getErrorMessage(restartRes.error) || t('cloudPhone.restartFailed'))
            }

            return (
              restartRes.data.restartedDevices.find(
                (item) => item.db_id === task.meta.device.db_id
              ) || restartRes.data.restartedDevices[0]
            )
          }
        })

        if (!useCustomProxy && deviceForm.id) {
          try {
            const bindingRes = await ipc.invoke(PROXY_EVENTS.BIND_DEVICE, {
              proxyId: deviceForm.id,
              device: toRaw(task.meta.device)
            })
            if (!bindingRes.success)
              console.warn('[BatchProxy] Failed to record proxy binding', bindingRes.error)
          } catch (error) {
            console.warn('[BatchProxy] Failed to record proxy binding', error)
          }
        } else if (useCustomProxy && customProxyIdPromise) {
          void customProxyIdPromise.then((proxyId) => {
            if (proxyId) {
              void ipc.invoke(PROXY_EVENTS.BIND_DEVICE, {
                proxyId,
                device: toRaw(task.meta.device)
              })
            }
          })
        }

        if (restartSnapshot && simulationProfile) {
          updateTaskPhase(task, 'applying_device_profile')
          await applyDeviceSimulationProfile(task.meta.device, simulationProfile, {
            applyLocale: false,
            applyGps: true,
            signal: task.controller.signal
          })
        }

        updateTaskPhase(task, 'checking_google')
        const googleResult = await checkGoogleConnectivity(
          task.meta.device,
          task.controller.signal
        )
        return {
          message: googleResult.connected
            ? `${t('cloudPhone.proxySetSuccess')}；${t('cloudPhone.googleConnectivitySuccess')}`
            : `${t('cloudPhone.proxySetSuccess')}；${t('cloudPhone.googleConnectivityFailed')}${googleResult.error ? `：${googleResult.error}` : ''}`,
          googleConnectivity: googleResult.connected
        }
      }
    })
  })
}

const enqueueCloseProxyTasks = () => {
  devices.value.forEach((device) => {
    queue.add({
      url: buildApiUrl(
        device.host_ip || '',
        `${API_CONFIG.PATHS.CLOSE_PROXY}/${device.db_id || ''}`
      ),
      method: 'GET',
      meta: { device },
      executor: async (task) => {
        updateTaskPhase(task, 'closing_proxy')
        await request.get(task.url, undefined, { signal: task.controller.signal })
        try {
          const unbindRes = await ipc.invoke(PROXY_EVENTS.UNBIND_DEVICE, {
            device: toRaw(task.meta.device),
            status: 'closed'
          })
          if (!unbindRes.success)
            console.warn('[BatchProxy] Failed to record proxy close', unbindRes.error)
        } catch (error) {
          console.warn('[BatchProxy] Failed to record proxy close', error)
        }
        return { message: t('cloudPhone.proxyCloseSuccess') }
      }
    })
  })
}

const saveCustomProxy = async (): Promise<string | undefined> => {
  if (!parsedCustomProxy.value) return undefined
  const parsed = parsedCustomProxy.value
  try {
    const res = await ipc.invoke<Proxy>(PROXY_EVENTS.ADD_PROXY, {
      name: customProxyName.value || `${parsed.protocol}-${parsed.host}-${parsed.port}`,
      protocol: parsed.protocol,
      host: parsed.host,
      port: parsed.port,
      username: parsed.username,
      password: parsed.password,
      rawLink: parsed.rawLink
    })
    if (res.success && res.data?.id) return res.data.id
  } catch {
    // Keep the remote proxy setting independent from local-library persistence.
  }
  ElMessage.warning(t('cloudPhone.proxySavedButFailed'))
  return undefined
}

const handleSubmit = () => {
  if (checking.value || isProcessing.value) return
  try {
    if (isSetMode.value) validateSetForm()
  } catch (error) {
    ElMessage.warning(getErrorMessage(error))
    return
  }

  resetExecutionState()
  isExecuted.value = true
  isProcessing.value = true
  if (isSetMode.value) {
    customProxySavePromise =
      !isOneToOne.value && proxyMode.value === 'custom' ? saveCustomProxy() : undefined
    enqueueSetProxyTasks()
  } else {
    enqueueCloseProxyTasks()
  }
}

const loadSetModeResources = async () => {
  const [proxyRes, groupRes, configRes, engineVisibleRes, defaultEngineTypeRes]: any[] =
    await Promise.all([
      ipc.invoke(PROXY_EVENTS.GET_PROXIES),
      ipc.invoke(DATA_EVENTS.GET_GROUPS),
      ipc.invoke(CONFIG_EVENTS.GET_CONFIGS, CONFIG_KEYS.PROXY_CHECK_PROVIDER_TYPE),
      ipc.invoke(CONFIG_EVENTS.GET_CONFIGS, CONFIG_KEYS.PROXY_ENGINE_VISIBLE),
      ipc.invoke(CONFIG_EVENTS.GET_CONFIGS, CONFIG_KEYS.PROXY_ENGINE_DEFAULT_TYPE)
    ])
  if (!proxyRes.success) throw new Error(proxyRes.error || t('common.operationFailed'))
  if (!groupRes.success) throw new Error(groupRes.error || t('common.operationFailed'))
  if (!configRes.success) throw new Error(configRes.error || t('common.operationFailed'))
  proxyList.value = proxyRes.data || []
  proxyGroups.value = (groupRes.data || []).filter((group: Group) => group.type === 'proxy')
  checkStrategy.value = configRes.data || 'default'
  proxyEngineVisible.value = parseProxyEngineVisible(engineVisibleRes.data)
  defaultProxyEngineType.value = parseProxyEngineType(defaultEngineTypeRes.data)
  proxyForm.value.engineType = defaultProxyEngineType.value
}

const refreshProxyUsage = async () => {
  try {
    const reconcileRes = await ipc.invoke(PROXY_EVENTS.RECONCILE_BINDINGS)
    if (!reconcileRes.success || !visible.value || !isSetMode.value) return
    const proxyRes = await ipc.invoke<Proxy[]>(PROXY_EVENTS.GET_PROXIES)
    if (proxyRes.success) proxyList.value = proxyRes.data || []
  } catch (error) {
    console.warn('[BatchProxy] Failed to refresh proxy usage', error)
  }
}

const handleCheckStrategyChange = () => {
  void ipc.invoke(CONFIG_EVENTS.SET_CONFIG, {
    key: CONFIG_KEYS.PROXY_CHECK_PROVIDER_TYPE,
    value: checkStrategy.value
  })
}

const init = async (targetMode: Mode, targetDevices: Device[]) => {
  resetExecutionState()
  proxyEngineVisible.value = DEFAULT_PROXY_ENGINE_VISIBLE
  defaultProxyEngineType.value = DEFAULT_PROXY_ENGINE_TYPE
  resetFormState()
  mode.value = targetMode
  devices.value = targetDevices
  if (targetMode === 'set') {
    try {
      await loadSetModeResources()
    } catch (error) {
      ElMessage.error(getErrorMessage(error) || t('common.operationFailed'))
      return
    }
  }
  visible.value = true
  if (targetMode === 'set') void refreshProxyUsage()
}

defineExpose({ init })
</script>

<style scoped>
:global(.batch-proxy-dialog.el-dialog) {
  display: flex;
  max-height: calc(100vh - 32px);
  flex-direction: column;
  overflow: hidden;
}

:global(.batch-proxy-dialog .el-dialog__header),
:global(.batch-proxy-dialog .el-dialog__footer) {
  flex-shrink: 0;
}

:global(.batch-proxy-dialog .el-dialog__body) {
  min-height: 0;
  overflow-y: auto;
}

.results-container,
.proxy-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.results-header,
.proxy-source-header,
.dialog-footer,
.switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.results-title {
  font-size: 16px;
  font-weight: 600;
}

.results-subtitle,
.assign-mode-bar,
.parsed-proxy {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.queue-status {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
}

.queue-status .success,
.test-result.success {
  color: var(--el-color-success);
}

.queue-status .error,
.test-result.error,
.error-message {
  color: var(--el-color-danger);
}

.result-index {
  width: 28px;
}

.device-info {
  flex: 1;
}

.result-message {
  margin: 0;
  padding: 8px;
  white-space: pre-wrap;
  background: var(--el-fill-color-light);
  border-radius: 4px;
}

.settings-card,
.proxy-source-card,
.ip-simulator-card,
.exit-info-card,
.parsed-proxy,
.close-confirm {
  padding: 12px;
  border: 1px solid var(--el-border-color-light);
  border-radius: 6px;
}

.assign-mode-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 2px;
}

.proxy-source-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.settings-card {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0;
  padding: 8px 14px;
}

.settings-card .switch-row {
  min-height: 42px;
  padding: 0 12px;
}

.settings-card .switch-row:nth-child(1) {
  border-right: 1px solid var(--el-border-color-lighter);
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.settings-card .switch-row:nth-child(2) {
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.settings-card .switch-row:nth-child(3) {
  grid-column: 1 / -1;
}

.settings-card > .el-select {
  grid-column: 1 / -1;
  margin: 4px 12px 10px;
  width: calc(100% - 24px) !important;
}

.exit-info-card {
  display: block;
  border: none;
  background: var(--el-fill-color-lighter);
}

.exit-info-title {
  display: block;
  margin-bottom: 10px;
  color: var(--el-text-color-secondary);
}

.exit-info-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  font-size: 13px;
}

.ip-simulator-card {
  padding: 12px 14px;
}

.ip-simulator-card > .switch-row:first-child {
  min-height: 34px;
}

.ip-restart-row {
  margin-top: 10px;
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
}

.ip-simulator-hint {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--el-border-color-lighter);
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.6;
}

.field-label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.proxy-engine-title-mode {
  padding: 2px 8px;
  border-radius: 4px;
  background: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
}

.tip-icon {
  color: var(--el-text-color-placeholder);
  cursor: help;
}

.proxy-engine-tip {
  max-width: 420px;
  line-height: 1.7;
}

.check-strategy-label {
  margin-right: 8px;
  color: var(--el-text-color-regular);
  font-size: 13px;
}

.test-result {
  padding: 8px 12px;
  border-radius: 4px;
  background: var(--el-fill-color-light);
}

.close-confirm {
  text-align: center;
  font-size: 15px;
}

.dialog-footer > div:last-child {
  display: flex;
  gap: 8px;
}
</style>
