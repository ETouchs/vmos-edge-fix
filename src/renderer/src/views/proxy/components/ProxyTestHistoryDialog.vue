<template>
  <vmos-dialog
    v-model="visible"
    :title="t('proxy.testHistoryTitle', { name: proxyName })"
    width="900px"
    append-to-body
  >
    <el-table v-loading="loading" :data="history" border height="480">
      <el-table-column :label="t('proxy.historyCheckTime')" width="180">
        <template #default="{ row }">{{ formatTime(row.checkTime) }}</template>
      </el-table-column>
      <el-table-column :label="t('proxy.historyStatus')" width="100" align="center">
        <template #default="{ row }">
          <el-tag :type="row.status === 'success' ? 'success' : 'danger'">
            {{ row.status === 'success' ? t('proxy.statusNormal') : t('proxy.statusAbnormal') }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        prop="attempts"
        :label="t('proxy.historyAttempts')"
        width="90"
        align="center"
      />
      <el-table-column :label="t('proxy.historyDuration')" width="100" align="center">
        <template #default="{ row }">{{ formatDuration(row.duration) }}</template>
      </el-table-column>
      <el-table-column prop="ip" :label="t('proxy.ip')" width="150" show-overflow-tooltip />
      <el-table-column
        prop="country"
        :label="t('proxy.country')"
        width="130"
        show-overflow-tooltip
      />
      <el-table-column
        prop="error"
        :label="t('proxy.historyFailureReason')"
        min-width="260"
        show-overflow-tooltip
      >
        <template #default="{ row }">
          <span :class="{ 'history-error': row.status === 'failed' }">{{ row.error || '-' }}</span>
        </template>
      </el-table-column>
      <template #empty>
        <el-empty :description="t('proxy.noTestHistory')" />
      </template>
    </el-table>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { ipc } from '@renderer/core/ipc'
import { PROXY_EVENTS } from '@shared/ipc/proxy.types'
import type { Proxy, ProxyTestHistory } from '@shared/ipc/data.types'
import { formatTime } from '@shared/api'

const { t } = useI18n()
const visible = ref(false)
const loading = ref(false)
const proxyName = ref('')
const history = ref<ProxyTestHistory[]>([])

const formatDuration = (duration: number) => `${(duration / 1000).toFixed(2)}s`

const init = async (proxy: Proxy) => {
  proxyName.value = proxy.name
  history.value = []
  visible.value = true
  loading.value = true
  try {
    const res = await ipc.invoke<ProxyTestHistory[]>(PROXY_EVENTS.GET_CHECK_HISTORY, {
      proxyId: proxy.id,
      limit: 100
    })
    if (res.success) {
      history.value = res.data || []
    } else {
      ElMessage.error(res.error || t('proxy.loadTestHistoryFailed'))
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t('proxy.loadTestHistoryFailed'))
  } finally {
    loading.value = false
  }
}

defineExpose({ init })
</script>

<style scoped>
.history-error {
  color: var(--el-color-danger);
}
</style>
