import type { DeviceState } from './data.types'

export const CUSTOM_SCENE_EVENTS = {
  LIST: 'customScene:list',
  IMPORT: 'customScene:import',
  DELETE: 'customScene:delete',
  READ_CONFIG: 'customScene:readConfig',
  READ_PENDING_CONFIG: 'customScene:readPendingConfig',
  SAVE_CONFIG: 'customScene:saveConfig',
  CONFIRM_CONFIG: 'customScene:confirmConfig',
  GET_ICON: 'customScene:getIcon',
  CHECK_ENVIRONMENT: 'customScene:checkEnvironment',
  CHECK_PYTHON_ENVIRONMENT: 'customScene:checkPythonEnvironment',
  GET_PYTHON_CONFIG: 'customScene:getPythonConfig',
  SET_PYTHON_CONFIG: 'customScene:setPythonConfig',
  START_RUN: 'customScene:startRun',
  STOP_RUN: 'customScene:stopRun',
  STOP_TASK: 'customScene:stopTask',
  LIST_RUNS: 'customScene:listRuns',
  LIST_TASKS: 'customScene:listTasks',
  READ_LOG: 'customScene:readLog',
  EXPORT_LOG: 'customScene:exportLog',
  OPEN_LOG_DIRECTORY: 'customScene:openLogDirectory',
  OPEN_WINDOW: 'customScene:openWindow',
  RUN_UPDATED: 'customScene:runUpdated',
  TASK_UPDATED: 'customScene:taskUpdated',
  LOG_APPENDED: 'customScene:logAppended'
} as const

export interface SceneManifest {
  schemaVersion: number
  id: string
  name: string
  description: string
  version: string
  sdkVersion: string
  configVersion: number
  python: string
  entry: string
  configTemplate: string
  requirements: string
  icon: string | null
  requestTimeoutDefault: number
}

export type SceneConfigState = 'ready' | 'needs_merge'

export interface CustomSceneRecord {
  id: string
  displayName: string
  description: string
  version: string
  sdkVersion: string
  configVersion: number
  manifest: string
  installPath: string
  configPath: string
  configState: SceneConfigState
  createTime: number
  updateTime: number
}

export type SceneTaskStatus =
  | 'queued'
  | 'running'
  | 'success'
  | 'failed'
  | 'stopped'
  | 'interrupted'

export type SceneRunStatus = 'queued' | 'running' | 'completed' | 'stopped' | 'interrupted'

export interface SceneRunRecord {
  id: string
  sceneId: string
  sceneName: string
  status: SceneRunStatus
  concurrency: number
  requestTimeout: number
  total: number
  success: number
  failed: number
  stopped: number
  startTime: number
  endTime: number
}

export interface SceneRunTaskRecord {
  id: string
  runId: string
  sceneId: string
  deviceId: string
  deviceName: string
  deviceHost: string
  status: SceneTaskStatus
  pid: number
  exitCode: number | null
  error: string
  logPath: string
  queueIndex: number
  startTime: number
  endTime: number
}

export interface SceneEnvironmentStatus {
  ok: boolean
  pythonPath: string
  pythonVersion: string
  pythonRequirement: string
  pipAvailable: boolean
  dependenciesReady: boolean
  message: string
  installCommand: string
}

export interface PythonEnvironmentStatus {
  ok: boolean
  pythonPath: string
  pythonVersion: string
  pipAvailable: boolean
  pipVersion: string
  message: string
}

export interface ImportScenePayload {
  filePath: string
  allowReinstall?: boolean
}

export interface SaveSceneConfigPayload {
  sceneId: string
  content: string
}

export interface StartSceneRunPayload {
  sceneId: string
  devices: SceneRunDevicePayload[]
  concurrency: number
  requestTimeout: number
}

export interface SceneRunDevicePayload {
  id: string
  user_name: string
  host_ip: string
  state: DeviceState
}

export interface SceneLogChunk {
  taskId: string
  stream: 'stdout' | 'stderr' | 'system'
  text: string
  sequence: number
}

export interface ReadSceneLogPayload {
  taskId: string
  tailBytes?: number
}
