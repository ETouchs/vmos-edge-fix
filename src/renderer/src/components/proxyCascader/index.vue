<template>
  <el-cascader
    :model-value="modelValue || undefined"
    :options="options"
    :props="cascaderProps"
    :placeholder="placeholder"
    :disabled="disabled"
    :clearable="clearable"
    :filterable="filterable"
    :show-all-levels="true"
    separator=" / "
    style="width: 100%"
    popper-class="proxy-cascader-popper"
    :filter-method="filterNode"
    @update:model-value="handleUpdate"
  >
    <template #default="{ data }">
      <div class="proxy-cascader-option">
        <span class="proxy-cascader-label">{{ data.label }}</span>
        <el-tooltip
          v-if="showUsage && data.type === 'proxy'"
          :content="usageTooltip(data)"
          placement="top"
        >
          <span class="proxy-usage-summary-wrapper">
            <button
              type="button"
              class="proxy-usage-summary"
              :disabled="!hasUsage(data)"
              @mousedown.stop
              @mouseup.stop
              @click.stop.prevent="handleUsageDetail(data.value)"
            >
              ({{ data.usageSummary?.historicalBindingCount || 0 }},{{
                data.usageSummary?.currentBindingCount || 0
              }})
            </button>
          </span>
        </el-tooltip>
      </div>
    </template>
  </el-cascader>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { Group, Proxy } from '@shared/ipc/data.types'
import {
  buildProxyCascaderOptions,
  matchesProxyCascaderKeyword,
  normalizeProxyCascaderValue
} from '@renderer/views/proxy/utils/proxyCascader'
import type { ProxyCascaderOption } from '@renderer/views/proxy/utils/proxyCascader'

const props = withDefaults(
  defineProps<{
    modelValue?: string
    groups: Group[]
    proxies: Proxy[]
    placeholder?: string
    disabled?: boolean
    clearable?: boolean
    filterable?: boolean
    showUsage?: boolean
  }>(),
  {
    modelValue: '',
    placeholder: '',
    disabled: false,
    clearable: false,
    filterable: true,
    showUsage: false
  }
)

const { t } = useI18n()

const emit = defineEmits<{
  'update:modelValue': [value: string]
  change: [value: string]
  'usage-detail': [proxy: Proxy]
}>()

const cascaderProps = {
  emitPath: false,
  expandTrigger: 'hover' as const
}

const options = computed(() => buildProxyCascaderOptions(props.groups, props.proxies))

const filterNode = (node: any, keyword: string) =>
  matchesProxyCascaderKeyword(node.pathLabels || [], node.label, keyword)

const hasUsage = (option: ProxyCascaderOption) =>
  Boolean(option.usageSummary?.historicalBindingCount || option.usageSummary?.currentBindingCount)

const usageTooltip = (option: ProxyCascaderOption) =>
  `${t('proxy.historicalBinding', {
    count: option.usageSummary?.historicalBindingCount || 0
  })}，${t('proxy.currentBinding', {
    count: option.usageSummary?.currentBindingCount || 0
  })}`

const handleUsageDetail = (proxyId: string) => {
  const proxy = props.proxies.find((item) => item.id === proxyId)
  if (
    !proxy ||
    !(proxy.usageSummary?.historicalBindingCount || proxy.usageSummary?.currentBindingCount)
  )
    return
  emit('usage-detail', proxy)
}

const handleUpdate = (value: unknown) => {
  const proxyId = normalizeProxyCascaderValue(value)
  emit('update:modelValue', proxyId)
  emit('change', proxyId)
}
</script>

<style scoped lang="scss">
.proxy-cascader-option {
  display: flex;
  align-items: center;
  gap: 16px;
  width: 100%;
  min-width: 0;
}

.proxy-cascader-label {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.proxy-usage-summary {
  padding: 2px 0;
  border: 0;
  color: var(--el-color-primary);
  background: transparent;
  font: inherit;
  font-size: 12px;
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

.proxy-usage-summary-wrapper {
  display: inline-flex;
  flex-shrink: 0;
}
</style>
