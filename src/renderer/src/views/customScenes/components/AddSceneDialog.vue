<template>
  <vmos-dialog v-model="visible" title="添加自定义场景" width="560px" destroy-on-close>
    <el-alert
      title="场景脚本将以当前系统用户权限运行，请只导入可信来源的资源包。"
      type="warning"
      :closable="false"
      show-icon
      class="scene-warning"
    />
    <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
      <el-form-item label="场景资源文件" prop="filePath">
        <el-input v-model="form.filePath" readonly placeholder="请选择 .vmos-scene 文件">
          <template #append>
            <el-button @click="selectFile">浏览</el-button>
          </template>
        </el-input>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="loading" @click="submit">导入</el-button>
    </template>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import type { FormInstance, FormRules } from 'element-plus'
import { ElMessage } from 'element-plus'
import { ipc } from '@renderer/core/ipc'
import { SHARED_EVENTS } from '@shared/ipc/shared.types'
import {
  CUSTOM_SCENE_EVENTS,
  type CustomSceneRecord,
  type ImportScenePayload
} from '@shared/ipc/customScene.types'

const emit = defineEmits<{ success: [scene: CustomSceneRecord] }>()
const visible = ref(false)
const loading = ref(false)
const formRef = ref<FormInstance>()
const form = reactive({ filePath: '' })
const rules: FormRules = {
  filePath: [{ required: true, message: '请选择场景资源文件', trigger: 'change' }]
}

const selectFile = async () => {
  const result = await ipc.invoke<string>(SHARED_EVENTS.SELECT_FILE, {
    properties: ['openFile'],
    filters: [{ name: 'VMOS Scene', extensions: ['vmos-scene'] }]
  })
  if (result.success && result.data) form.filePath = result.data
}

const submit = async () => {
  if (!(await formRef.value?.validate().catch(() => false))) return
  loading.value = true
  try {
    const payload: ImportScenePayload = { filePath: form.filePath }
    let result = await ipc.invoke<CustomSceneRecord>(CUSTOM_SCENE_EVENTS.IMPORT, payload)
    if (!result.success && result.error?.includes('版本已安装')) {
      payload.allowReinstall = true
      result = await ipc.invoke<CustomSceneRecord>(CUSTOM_SCENE_EVENTS.IMPORT, payload)
    }
    if (!result.success || !result.data) throw new Error(result.error || '场景导入失败')
    ElMessage.success('场景导入成功')
    emit('success', result.data)
    visible.value = false
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : String(error))
  } finally {
    loading.value = false
  }
}

const open = () => {
  form.filePath = ''
  visible.value = true
}

defineExpose({ open })
</script>

<style scoped>
.scene-warning {
  margin-bottom: 18px;
}
</style>
