<template>
  <vmos-dialog
    v-model="visible"
    :title="t('proxy.batchTestProgressTitle')"
    width="560px"
    :show-close="!running"
    :close-on-click-modal="false"
    :close-on-press-escape="!running"
    append-to-body
  >
    <div class="test-progress">
      <el-progress
        :percentage="percentage"
        :status="running ? undefined : failed > 0 ? 'warning' : 'success'"
      />

      <div class="progress-summary">
        <span>{{ t('proxy.testProgressCount', { completed, total }) }}</span>
        <span class="success">{{ t('proxy.testSuccessCount', { count: success }) }}</span>
        <span class="failed">{{ t('proxy.testFailedCount', { count: failed }) }}</span>
      </div>

      <div v-if="currentProxyName" class="current-proxy">
        <span>{{ t('proxy.currentTestingProxy') }}</span>
        <strong>{{ currentProxyName }}</strong>
      </div>

      <div v-if="running && currentActivity" class="current-activity">
        <el-icon class="is-loading"><Loading /></el-icon>
        <span>{{ currentActivity }}</span>
      </div>

      <el-alert
        v-if="currentStatus === 'failed' && currentError"
        type="error"
        :closable="false"
        show-icon
        :title="currentError"
      />
      <el-alert
        v-else-if="!running && completed === total"
        :type="failed > 0 ? 'warning' : 'success'"
        :closable="false"
        show-icon
        :title="t('proxy.batchTestFinished')"
      />
      <el-alert
        v-else-if="!running && completed < total"
        type="info"
        :closable="false"
        show-icon
        :title="t('proxy.batchTestCancelled')"
      />
    </div>

    <template #footer>
      <el-button v-if="running" :loading="cancelling" @click="handleCancel">
        {{ t('proxy.batchTestCancel') }}
      </el-button>
      <el-button v-else type="primary" @click="visible = false">
        {{ t('common.confirm') }}
      </el-button>
    </template>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Loading } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import { ipc } from '@renderer/core/ipc'
import { PROXY_EVENTS, type ProxyBatchCheckProgress } from '@shared/ipc/proxy.types'

const { t } = useI18n()
const visible = ref(false)
const running = ref(false)
const taskId = ref('')
const total = ref(0)
const completed = ref(0)
const success = ref(0)
const failed = ref(0)
const currentProxyName = ref('')
const currentStatus = ref<'success' | 'failed'>()
const currentError = ref('')
const currentPhase = ref<'testing' | 'retrying'>()
const currentAttempt = ref(0)
const maxAttempts = ref(0)
const cancelling = ref(false)
let removeProgressListener: (() => void) | undefined

const percentage = computed(() =>
  total.value ? Math.round((completed.value / total.value) * 100) : 0
)
const currentActivity = computed(() => {
  if (!currentPhase.value) return ''
  if (currentPhase.value === 'retrying') {
    return t('proxy.retryingProxy', {
      current: Math.max(currentAttempt.value - 1, 1),
      total: Math.max(maxAttempts.value - 1, 1)
    })
  }
  return t('proxy.testingProxy')
})

const init = (id: string, count: number) => {
  taskId.value = id
  total.value = count
  completed.value = 0
  success.value = 0
  failed.value = 0
  currentProxyName.value = ''
  currentStatus.value = undefined
  currentError.value = ''
  currentPhase.value = undefined
  currentAttempt.value = 0
  maxAttempts.value = 0
  cancelling.value = false
  running.value = true
  visible.value = true
}

const finishWithError = (error: string) => {
  running.value = false
  cancelling.value = false
  currentStatus.value = 'failed'
  currentError.value = error
}

// cancelling 不在这里复位：running 会在收到 finished:true 的进度后变 false，
// 按钮届时会切换成“确定”，cancelling 状态自然失去意义。
const handleCancel = async () => {
  if (!running.value || cancelling.value) return
  cancelling.value = true
  await ipc.invoke(PROXY_EVENTS.BATCH_CHECK_CANCEL, { taskId: taskId.value })
}

onMounted(() => {
  removeProgressListener = ipc.on<ProxyBatchCheckProgress>(
    PROXY_EVENTS.BATCH_CHECK_PROGRESS,
    (progress) => {
      if (progress.taskId !== taskId.value) return
      total.value = progress.total
      completed.value = progress.completed
      success.value = progress.success
      failed.value = progress.failed
      currentProxyName.value = progress.currentProxyName || ''
      currentStatus.value = progress.currentStatus
      currentError.value = progress.currentError || ''
      currentPhase.value = progress.currentPhase
      currentAttempt.value = progress.currentAttempt || 0
      maxAttempts.value = progress.maxAttempts || 0
      running.value = !progress.finished
    }
  )
})

onUnmounted(() => removeProgressListener?.())

defineExpose({ init, finishWithError })
</script>

<style scoped lang="scss">
.test-progress {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 8px 4px;
}

.progress-summary {
  display: flex;
  gap: 20px;
  font-size: 14px;
  color: var(--el-text-color-regular);

  .success {
    color: var(--el-color-success);
  }

  .failed {
    color: var(--el-color-danger);
  }
}

.current-proxy {
  display: flex;
  gap: 8px;
  min-width: 0;
  color: var(--el-text-color-regular);

  strong {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--el-text-color-primary);
  }
}

.current-activity {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 24px;
  color: var(--el-color-primary);
  font-size: 14px;
}
</style>
