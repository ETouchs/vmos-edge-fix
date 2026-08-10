import { handle, on } from '../IpcBus'
import {
  CUSTOM_SCENE_EVENTS,
  type CustomSceneRecord,
  type ImportScenePayload,
  type ImportSceneResourcePayload,
  type LoadSceneRunFormDataPayload,
  type PythonEnvironmentStatus,
  type ReadSceneLogPayload,
  type SaveSceneConfigPayload,
  type SaveSceneConfigResult,
  type SceneEnvironmentStatus,
  type SceneResourceManifest,
  type SceneResourcePayload,
  type SceneResourceView,
  type SceneRunRecord,
  type SceneRunFormData,
  type SceneRunTaskRecord,
  type StartSceneRunPayload,
  type ViewSceneResourcePayload
} from '@shared/ipc/customScene.types'
import { customSceneManager, sceneProcessManager } from '../../store/managers'
import { logger } from '../../logger'
import { windowManager } from '../../window/WindowManager'

/** 注册自定义场景导入、配置、运行与日志 IPC。 */
export function registerCustomSceneHandlers(): void {
  on(CUSTOM_SCENE_EVENTS.OPEN_WINDOW, () => {
    const mainWindow = windowManager.mainWindow
    if (!mainWindow || mainWindow.isDestroyed()) throw new Error('主窗口不存在')
    const baseUrl = mainWindow.webContents.getURL().split('#')[0].split('?')[0]
    windowManager.createSceneWindow(baseUrl)
  })

  handle<void, CustomSceneRecord[]>(CUSTOM_SCENE_EVENTS.LIST, async () => ({
    success: true,
    data: customSceneManager.listScenes()
  }))

  handle<ImportScenePayload, CustomSceneRecord>(CUSTOM_SCENE_EVENTS.IMPORT, async (payload) => ({
    success: true,
    data: await customSceneManager.importScene(payload)
  }))

  handle<string, void>(CUSTOM_SCENE_EVENTS.DELETE, async (sceneId) => {
    if (sceneProcessManager.hasActiveScene(sceneId)) {
      throw new Error('场景仍有执行任务，停止后才能删除')
    }
    customSceneManager.deleteScene(sceneId)
    return { success: true }
  })

  handle<string, string>(CUSTOM_SCENE_EVENTS.READ_CONFIG, async (sceneId) => ({
    success: true,
    data: customSceneManager.readConfig(sceneId)
  }))

  handle<string, string>(CUSTOM_SCENE_EVENTS.READ_CONFIG_TEMPLATE, async (sceneId) => ({
    success: true,
    data: customSceneManager.readConfigTemplate(sceneId)
  }))

  handle<string, string>(CUSTOM_SCENE_EVENTS.READ_PENDING_CONFIG, async (sceneId) => ({
    success: true,
    data: customSceneManager.readPendingConfig(sceneId)
  }))

  handle<string, string>(CUSTOM_SCENE_EVENTS.GET_ICON, async (sceneId) => ({
    success: true,
    data: customSceneManager.getIconDataUrl(sceneId)
  }))

  handle<string, SceneResourceManifest[]>(CUSTOM_SCENE_EVENTS.LIST_RESOURCES, async (sceneId) => ({
    success: true,
    data: customSceneManager.listResources(sceneId)
  }))

  handle<ImportSceneResourcePayload, void>(CUSTOM_SCENE_EVENTS.IMPORT_RESOURCE, async (payload) => {
    await customSceneManager.importResource(payload)
    return { success: true }
  })

  handle<SceneResourcePayload, string>(CUSTOM_SCENE_EVENTS.EXPORT_RESOURCE, async (payload) => ({
    success: true,
    data: await customSceneManager.exportResource(payload)
  }))

  handle<ViewSceneResourcePayload, SceneResourceView>(
    CUSTOM_SCENE_EVENTS.VIEW_RESOURCE,
    async (payload) => ({
      success: true,
      data: await customSceneManager.viewResource(payload)
    })
  )

  handle<SaveSceneConfigPayload, SaveSceneConfigResult>(
    CUSTOM_SCENE_EVENTS.SAVE_CONFIG,
    async (payload) => {
      await customSceneManager.saveConfigWithValidation(payload.sceneId, payload.content)
      return {
        success: true,
        data: { validationChecked: true }
      }
    }
  )

  handle<string, CustomSceneRecord>(CUSTOM_SCENE_EVENTS.CONFIRM_CONFIG, async (sceneId) => ({
    success: true,
    data: customSceneManager.confirmConfig(sceneId)
  }))

  handle<string, SceneEnvironmentStatus>(
    CUSTOM_SCENE_EVENTS.CHECK_ENVIRONMENT,
    async (sceneId) => ({
      success: true,
      data: await customSceneManager.checkEnvironment(sceneId)
    })
  )

  handle<void, PythonEnvironmentStatus>(CUSTOM_SCENE_EVENTS.CHECK_PYTHON_ENVIRONMENT, async () => ({
    success: true,
    data: customSceneManager.checkPythonEnvironment()
  }))

  handle<void, string>(CUSTOM_SCENE_EVENTS.GET_PYTHON_CONFIG, async () => ({
    success: true,
    data: customSceneManager.getPythonPath()
  }))

  handle<string, void>(CUSTOM_SCENE_EVENTS.SET_PYTHON_CONFIG, async (pythonPath) => {
    customSceneManager.setPythonPath(pythonPath)
    return { success: true }
  })

  handle<LoadSceneRunFormDataPayload, SceneRunFormData>(
    CUSTOM_SCENE_EVENTS.LOAD_RUN_FORM_DATA,
    async (payload) => ({
      success: true,
      data: await customSceneManager.loadRunFormData(String(payload.sceneId || ''))
    })
  )

  handle<StartSceneRunPayload, SceneRunRecord>(CUSTOM_SCENE_EVENTS.START_RUN, async (payload) => ({
    success: true,
    data: await sceneProcessManager.startRun(payload)
  }))

  handle<string, void>(CUSTOM_SCENE_EVENTS.STOP_RUN, async (runId) => {
    sceneProcessManager.stopRun(runId)
    return { success: true }
  })

  handle<string, void>(CUSTOM_SCENE_EVENTS.STOP_TASK, async (taskId) => {
    sceneProcessManager.stopTask(taskId)
    return { success: true }
  })

  handle<void, SceneRunRecord[]>(CUSTOM_SCENE_EVENTS.LIST_RUNS, async () => ({
    success: true,
    data: sceneProcessManager.listRuns()
  }))

  handle<string, SceneRunTaskRecord[]>(CUSTOM_SCENE_EVENTS.LIST_TASKS, async (runId) => ({
    success: true,
    data: sceneProcessManager.listTasks(runId)
  }))

  handle<ReadSceneLogPayload, string>(CUSTOM_SCENE_EVENTS.READ_LOG, async (payload) => ({
    success: true,
    data: sceneProcessManager.readLog(payload)
  }))

  handle<string, void>(CUSTOM_SCENE_EVENTS.OPEN_LOG_DIRECTORY, async (taskId) => {
    sceneProcessManager.openLogDirectory(taskId)
    return { success: true }
  })

  logger.info('[CustomSceneHandler] 自定义场景处理器已注册')
}
