<template>
  <div class="scene-config-form">
    <section v-for="group in form.groups" :key="group.id" class="config-group">
      <header>
        <h3>{{ group.label }}</h3>
        <p v-if="group.description">{{ group.description }}</p>
      </header>
      <div class="field-grid">
        <div v-for="field in group.fields" :key="field.path" class="config-field">
          <div class="field-heading">
            <label>{{ field.label }}</label>
            <el-checkbox
              v-if="field.nullable"
              :model-value="modelValue[field.path] === null"
              size="small"
              @change="(checked) => toggleNullable(field, Boolean(checked))"
            >
              未设置
            </el-checkbox>
          </div>

          <el-switch
            v-if="field.widget === 'switch'"
            :model-value="Boolean(modelValue[field.path])"
            active-text="开启"
            inactive-text="关闭"
            @update:model-value="(value) => updateValue(field.path, value)"
          />
          <el-select
            v-else-if="field.widget === 'select'"
            :model-value="modelValue[field.path]"
            @update:model-value="(value) => updateValue(field.path, value)"
          >
            <el-option
              v-for="option in field.options"
              :key="String(option.value)"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
          <el-input-number
            v-else-if="field.widget === 'number'"
            :model-value="numberValue(field.path)"
            :disabled="modelValue[field.path] === null"
            :min="field.minimum ?? undefined"
            :max="field.maximum ?? undefined"
            :step="field.step ?? 1"
            :precision="field.type === 'integer' ? 0 : undefined"
            controls-position="right"
            @update:model-value="(value) => updateValue(field.path, value ?? null)"
          />
          <div v-else-if="field.widget === 'number_range'" class="range-input">
            <el-input-number
              :model-value="rangeValue(field.path).minimum"
              :min="field.minimum ?? undefined"
              :max="field.maximum ?? undefined"
              :step="field.step ?? 1"
              controls-position="right"
              aria-label="最小值"
              @update:model-value="(value) => updateRange(field.path, 'minimum', value)"
            />
            <span>至</span>
            <el-input-number
              :model-value="rangeValue(field.path).maximum"
              :min="field.minimum ?? undefined"
              :max="field.maximum ?? undefined"
              :step="field.step ?? 1"
              controls-position="right"
              aria-label="最大值"
              @update:model-value="(value) => updateRange(field.path, 'maximum', value)"
            />
          </div>
          <el-input
            v-else
            :model-value="String(modelValue[field.path] ?? '')"
            :type="field.widget === 'password' ? 'password' : 'text'"
            :show-password="field.widget === 'password'"
            :placeholder="field.placeholder"
            @update:model-value="(value) => updateValue(field.path, value)"
          >
            <template v-if="field.unit" #append>{{ field.unit }}</template>
          </el-input>

          <div class="field-meta">
            <span v-if="field.description">{{ field.description }}</span>
            <el-tag v-if="field.unit && field.widget !== 'text'" size="small" type="info">
              {{ field.unit }}
            </el-tag>
          </div>
          <p v-if="fieldError(field)" class="field-error">{{ fieldError(field) }}</p>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import type { SceneConfigFormField, SceneConfigFormManifest } from '@shared/ipc/customScene.types'
import {
  type ConfigFormValue,
  type ConfigFormValues,
  type NumberRangeValue,
  validateFormValue
} from '../configForm'

const props = defineProps<{
  form: SceneConfigFormManifest
  modelValue: ConfigFormValues
}>()

const emit = defineEmits<{
  'update:modelValue': [value: ConfigFormValues]
}>()

const updateValue = (path: string, value: ConfigFormValue) => {
  emit('update:modelValue', { ...props.modelValue, [path]: value })
}

const numberValue = (path: string): number | undefined => {
  const value = props.modelValue[path]
  return typeof value === 'number' ? value : undefined
}

const rangeValue = (path: string): NumberRangeValue => {
  const value = props.modelValue[path]
  return value && typeof value === 'object' ? value : { minimum: null, maximum: null }
}

const updateRange = (path: string, key: keyof NumberRangeValue, value: number | undefined) => {
  updateValue(path, { ...rangeValue(path), [key]: value ?? null })
}

const toggleNullable = (field: SceneConfigFormField, unset: boolean) => {
  if (unset) {
    updateValue(field.path, null)
    return
  }
  updateValue(field.path, field.minimum ?? 0)
}

const fieldError = (field: SceneConfigFormField) =>
  validateFormValue(props.modelValue[field.path], field)
</script>

<style scoped>
.scene-config-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 2px 4px 16px;
}

.config-group {
  padding: 16px;
  border: 1px solid var(--el-border-color-light);
  border-radius: 8px;
  background: var(--el-fill-color-blank);
}

.config-group header {
  margin-bottom: 14px;
}

.config-group h3 {
  margin: 0;
  color: var(--el-text-color-primary);
  font-size: 15px;
}

.config-group header p,
.field-meta,
.field-error {
  margin: 5px 0 0;
  font-size: 12px;
  line-height: 18px;
}

.config-group header p,
.field-meta {
  color: var(--el-text-color-secondary);
}

.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px 24px;
}

.config-field {
  min-width: 0;
}

.field-heading {
  display: flex;
  min-height: 24px;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}

.field-heading label {
  color: var(--el-text-color-regular);
  font-size: 13px;
  font-weight: 500;
}

.config-field :deep(.el-input-number),
.config-field :deep(.el-select) {
  width: 100%;
}

.range-input {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  align-items: center;
  gap: 8px;
  color: var(--el-text-color-secondary);
}

.field-meta {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.field-error {
  color: var(--el-color-danger);
}

@media (max-width: 760px) {
  .field-grid {
    grid-template-columns: 1fr;
  }
}
</style>
