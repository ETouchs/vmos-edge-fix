<template>
  <section class="bilibili-login-run-form">
    <header>
      <div>
        <h3>接码参数</h3>
        <p>每台云机到达手机号登录页后独立获取一个号码。</p>
      </div>
      <el-button :loading="loading" plain @click="loadData">刷新余额与国家</el-button>
    </header>

    <el-alert
      v-if="loadError"
      :title="loadError"
      type="error"
      :closable="false"
      show-icon
      class="form-alert"
    />

    <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
      <div class="field-grid">
        <el-form-item label="当前余额">
          <el-input :model-value="data ? `$ ${data.balance}` : '--'" readonly />
        </el-form-item>
        <el-form-item label="接码服务">
          <el-input
            :model-value="data ? `${data.service.name}（${data.service.code}）` : '--'"
            readonly
          />
        </el-form-item>
        <el-form-item label="国家/地区" prop="countryCode" class="country-field">
          <el-select
            v-model="form.countryCode"
            filterable
            :loading="loading"
            placeholder="请选择接码国家/地区"
            style="width: 100%"
          >
            <el-option
              v-for="country in data?.countries || []"
              :key="country.code"
              :label="country.name"
              :value="country.code"
            >
              <span>{{ country.name }}</span>
              <span class="country-code">{{ country.code }}</span>
            </el-option>
          </el-select>
        </el-form-item>
      </div>
    </el-form>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import type { FormInstance, FormRules } from 'element-plus'
import { ipc } from '@renderer/core/ipc'
import {
  CUSTOM_SCENE_EVENTS,
  type CustomSceneRecord,
  type SceneRunFormData
} from '@shared/ipc/customScene.types'

const props = defineProps<{ scene: CustomSceneRecord }>()
const formRef = ref<FormInstance>()
const data = ref<SceneRunFormData>()
const loading = ref(false)
const loadError = ref('')
const form = reactive({ countryCode: '' })
const rules: FormRules<typeof form> = {
  countryCode: [{ required: true, message: '请选择接码国家/地区', trigger: 'change' }]
}
let loadPromise: Promise<void> | null = null

const loadData = (): Promise<void> => {
  if (loading.value && loadPromise) return loadPromise
  loading.value = true
  loadError.value = ''
  loadPromise = (async () => {
    const result = await ipc.invoke<SceneRunFormData>(CUSTOM_SCENE_EVENTS.LOAD_RUN_FORM_DATA, {
      sceneId: props.scene.id
    })
    if (!result.success || !result.data) {
      throw new Error(result.error || '加载接码参数失败')
    }
    data.value = result.data
    if (!result.data.countries.some((country) => country.code === form.countryCode)) {
      form.countryCode = ''
    }
  })()
    .catch((error) => {
      data.value = undefined
      loadError.value = error instanceof Error ? error.message : String(error)
    })
    .finally(() => {
      loading.value = false
      loadPromise = null
    })
  return loadPromise
}

const validate = async () => {
  if (loadPromise) await loadPromise
  if (loadError.value) throw new Error(loadError.value)
  if (!data.value) throw new Error('接码参数尚未加载')
  await formRef.value?.validate()
  if (!data.value.countries.some((country) => country.code === form.countryCode)) {
    throw new Error('所选国家已不在当前接码国家列表中，请刷新后重选')
  }
}

const getRuntimeParameters = (): Record<string, unknown> => ({
  schemaVersion: 1,
  countryCode: form.countryCode
})

const reset = () => {
  form.countryCode = ''
  formRef.value?.clearValidate()
  void loadData()
}

onMounted(loadData)
defineExpose({ validate, getRuntimeParameters, reset })
</script>

<style scoped>
.bilibili-login-run-form {
  margin-top: 16px;
  padding: 14px;
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
}
.bilibili-login-run-form header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.bilibili-login-run-form h3 {
  margin: 0 0 4px;
  font-size: 15px;
}
.bilibili-login-run-form p {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.form-alert {
  margin-bottom: 12px;
}
.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 16px;
}
.country-field {
  grid-column: 1 / -1;
  margin-bottom: 0;
}
.country-code {
  float: right;
  color: var(--el-text-color-secondary);
}
</style>
