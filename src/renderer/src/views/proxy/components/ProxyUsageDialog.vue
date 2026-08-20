<template>
  <VmosDialog
    v-model="visible"
    :title="t('proxy.usageDetailTitle', { name: proxyName })"
    width="980px"
    @mousedown.stop
    @mouseup.stop
    @click.stop
    @closed="emit('closed')"
  >
    <el-table v-loading="loading" :data="bindings" border height="480">
      <el-table-column
        prop="deviceName"
        :label="t('proxy.bindingMachine')"
        min-width="170"
        show-overflow-tooltip
      />
      <el-table-column
        prop="hostName"
        :label="t('proxy.bindingHost')"
        min-width="150"
        show-overflow-tooltip
      >
        <template #default="{ row }">{{ row.hostName || row.hostIp || '-' }}</template>
      </el-table-column>
      <el-table-column :label="t('proxy.bindingStatus')" width="130" align="center">
        <template #default="{ row }"
          ><el-tag :type="statusType(row.status)">{{ statusText(row.status) }}</el-tag></template
        >
      </el-table-column>
      <el-table-column :label="t('proxy.firstBoundAt')" width="175">
        <template #default="{ row }">{{ formatTime(row.firstBoundAt) }}</template>
      </el-table-column>
      <el-table-column :label="t('proxy.lastBoundAt')" width="175">
        <template #default="{ row }">{{ formatTime(row.lastBoundAt) }}</template>
      </el-table-column>
      <el-table-column :label="t('proxy.lastVerifiedAt')" width="175">
        <template #default="{ row }">{{
          row.lastVerifiedAt ? formatTime(row.lastVerifiedAt) : '-'
        }}</template>
      </el-table-column>
      <template #empty><el-empty :description="t('proxy.noUsageHistory')" /></template>
    </el-table>
  </VmosDialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { ipc } from '@renderer/core/ipc'
import { PROXY_EVENTS } from '@shared/ipc/proxy.types'
import type { Proxy, ProxyBindingStatus, ProxyDeviceBinding } from '@shared/ipc/data.types'
import { formatTime } from '@shared/api'

const { t } = useI18n()
const emit = defineEmits<{ closed: [] }>()
const visible = ref(false)
const loading = ref(false)
const proxyName = ref('')
const bindings = ref<ProxyDeviceBinding[]>([])

const statusText = (status: ProxyBindingStatus) =>
  t(`proxy.binding${status.charAt(0).toUpperCase()}${status.slice(1)}`)

const statusType = (status: ProxyBindingStatus) =>
  status === 'active' ? 'success' : status === 'deleted' ? 'info' : 'warning'

const init = async (proxy: Proxy) => {
  proxyName.value = proxy.name
  bindings.value = []
  visible.value = true
  loading.value = true
  try {
    const res = await ipc.invoke<ProxyDeviceBinding[]>(PROXY_EVENTS.GET_USAGE_DETAIL, proxy.id)
    if (res.success) bindings.value = res.data || []
    else ElMessage.error(res.error || t('proxy.refreshUsageFailed'))
  } finally {
    loading.value = false
  }
}

defineExpose({ init })
</script>
