<template>
  <vmos-dialog
    v-model="visible"
    :title="`配置 · ${scene?.displayName || ''}`"
    :width="pendingContent ? '1120px' : '860px'"
    class="config-dialog"
  >
    <el-alert
      v-if="scene?.configState === 'needs_merge'"
      title="新版本配置结构已变化。请参考 config.yaml.new 完成合并，保存并确认后才能运行。"
      type="warning"
      :closable="false"
      show-icon
      class="config-alert"
    />
    <div :class="['editor-grid', { 'has-template': pendingContent }]">
      <section>
        <div class="config-path-row">
          <span class="config-label">当前用户配置</span>
          <span class="config-path-value">
            <el-tooltip
              :content="scene?.configPath || '--'"
              placement="top"
              :show-after="200"
              :teleported="true"
              popper-class="config-path-tooltip"
            >
              <code>{{ scene?.configPath || '--' }}</code>
            </el-tooltip>
          </span>
          <el-button text type="primary" size="small" @click="copyConfigPath"> 复制路径 </el-button>
        </div>
        <YamlEditor v-model="content" class="yaml-editor" placeholder="请输入合法 YAML" />
      </section>
      <section v-if="pendingContent">
        <div class="editor-label">新版本模板 config.yaml.new（只读参考）</div>
        <YamlEditor v-model="pendingContent" readonly class="yaml-editor" />
      </section>
    </div>
    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
      <el-button type="primary" :loading="saving" @click="save(false)">保存</el-button>
      <el-button
        v-if="scene?.configState === 'needs_merge'"
        type="success"
        :loading="saving"
        @click="save(true)"
      >
        保存并确认合并
      </el-button>
    </template>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ipc } from '@renderer/core/ipc'
import {
  CUSTOM_SCENE_EVENTS,
  type CustomSceneRecord,
  type SaveSceneConfigResult
} from '@shared/ipc/customScene.types'
import YamlEditor from './YamlEditor.vue'

const emit = defineEmits<{ updated: [sceneId: string] }>()
const visible = ref(false)
const saving = ref(false)
const scene = ref<CustomSceneRecord>()
const content = ref('')
const pendingContent = ref('')

const open = async (record: CustomSceneRecord) => {
  scene.value = record
  const [result, pendingResult] = await Promise.all([
    ipc.invoke<string>(CUSTOM_SCENE_EVENTS.READ_CONFIG, record.id),
    record.configState === 'needs_merge'
      ? ipc.invoke<string>(CUSTOM_SCENE_EVENTS.READ_PENDING_CONFIG, record.id)
      : Promise.resolve({ success: true, data: '' })
  ])
  if (!result.success) {
    ElMessage.error(result.error || '读取配置失败')
    return
  }
  content.value = result.data || ''
  pendingContent.value = pendingResult.success ? pendingResult.data || '' : ''
  visible.value = true
}

const copyConfigPath = async () => {
  const configPath = scene.value?.configPath
  if (!configPath) return
  try {
    await navigator.clipboard.writeText(configPath)
    ElMessage.success('配置路径已复制')
  } catch {
    ElMessage.error('复制失败，请手动选择路径复制')
  }
}

const save = async (confirmMerge: boolean) => {
  if (!scene.value) return
  saving.value = true
  try {
    const result = await ipc.invoke<SaveSceneConfigResult>(CUSTOM_SCENE_EVENTS.SAVE_CONFIG, {
      sceneId: scene.value.id,
      content: content.value
    })
    if (!result.success) throw new Error(result.error || '保存配置失败')
    if (confirmMerge) {
      const confirmResult = await ipc.invoke(CUSTOM_SCENE_EVENTS.CONFIRM_CONFIG, scene.value.id)
      if (!confirmResult.success) throw new Error(confirmResult.error || '确认配置失败')
    }
    ElMessage.success(result.data?.validationChecked ? '配置已保存，参数校验通过' : '配置已保存')
    emit('updated', scene.value.id)
    if (confirmMerge) visible.value = false
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

defineExpose({ open })
</script>

<style scoped>
:global(.config-dialog.el-dialog) {
  display: flex;
  height: min(88vh, 900px);
  max-height: calc(100vh - 24px);
  flex-direction: column;
}

:global(.config-dialog.el-dialog .el-dialog__header),
:global(.config-dialog.el-dialog .el-dialog__footer) {
  flex-shrink: 0;
}

:global(.config-dialog.el-dialog .el-dialog__body) {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  overflow: hidden;
}

.config-alert {
  margin-bottom: 12px;
}

.editor-grid {
  display: grid;
  min-height: 0;
  flex: 1;
  grid-template-columns: 1fr;
  gap: 12px;
  overflow: hidden;
}

.editor-grid.has-template {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.editor-label {
  flex-shrink: 0;
  margin-bottom: 7px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.editor-grid > section {
  display: flex;
  min-height: 0;
  min-width: 0;
  flex-direction: column;
}

.yaml-editor {
  min-height: 0;
  flex: 1;
}

.config-path-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  box-sizing: border-box;
  min-width: 0;
  margin: 0 0 7px;
  overflow: hidden;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 18px;
}
.config-label {
  flex: 0 0 auto;
  white-space: nowrap;
}
.config-path-value {
  min-width: 0;
  flex: 1;
  overflow: hidden;
}
.config-path-value :deep(.el-tooltip__trigger) {
  display: block;
  min-width: 0;
  overflow: hidden;
}
.config-path-value code {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.config-path-row .el-button {
  flex: 0 0 64px;
  width: 64px;
  min-width: 64px;
  padding-top: 0;
  padding-bottom: 0;
  white-space: nowrap;
}
:global(.config-path-tooltip) {
  max-width: min(720px, calc(100vw - 32px));
  overflow-wrap: anywhere;
  white-space: normal;
  word-break: break-all;
  line-height: 18px;
}
</style>
