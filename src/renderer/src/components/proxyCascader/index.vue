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
    :filter-method="filterNode"
    @update:model-value="handleUpdate"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { Group, Proxy } from '@shared/ipc/data.types'
import {
  buildProxyCascaderOptions,
  matchesProxyCascaderKeyword,
  normalizeProxyCascaderValue
} from '@renderer/views/proxy/utils/proxyCascader'

const props = withDefaults(
  defineProps<{
    modelValue?: string
    groups: Group[]
    proxies: Proxy[]
    placeholder?: string
    disabled?: boolean
    clearable?: boolean
    filterable?: boolean
  }>(),
  {
    modelValue: '',
    placeholder: '',
    disabled: false,
    clearable: false,
    filterable: true
  }
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  change: [value: string]
}>()

const cascaderProps = {
  emitPath: false,
  expandTrigger: 'hover' as const
}

const options = computed(() => buildProxyCascaderOptions(props.groups, props.proxies))

const filterNode = (node: any, keyword: string) =>
  matchesProxyCascaderKeyword(node.pathLabels || [], node.label, keyword)

const handleUpdate = (value: unknown) => {
  const proxyId = normalizeProxyCascaderValue(value)
  emit('update:modelValue', proxyId)
  emit('change', proxyId)
}
</script>
