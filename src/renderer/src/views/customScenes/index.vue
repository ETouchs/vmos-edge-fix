<template>
  <div class="scene-window">
    <header class="window-header">
      <div class="window-title">
        <el-icon><MagicStick /></el-icon>
        <span>自定义场景</span>
      </div>
      <div class="window-controls">
        <button @click="ipc.minimize()">
          <el-icon><Minus /></el-icon>
        </button>
        <button @click="ipc.maximize()">
          <el-icon><FullScreen /></el-icon>
        </button>
        <button class="close" @click="ipc.close()">
          <el-icon><Close /></el-icon>
        </button>
      </div>
    </header>

    <main class="scene-content">
      <div class="toolbar">
        <div>
          <h1>场景板</h1>
          <p>导入 Python 自动化场景，并在多个运行中的云机上独立执行。</p>
        </div>
        <div class="toolbar-actions">
          <el-button :icon="Setting" @click="openPythonSettings">Python 环境</el-button>
          <el-button type="primary" :icon="Upload" @click="addDialogRef?.open()">
            导入场景
          </el-button>
        </div>
      </div>

      <el-empty v-if="!loading && scenes.length === 0" description="还没有导入自定义场景">
        <el-button type="primary" :icon="Upload" @click="addDialogRef?.open()">
          导入第一个场景
        </el-button>
      </el-empty>

      <div v-else v-loading="loading" class="scene-grid">
        <article v-for="scene in scenes" :key="scene.id" class="scene-card">
          <div class="card-main">
            <div class="scene-icon">
              <img
                v-if="iconMap[scene.id]"
                :src="iconMap[scene.id]"
                :alt="`${scene.displayName} 图标`"
              />
              <el-icon v-else><MagicStick /></el-icon>
            </div>
            <div class="scene-meta">
              <h3 :title="scene.displayName">{{ scene.displayName }}</h3>
              <p>{{ scene.description || '暂无场景说明' }}</p>
            </div>
            <el-dropdown trigger="click" @command="(command) => handleCardCommand(command, scene)">
              <el-button text circle :icon="MoreFilled" />
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="config">编辑配置</el-dropdown-item>
                  <el-dropdown-item command="environment">检测环境</el-dropdown-item>
                  <template v-for="resource in resourcesForScene(scene.id)" :key="resource.id">
                    <el-dropdown-item
                      v-if="resource.actions.includes('view')"
                      :command="`resource:view:${resource.id}`"
                      divided
                    >
                      查看{{ resource.name }}
                    </el-dropdown-item>
                    <el-dropdown-item
                      v-if="resource.actions.includes('import')"
                      :command="`resource:import:${resource.id}`"
                      :divided="!resource.actions.includes('view')"
                    >
                      导入{{ resource.name }}
                    </el-dropdown-item>
                    <el-dropdown-item
                      v-if="resource.actions.includes('export')"
                      :command="`resource:export:${resource.id}`"
                      :divided="
                        !resource.actions.includes('view') && !resource.actions.includes('import')
                      "
                    >
                      导出{{ resource.name }}
                    </el-dropdown-item>
                  </template>
                  <el-dropdown-item command="delete" divided>删除场景</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
          <div class="scene-tags">
            <el-tag size="small">v{{ scene.version }}</el-tag>
            <el-tag
              size="small"
              :type="environmentMap[scene.id]?.ok ? 'success' : 'danger'"
              :title="environmentMap[scene.id]?.message"
            >
              {{ environmentMap[scene.id]?.ok ? '环境正常' : '环境异常' }}
            </el-tag>
            <el-tag v-if="scene.configState === 'needs_merge'" size="small" type="warning">
              配置待合并
            </el-tag>
          </div>
          <div v-if="environmentMap[scene.id] && !environmentMap[scene.id]?.ok" class="env-message">
            {{ environmentMap[scene.id]?.message }}
            <div
              v-if="environmentMap[scene.id]?.installCommand"
              class="install-command scene-install-command"
            >
              <code>{{ environmentMap[scene.id]?.installCommand }}</code>
              <el-button
                text
                type="primary"
                size="small"
                @click.stop="copyInstallCommand(environmentMap[scene.id]?.installCommand || '')"
              >
                复制命令
              </el-button>
            </div>
          </div>
          <footer>
            <span>{{ scene.id }}</span>
            <el-button
              type="primary"
              :icon="VideoPlay"
              :loading="openingSceneId === scene.id"
              :disabled="scene.configState !== 'ready' || Boolean(openingSceneId)"
              @click="openRunDialog(scene)"
            >
              {{ openingSceneId === scene.id ? '加载中…' : '运行' }}
            </el-button>
          </footer>
        </article>
      </div>

      <section class="recent-section">
        <div class="section-title">
          <h2>最近执行</h2>
          <el-button text :icon="Refresh" @click="loadRuns">刷新</el-button>
        </div>
        <el-table :data="runs" height="230" empty-text="暂无执行记录">
          <el-table-column prop="sceneName" label="场景" min-width="160" />
          <el-table-column label="状态" width="110">
            <template #default="{ row }">
              <el-tag :type="runStatusType(row.status)">{{ runStatusText(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="total" label="容器数" width="90" />
          <el-table-column label="结果" width="180">
            <template #default="{ row }">
              成功 {{ row.success }} / 失败 {{ row.failed }} / 停止 {{ row.stopped }}
            </template>
          </el-table-column>
          <el-table-column label="开始时间" width="180">
            <template #default="{ row }">{{ formatTime(row.startTime) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="100" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="runDialogRef?.openExisting(row)"
                >查看</el-button
              >
            </template>
          </el-table-column>
        </el-table>
      </section>
    </main>

    <AddSceneDialog ref="addDialogRef" @success="handleSceneImported" />
    <SceneConfigDialog ref="configDialogRef" @updated="loadScenes" />
    <SceneRunDialog ref="runDialogRef">
      <template #runtime-form="{ scene, register }">
        <SceneRuntimeFormHost :key="scene.id" :scene="scene" :register="register" />
      </template>
    </SceneRunDialog>
    <SceneResourceDialog ref="resourceDialogRef" />

    <vmos-dialog v-model="pythonDialogVisible" title="Python 环境" width="620px">
      <el-form label-position="top">
        <el-form-item label="Python 可执行文件">
          <el-input
            v-model="pythonPath"
            placeholder="留空时自动检测 python3、python 或 Windows py"
            @input="clearPythonResults"
          >
            <template #append><el-button @click="selectPython">浏览</el-button></template>
          </el-input>
        </el-form-item>
      </el-form>
      <el-alert
        title="客户端只检测环境，不会自动执行依赖安装命令。"
        type="info"
        :closable="false"
        show-icon
      />
      <section v-loading="checkingPython" class="python-results">
        <template v-if="pythonEnvironment">
          <el-alert
            :title="pythonEnvironment.message"
            :type="pythonEnvironment.ok ? 'success' : 'error'"
            :closable="false"
            show-icon
          />
          <el-descriptions class="python-summary" :column="2" border>
            <el-descriptions-item label="Python">
              {{ pythonEnvironment.pythonVersion || '未检测到' }}
            </el-descriptions-item>
            <el-descriptions-item label="pip">
              <el-tag size="small" :type="pythonEnvironment.pipAvailable ? 'success' : 'danger'">
                {{
                  pythonEnvironment.pipAvailable
                    ? `可用${pythonEnvironment.pipVersion ? ` · ${pythonEnvironment.pipVersion}` : ''}`
                    : '不可用'
                }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="解释器路径" :span="2">
              <span class="path-value">{{ pythonEnvironment.pythonPath || '--' }}</span>
            </el-descriptions-item>
          </el-descriptions>

          <div class="scene-check-title">场景依赖</div>
          <el-empty
            v-if="scenes.length === 0"
            :image-size="54"
            description="暂无已导入场景，无需检测场景依赖"
          />
          <div v-else class="scene-check-list">
            <div v-for="item in pythonSceneResults" :key="item.scene.id" class="scene-check-item">
              <div class="scene-check-header">
                <div>
                  <strong>{{ item.scene.displayName }}</strong>
                  <span>需要 Python {{ item.status.pythonRequirement }}</span>
                </div>
                <el-tag :type="item.status.ok ? 'success' : 'danger'" size="small">
                  {{ item.status.ok ? '依赖正常' : '依赖异常' }}
                </el-tag>
              </div>
              <p>{{ item.status.message }}</p>
              <div v-if="!item.status.ok && item.status.installCommand" class="install-command">
                <code>{{ item.status.installCommand }}</code>
                <el-button
                  text
                  type="primary"
                  @click="copyInstallCommand(item.status.installCommand)"
                >
                  复制命令
                </el-button>
              </div>
            </div>
          </div>
        </template>
        <el-empty
          v-else-if="!checkingPython"
          :image-size="54"
          description="点击“保存并检测”查看环境状态"
        />
      </section>
      <template #footer>
        <el-button @click="pythonDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingPython" @click="savePython">保存并检测</el-button>
        <el-button v-if="pythonEnvironment" @click="pythonDialogVisible = false">完成</el-button>
      </template>
    </vmos-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Close,
  FullScreen,
  MagicStick,
  Minus,
  MoreFilled,
  Refresh,
  Setting,
  Upload,
  VideoPlay
} from '@element-plus/icons-vue'
import { ipc } from '@renderer/core/ipc'
import { SHARED_EVENTS } from '@shared/ipc/shared.types'
import {
  CUSTOM_SCENE_EVENTS,
  type CustomSceneRecord,
  type PythonEnvironmentStatus,
  type SceneEnvironmentStatus,
  type SceneResourceManifest,
  type SceneRunRecord,
  type SceneRunStatus
} from '@shared/ipc/customScene.types'
import AddSceneDialog from './components/AddSceneDialog.vue'
import SceneConfigDialog from './components/SceneConfigDialog.vue'
import SceneRunDialog from './components/SceneRunDialog.vue'
import SceneRuntimeFormHost from '@renderer/components/vmos_scripts/SceneRuntimeFormHost.vue'
import SceneResourceDialog from './components/SceneResourceDialog.vue'

defineOptions({ name: 'CustomScenes' })

const loading = ref(false)
const scenes = ref<CustomSceneRecord[]>([])
const runs = ref<SceneRunRecord[]>([])
const environmentMap = reactive<Record<string, SceneEnvironmentStatus | undefined>>({})
const iconMap = reactive<Record<string, string | undefined>>({})
const resourceMap = reactive<Record<string, SceneResourceManifest[] | undefined>>({})
const addDialogRef = ref<InstanceType<typeof AddSceneDialog>>()
const configDialogRef = ref<InstanceType<typeof SceneConfigDialog>>()
const runDialogRef = ref<InstanceType<typeof SceneRunDialog>>()
const resourceDialogRef = ref<InstanceType<typeof SceneResourceDialog>>()
const openingSceneId = ref<string>()
const pythonDialogVisible = ref(false)
const pythonPath = ref('')
const savingPython = ref(false)
const checkingPython = ref(false)
const pythonEnvironment = ref<PythonEnvironmentStatus>()
const pythonSceneResults = ref<Array<{ scene: CustomSceneRecord; status: SceneEnvironmentStatus }>>(
  []
)

const loadScenes = async () => {
  loading.value = true
  try {
    const result = await ipc.invoke<CustomSceneRecord[]>(CUSTOM_SCENE_EVENTS.LIST)
    if (!result.success) throw new Error(result.error || '读取场景失败')
    scenes.value = result.data || []
    await Promise.all(
      scenes.value.flatMap((scene) => [
        checkEnvironment(scene.id, false),
        loadIcon(scene.id),
        loadResources(scene.id)
      ])
    )
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : String(error))
  } finally {
    loading.value = false
  }
}

const loadIcon = async (sceneId: string) => {
  const result = await ipc.invoke<string>(CUSTOM_SCENE_EVENTS.GET_ICON, sceneId)
  iconMap[sceneId] = result.success ? result.data || '' : ''
}

const loadResources = async (sceneId: string) => {
  const result = await ipc.invoke<SceneResourceManifest[]>(
    CUSTOM_SCENE_EVENTS.LIST_RESOURCES,
    sceneId
  )
  resourceMap[sceneId] = result.success ? result.data || [] : []
}

const resourcesForScene = (sceneId: string) => resourceMap[sceneId] || []

const loadRuns = async () => {
  const result = await ipc.invoke<SceneRunRecord[]>(CUSTOM_SCENE_EVENTS.LIST_RUNS)
  if (result.success) runs.value = result.data || []
}

const openRunDialog = async (scene: CustomSceneRecord) => {
  if (openingSceneId.value) return
  openingSceneId.value = scene.id
  try {
    await runDialogRef.value?.open(scene)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : String(error))
  } finally {
    openingSceneId.value = undefined
  }
}

const checkEnvironment = async (sceneId: string, notify = true) => {
  const result = await ipc.invoke<SceneEnvironmentStatus>(
    CUSTOM_SCENE_EVENTS.CHECK_ENVIRONMENT,
    sceneId
  )
  if (result.success && result.data) {
    environmentMap[sceneId] = result.data
    if (notify) {
      result.data.ok
        ? ElMessage.success(result.data.message)
        : ElMessage.warning(result.data.message)
    }
  }
}

const handleSceneImported = async () => {
  await loadScenes()
  await loadRuns()
}

const handleCardCommand = async (command: string, scene: CustomSceneRecord) => {
  if (command === 'config') {
    configDialogRef.value?.open(scene)
    return
  }
  if (command === 'environment') {
    await checkEnvironment(scene.id)
    return
  }
  if (command.startsWith('resource:')) {
    const [, action, resourceId] = command.split(':')
    const resource = resourcesForScene(scene.id).find((item) => item.id === resourceId)
    if (!resource) {
      ElMessage.error('场景资源声明不存在或已经更新')
      return
    }
    if (action === 'view') {
      await resourceDialogRef.value?.open(scene, resource)
      return
    }
    if (action === 'import') {
      const selected = await ipc.invoke<string>(SHARED_EVENTS.SELECT_FILE, {
        properties: ['openFile'],
        filters: [{ name: resource.name, extensions: resource.extensions }]
      })
      if (!selected.success || !selected.data) return
      try {
        await ElMessageBox.confirm(
          `导入${resource.name}将由场景 Hook 读取当前配置并处理所选文件，可能覆盖现有${resource.name}。`,
          `确认导入${resource.name}`,
          { type: 'warning' }
        )
        const imported = await ipc.invoke<void>(CUSTOM_SCENE_EVENTS.IMPORT_RESOURCE, {
          sceneId: scene.id,
          resourceId: resource.id,
          filePath: selected.data
        })
        if (!imported.success) {
          throw new Error(imported.error || `导入${resource.name}失败`)
        }
        ElMessage.success(`${resource.name}导入成功`)
      } catch (error) {
        if (error !== 'cancel' && error !== 'close') {
          ElMessage.error(error instanceof Error ? error.message : String(error))
        }
      }
      return
    }
    if (action === 'export') {
      const exported = await ipc.invoke<string>(CUSTOM_SCENE_EVENTS.EXPORT_RESOURCE, {
        sceneId: scene.id,
        resourceId: resource.id
      })
      if (!exported.success) {
        ElMessage.error(exported.error || `导出${resource.name}失败`)
      } else if (exported.data) {
        ElMessage.success(`${resource.name}已导出到 ${exported.data}`)
      }
      return
    }
  }
  if (command === 'delete') {
    try {
      await ElMessageBox.confirm(
        `删除场景“${scene.displayName}”会同时删除用户配置和场景资源，历史日志仍会保留。`,
        '确认删除',
        { type: 'warning' }
      )
      const result = await ipc.invoke<void>(CUSTOM_SCENE_EVENTS.DELETE, scene.id)
      if (!result.success) throw new Error(result.error || '删除场景失败')
      ElMessage.success('场景已删除')
      await loadScenes()
    } catch (error) {
      if (error !== 'cancel' && error !== 'close') {
        ElMessage.error(error instanceof Error ? error.message : String(error))
      }
    }
  }
}

const openPythonSettings = async () => {
  const result = await ipc.invoke<string>(CUSTOM_SCENE_EVENTS.GET_PYTHON_CONFIG)
  pythonPath.value = result.data || ''
  pythonDialogVisible.value = true
  await detectPythonEnvironment()
}

const selectPython = async () => {
  const result = await ipc.invoke<string>(SHARED_EVENTS.SELECT_FILE, {
    properties: ['openFile']
  })
  if (result.success && result.data) {
    pythonPath.value = result.data
    clearPythonResults()
  }
}

const clearPythonResults = () => {
  pythonEnvironment.value = undefined
  pythonSceneResults.value = []
}

const detectPythonEnvironment = async (): Promise<boolean> => {
  clearPythonResults()
  checkingPython.value = true
  try {
    const pythonResult = await ipc.invoke<PythonEnvironmentStatus>(
      CUSTOM_SCENE_EVENTS.CHECK_PYTHON_ENVIRONMENT
    )
    if (!pythonResult.success || !pythonResult.data) {
      throw new Error(pythonResult.error || 'Python 环境检测失败')
    }
    pythonEnvironment.value = pythonResult.data

    const results = await Promise.all(
      scenes.value.map(async (scene) => {
        const result = await ipc.invoke<SceneEnvironmentStatus>(
          CUSTOM_SCENE_EVENTS.CHECK_ENVIRONMENT,
          scene.id
        )
        if (!result.success || !result.data) {
          return {
            scene,
            status: {
              ok: false,
              pythonPath: pythonEnvironment.value?.pythonPath || '',
              pythonVersion: pythonEnvironment.value?.pythonVersion || '',
              pythonRequirement: '--',
              pipAvailable: pythonEnvironment.value?.pipAvailable || false,
              dependenciesReady: false,
              message: result.error || '场景依赖检测失败',
              installCommand: ''
            }
          }
        }
        environmentMap[scene.id] = result.data
        return { scene, status: result.data }
      })
    )
    pythonSceneResults.value = results
    return true
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    pythonEnvironment.value = {
      ok: false,
      pythonPath: pythonPath.value,
      pythonVersion: '',
      pipAvailable: false,
      pipVersion: '',
      message
    }
    ElMessage.error(message)
    return false
  } finally {
    checkingPython.value = false
  }
}

const savePython = async () => {
  savingPython.value = true
  try {
    const result = await ipc.invoke<void>(CUSTOM_SCENE_EVENTS.SET_PYTHON_CONFIG, pythonPath.value)
    if (!result.success) throw new Error(result.error || '保存 Python 路径失败')
    const detected = await detectPythonEnvironment()
    if (!detected) return
    if (pythonEnvironment.value?.ok) {
      ElMessage.success('Python 设置已保存，环境检测完成')
    } else {
      ElMessage.warning('Python 设置已保存，但环境检测未通过')
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    pythonEnvironment.value = {
      ok: false,
      pythonPath: pythonPath.value,
      pythonVersion: '',
      pipAvailable: false,
      pipVersion: '',
      message
    }
    pythonSceneResults.value = []
    ElMessage.error(message)
  } finally {
    savingPython.value = false
  }
}

const copyInstallCommand = async (command: string) => {
  try {
    await navigator.clipboard.writeText(command)
    ElMessage.success('安装命令已复制')
  } catch {
    ElMessage.error('复制失败，请手动选择命令复制')
  }
}

const runStatusText = (status: SceneRunStatus) =>
  ({
    queued: '排队',
    running: '运行中',
    completed: '已完成',
    stopped: '已停止',
    interrupted: '意外中断'
  })[status]
const runStatusType = (status: SceneRunStatus) => {
  if (status === 'completed') return 'success'
  if (status === 'interrupted') return 'danger'
  if (status === 'running') return 'primary'
  return 'info'
}
const formatTime = (value: number) => (value ? new Date(value).toLocaleString() : '--')

const stopRunUpdate = ipc.on<SceneRunRecord>(CUSTOM_SCENE_EVENTS.RUN_UPDATED, (run) => {
  const index = runs.value.findIndex((item) => item.id === run.id)
  if (index >= 0) runs.value[index] = run
  else runs.value.unshift(run)
})

onMounted(async () => {
  document.title = 'VMOS Edge - 自定义场景'
  await Promise.all([loadScenes(), loadRuns()])
})
onUnmounted(stopRunUpdate)
</script>

<style scoped>
.scene-window {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: var(--el-bg-color-page);
}
.window-header {
  height: 44px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--el-border-color-lighter);
  background: var(--el-bg-color);
  -webkit-app-region: drag;
}
.window-title {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-left: 16px;
  font-weight: 600;
}
.window-controls {
  height: 100%;
  display: flex;
  -webkit-app-region: no-drag;
}
.window-controls button {
  width: 46px;
  border: 0;
  background: transparent;
  color: var(--el-text-color-primary);
  cursor: pointer;
}
.window-controls button:hover {
  background: var(--el-fill-color);
}
.window-controls .close:hover {
  background: #e81123;
  color: white;
}
.scene-content {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}
.toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 20px;
}
.toolbar h1 {
  font-size: 22px;
}
.toolbar p {
  margin-top: 6px;
  color: var(--el-text-color-secondary);
}
.toolbar-actions {
  display: flex;
  gap: 10px;
}
.scene-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
  gap: 16px;
  min-height: 180px;
}
.scene-card {
  display: flex;
  min-height: 220px;
  flex-direction: column;
  padding: 18px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  background: var(--el-bg-color);
  box-shadow: var(--el-box-shadow-light);
}
.card-main {
  display: grid;
  grid-template-columns: 48px 1fr 32px;
  align-items: start;
  gap: 12px;
}
.scene-icon {
  width: 48px;
  height: 48px;
  display: grid;
  place-items: center;
  border-radius: 10px;
  background: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
  font-size: 24px;
}
.scene-icon img {
  width: 100%;
  height: 100%;
  border-radius: inherit;
  object-fit: cover;
}
.scene-meta {
  min-width: 0;
}
.scene-meta h3 {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.scene-meta p {
  height: 38px;
  margin-top: 5px;
  overflow: hidden;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 19px;
}
.scene-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 16px;
}
.env-message {
  margin-top: 10px;
  color: var(--el-color-danger);
  font-size: 12px;
}
.scene-card footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: auto;
  padding-top: 16px;
}
.scene-card footer > span {
  color: var(--el-text-color-placeholder);
  font-size: 11px;
}
.recent-section {
  margin-top: 28px;
  padding: 18px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  background: var(--el-bg-color);
}
.python-results {
  min-height: 116px;
  margin-top: 16px;
}
.python-summary {
  margin-top: 12px;
}
.path-value {
  word-break: break-all;
}
.scene-check-title {
  margin: 18px 0 10px;
  font-weight: 600;
}
.scene-check-list {
  display: flex;
  max-height: 260px;
  flex-direction: column;
  gap: 10px;
  overflow-y: auto;
}
.scene-check-item {
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
}
.scene-check-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.scene-check-header span {
  display: block;
  margin-top: 3px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.scene-check-item p {
  margin-top: 8px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.install-command {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--el-fill-color-light);
}
.install-command code {
  min-width: 0;
  flex: 1;
  overflow-wrap: anywhere;
  font-size: 11px;
}
.scene-install-command {
  align-items: flex-start;
  color: var(--el-text-color-secondary);
}
.scene-install-command .el-button {
  flex: 0 0 auto;
}
.section-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.section-title h2 {
  font-size: 17px;
}
</style>
