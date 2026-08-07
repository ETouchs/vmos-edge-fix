<template>
  <vmos-dialog
    v-model="visible"
    :title="`配置 · ${scene?.displayName || ''}`"
    :width="configForm ? '980px' : pendingContent ? '1120px' : '860px'"
    class="config-dialog"
  >
    <el-alert
      v-if="scene?.configState === 'needs_merge'"
      title="新版本配置结构已变化。系统已带入兼容的旧值，请检查差异并保存确认后再运行。"
      type="warning"
      :closable="false"
      show-icon
      class="config-alert"
    />

    <template v-if="configForm">
      <el-alert
        v-if="formIssues.length"
        :title="editingBlocked ? '当前配置无法转换为表单' : '配置需要规范化'"
        type="warning"
        :closable="false"
        show-icon
        class="config-alert issue-alert"
      >
        <ul>
          <li v-for="issue in formIssues" :key="issue">{{ issue }}</li>
        </ul>
        <el-button v-if="editingBlocked" type="warning" size="small" @click="resetToTemplate">
          重置为场景模板
        </el-button>
      </el-alert>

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
        <el-button text type="primary" size="small" @click="copyConfigPath">复制路径</el-button>
      </div>

      <el-tabs v-model="activeTab" class="config-tabs">
        <el-tab-pane label="可视化配置" name="form">
          <div v-if="!editingBlocked" class="tab-scroll">
            <SceneConfigForm v-model="formValues" :form="configForm" />
          </div>
          <el-empty v-else description="请先重置损坏的配置，再通过表单完成配置" />
        </el-tab-pane>
        <el-tab-pane label="YAML 预览" name="preview">
          <div class="preview-pane">
            <div class="editor-label">只读预览 · 保存时将写入以下内容</div>
            <YamlEditor :model-value="previewContent" readonly class="yaml-editor" />
          </div>
        </el-tab-pane>
      </el-tabs>
    </template>

    <div v-else :class="['editor-grid', { 'has-template': pendingContent }]">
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
          <el-button text type="primary" size="small" @click="copyConfigPath">复制路径</el-button>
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
      <el-button
        type="primary"
        :loading="saving"
        :disabled="Boolean(configForm && editingBlocked)"
        @click="save(false)"
      >
        保存
      </el-button>
      <el-button
        v-if="scene?.configState === 'needs_merge'"
        type="success"
        :loading="saving"
        :disabled="Boolean(configForm && editingBlocked)"
        @click="save(true)"
      >
        保存并确认合并
      </el-button>
    </template>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ipc } from '@renderer/core/ipc'
import {
  CUSTOM_SCENE_EVENTS,
  type CustomSceneRecord,
  type SaveSceneConfigResult,
  type SceneConfigFormManifest,
  type SceneManifest
} from '@shared/ipc/customScene.types'
import {
  type ConfigFormValues,
  prepareConfigForm,
  serializeConfigForm,
  validateConfigForm
} from '../configForm'
import SceneConfigForm from './SceneConfigForm.vue'
import YamlEditor from './YamlEditor.vue'

const emit = defineEmits<{ updated: [sceneId: string] }>()
const visible = ref(false)
const saving = ref(false)
const scene = ref<CustomSceneRecord>()
const content = ref('')
const templateContent = ref('')
const pendingContent = ref('')
const configForm = ref<SceneConfigFormManifest | null>(null)
const formValues = ref<ConfigFormValues>({})
const formIssues = ref<string[]>([])
const requiresNormalization = ref(false)
const editingBlocked = ref(false)
const activeTab = ref<'form' | 'preview'>('form')

const previewContent = computed(() => {
  if (!configForm.value) return content.value
  try {
    return serializeConfigForm(formValues.value, configForm.value)
  } catch {
    return '# 当前表单尚未生成有效 YAML\n'
  }
})

const readManifestForm = (record: CustomSceneRecord): SceneConfigFormManifest | null => {
  try {
    return (JSON.parse(record.manifest) as SceneManifest).configForm || null
  } catch {
    return null
  }
}

const initializeForm = () => {
  if (!configForm.value) return
  const prepared = prepareConfigForm({
    currentContent: content.value,
    templateContent: templateContent.value,
    pendingContent: pendingContent.value,
    form: configForm.value
  })
  formValues.value = prepared.values
  formIssues.value = prepared.issues
  requiresNormalization.value = prepared.requiresNormalization
  editingBlocked.value = prepared.editingBlocked
}

