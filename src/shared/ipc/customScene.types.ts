import type { DeviceState } from './data.types'

export const CUSTOM_SCENE_EVENTS = {
  LIST: 'customScene:list',
  IMPORT: 'customScene:import',
  DELETE: 'customScene:delete',
  READ_CONFIG: 'customScene:readConfig',
  READ_CONFIG_TEMPLATE: 'customScene:readConfigTemplate',
  READ_PENDING_CONFIG: 'customScene:readPendingConfig',
  SAVE_CONFIG: 'customScene:saveConfig',
  CONFIRM_CONFIG: 'customScene:confirmConfig',
  GET_ICON: 'customScene:getIcon',
  LIST_RESOURCES: 'customScene:listResources',
  IMPORT_RESOURCE: 'customScene:importResource',
  EXPORT_RESOURCE: 'customScene:exportResource',
  VIEW_RESOURCE: 'customScene:viewResource',
  CHECK_ENVIRONMENT: 'customScene:checkEnvironment',
  CHECK_PYTHON_ENVIRONMENT: 'customScene:checkPythonEnvironment',
  GET_PYTHON_CONFIG: 'customScene:getPythonConfig',
  SET_PYTHON_CONFIG: 'customScene:setPythonConfig',
  LOAD_RUN_FORM_DATA: 'customScene:loadRunFormData',
  START_RUN: 'customScene:startRun',
  STOP_RUN: 'customScene:stopRun',
  STOP_TASK: 'customScene:stopTask',
  LIST_RUNS: 'customScene:listRuns',
  LIST_TASKS: 'customScene:listTasks',
  READ_LOG: 'customScene:readLog',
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
  resourceHook: string | null
  validationHook: string | null
  resources: SceneResourceManifest[]
  configForm: SceneConfigFormManifest | null
}

export type SceneConfigFieldType = 'string' | 'integer' | 'number' | 'boolean' | 'number_range'

export type SceneConfigFieldWidget =
  | 'text'
  | 'password'
  | 'url'
  | 'path'
  | 'number'
  | 'switch'
  | 'select'
  | 'number_range'

export interface SceneConfigFieldOption {
  label: string
  value: string | number
}

export interface SceneConfigFormField {
  path: string
  label: string
  description: string
  type: SceneConfigFieldType
  widget: SceneConfigFieldWidget
  nullable: boolean
  minimum: number | null
  maximum: number | null
  step: number | null
  unit: string
  placeholder: string
  options: SceneConfigFieldOption[]
}

export interface SceneConfigFormGroup {
  id: string
  label: string
  description: string
  fields: SceneConfigFormField[]
}

export interface SceneConfigFormManifest {
  schemaVersion: 1
  groups: SceneConfigFormGroup[]
}

export interface SceneResourceViewerColumn {
  key: string
  label: string
}

export interface SceneResourceManifest {
  id: string
  name: string
  description: string
  extensions: string[]
  actions: Array<'view' | 'import' | 'export'>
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

export interface SaveSceneConfigResult {
  validationChecked: boolean
}

export interface SceneResourcePayload {
  sceneId: string
  resourceId: string
}

export interface ImportSceneResourcePayload extends SceneResourcePayload {
  filePath: string
}

export interface ViewSceneResourcePayload extends SceneResourcePayload {
  page: number
  pageSize: number
}

export interface SceneResourceView {
  resource: SceneResourceManifest
  columns: SceneResourceViewerColumn[]
  rows: Array<Record<string, string | number | null>>
  total: number
  page: number
  pageSize: number
}

export interface StartSceneRunPayload {
  sceneId: string
  devices: SceneRunDevicePayload[]
  concurrency: number
  requestTimeout: number
  keepScreenshots: boolean
  screenshotStoragePath?: string
  runtimeParameters?: Record<string, unknown>
}

export interface LoadSceneRunFormDataPayload {
  sceneId: string
}

export interface SceneRunFormCountry {
  code: string
  name: string
}

export interface SceneRunFormData {
  balance: string
  service: {
    code: string
    name: string
  }
  countries: SceneRunFormCountry[]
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