const open = async (record: CustomSceneRecord) => {
  scene.value = record
  configForm.value = readManifestForm(record)
  activeTab.value = 'form'
  formIssues.value = []
  requiresNormalization.value = false
  editingBlocked.value = false

  const requests = [ipc.invoke<string>(CUSTOM_SCENE_EVENTS.READ_CONFIG, record.id)]
  if (configForm.value) {
    requests.push(ipc.invoke<string>(CUSTOM_SCENE_EVENTS.READ_CONFIG_TEMPLATE, record.id))
  }
  if (record.configState === 'needs_merge') {
    requests.push(ipc.invoke<string>(CUSTOM_SCENE_EVENTS.READ_PENDING_CONFIG, record.id))
  }
  const results = await Promise.all(requests)
  const currentResult = results[0]
  if (!currentResult.success) {
    ElMessage.error(currentResult.error || '读取配置失败')
    return
  }
  let resultIndex = 1
  content.value = currentResult.data || ''
  templateContent.value = ''
  pendingContent.value = ''
  if (configForm.value) {
    const templateResult = results[resultIndex++]
    if (!templateResult.success) {
      ElMessage.error(templateResult.error || '读取配置模板失败')
      return
    }
    templateContent.value = templateResult.data || ''
  }
  if (record.configState === 'needs_merge') {
    const pendingResult = results[resultIndex]
    pendingContent.value = pendingResult.success ? pendingResult.data || '' : ''
  }
  try {
    initializeForm()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : String(error))
    return
  }
  visible.value = true
}

const resetToTemplate = async () => {
  if (!configForm.value) return
  try {
    await ElMessageBox.confirm(
      '重置会丢弃当前无法解析的配置内容，并加载场景模板。确认后仍需点击保存才会写入文件。',
      '确认重置配置',
      { type: 'warning', confirmButtonText: '确认重置', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  const prepared = prepareConfigForm({
    currentContent: templateContent.value,
    templateContent: templateContent.value,
    form: configForm.value
  })
  formValues.value = prepared.values
  formIssues.value = ['已加载场景模板，保存后将替换原有损坏配置。']
  requiresNormalization.value = true
  editingBlocked.value = false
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

const confirmNormalization = async (): Promise<boolean> => {
  if (!requiresNormalization.value) return true
  try {
    await ElMessageBox.confirm(
      '保存后配置将按当前表单结构规范化，未声明字段会被移除，缺失或不兼容字段使用新版默认值。',
      '确认规范化配置',
      { type: 'warning', confirmButtonText: '确认保存', cancelButtonText: '取消' }
    )
    return true
  } catch {
    return false
  }
}

const save = async (confirmMerge: boolean) => {
  if (!scene.value) return
  let contentToSave = content.value
  if (configForm.value) {
    const errors = validateConfigForm(formValues.value, configForm.value)
    if (errors.length > 0) {
      ElMessage.error(errors[0])
      activeTab.value = 'form'
      return
    }
    if (!(await confirmNormalization())) return
    contentToSave = previewContent.value
  }

  saving.value = true
  try {
    const result = await ipc.invoke<SaveSceneConfigResult>(CUSTOM_SCENE_EVENTS.SAVE_CONFIG, {
      sceneId: scene.value.id,
      content: contentToSave
    })
    if (!result.success) throw new Error(result.error || '保存配置失败')
    if (confirmMerge) {
      const confirmResult = await ipc.invoke(CUSTOM_SCENE_EVENTS.CONFIRM_CONFIG, scene.value.id)
      if (!confirmResult.success) throw new Error(confirmResult.error || '确认配置失败')
    }
    content.value = contentToSave
    formIssues.value = []
    requiresNormalization.value = false
    ElMessage.success(result.data?.validationChecked ? '配置已保存，参数校验通过' : '配置已保存')
    emit('updated', scene.value.id)
    visible.value = false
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
  height: min(90vh, 940px);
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
  flex-shrink: 0;
  margin-bottom: 12px;
}

.issue-alert ul {
  max-height: 110px;
  margin: 6px 0 8px;
  padding-left: 20px;
  overflow: auto;
}

.config-tabs {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
}

.config-tabs :deep(.el-tabs__content),
.config-tabs :deep(.el-tab-pane) {
  min-height: 0;
  height: 100%;
}

.tab-scroll {
  height: 100%;
  overflow: auto;
}

.preview-pane {
  display: flex;
  height: 100%;
  min-height: 0;
  flex-direction: column;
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
  flex-shrink: 0;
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
