import { app, shell } from 'electron'
import fs from 'fs'
import path from 'path'
import { ChildProcess, spawn, spawnSync } from 'child_process'
import crypto from 'crypto'
import { BaseManager } from './BaseManager'
import { CustomSceneManager } from './CustomSceneManager'
import { SceneRunDao, SceneRunTaskDao } from '../../dao/CustomSceneDao'
import { broadcast } from '../../ipc/IpcBus'
import { logger } from '../../logger'
import { CONFIG_KEYS } from '@shared/constant'
import { DeviceState } from '@shared/ipc/data.types'
import {
  CUSTOM_SCENE_EVENTS,
  type ReadSceneLogPayload,
  type SceneLogChunk,
  type SceneRunRecord,
  type SceneRunTaskRecord,
  type StartSceneRunPayload
} from '@shared/ipc/customScene.types'
import type { ConfigManager } from './ConfigManager'
import { serializeSceneRuntimeParameters } from '@shared/utils/sceneRuntimeParameters'

const LOG_RETENTION_MS = 30 * 24 * 60 * 60 * 1000
const LOG_MAX_TOTAL_BYTES = 500 * 1024 * 1024
const DEFAULT_TAIL_BYTES = 1024 * 1024
const SCREENSHOT_STORAGE_ENV = 'VMOS_SCENE_SCREENSHOT_DIR'
const RUNTIME_PARAMETERS_ENV = 'VMOS_SCENE_RUNTIME_PARAMETERS'

interface RunningProcess {
  child: ChildProcess
  logStream: fs.WriteStream
  finalized: boolean
}

interface ActiveRun {
  record: SceneRunRecord
  queuedTaskIds: string[]
  running: Map<string, RunningProcess>
  stopping: boolean
  screenshotStorageRoot: string | null
  runtimeParameters: string | null
}

/**
 * 负责 Python 场景的并发调度、进程生命周期、状态持久化和日志流。
 */
export class SceneProcessManager extends BaseManager {
  private readonly runDao: SceneRunDao
  private readonly taskDao: SceneRunTaskDao
  private readonly activeRuns = new Map<string, ActiveRun>()
  private readonly logSequence = new Map<string, number>()
  private readonly logsRoot: string

  constructor(
    private readonly sceneManager: CustomSceneManager,
    private readonly configManager?: ConfigManager
  ) {
    super()
    this.runDao = new SceneRunDao(this.dbInstance)
    this.taskDao = new SceneRunTaskDao(this.dbInstance)
    this.logsRoot = path.join(app.getPath('userData'), 'vmosedge', 'custom-scene-logs')
    fs.mkdirSync(this.logsRoot, { recursive: true })
    this.taskDao.markActiveInterrupted(Date.now())
    this.cleanupLogs()
  }

  public hasActiveTasks(): boolean {
    return [...this.activeRuns.values()].some(
      (run) => run.queuedTaskIds.length > 0 || run.running.size > 0
    )
  }

  public hasActiveScene(sceneId: string): boolean {
    return [...this.activeRuns.values()].some(
      (run) =>
        run.record.sceneId === sceneId && (run.queuedTaskIds.length > 0 || run.running.size > 0)
    )
  }

  public listRuns(): SceneRunRecord[] {
    return this.runDao.getRecent()
  }

  public listTasks(runId: string): SceneRunTaskRecord[] {
    return this.taskDao.getByRunId(runId)
  }

  public async startRun(payload: StartSceneRunPayload): Promise<SceneRunRecord> {
    const scene = this.sceneManager.getScene(payload.sceneId)
    if (scene.configState !== 'ready') throw new Error('场景配置仍待合并，暂时不能执行')
    const manifest = this.sceneManager.getManifest(scene)
    if (manifest.validationHook) await this.sceneManager.validateConfig(scene.id)
    const environment = await this.sceneManager.checkEnvironment(scene.id)
    if (!environment.ok) throw new Error(environment.message)

    const concurrency = Math.floor(Number(payload.concurrency))
    const requestTimeout = Number(payload.requestTimeout)
    if (!Number.isInteger(concurrency) || concurrency < 1 || concurrency > 20) {
      throw new Error('并发上限必须是 1 到 20 的整数')
    }
    if (!Number.isFinite(requestTimeout) || requestTimeout <= 0 || requestTimeout > 86_400) {
      throw new Error('请求超时必须在 0 到 86400 秒之间')
    }

    const seen = new Set<string>()
    const devices = payload.devices.filter((device) => {
      const deviceId = String(device.id || '').trim()
      if (!deviceId || seen.has(deviceId)) return false
      seen.add(deviceId)
      return true
    })
    if (devices.length === 0) throw new Error('请选择执行的容器')
    for (const device of devices) {
      if (device.state !== DeviceState.StateRunning) {
        throw new Error(`容器 ${device.user_name || device.id} 当前不是运行状态`)
      }
      if (!String(device.host_ip || '').trim()) {
        throw new Error(`容器 ${device.user_name || device.id} 缺少主机地址`)
      }
    }

    const screenshotStorageRoot =
      payload.keepScreenshots === true
        ? this.prepareScreenshotStorageRoot(payload.screenshotStoragePath)
        : null
    const runtimeParameters = serializeSceneRuntimeParameters(scene.id, payload.runtimeParameters)

    const runId = crypto.randomUUID()
    const runLogRoot = path.join(this.logsRoot, scene.id, runId)
    fs.mkdirSync(runLogRoot, { recursive: true })
    const now = Date.now()
    const record: SceneRunRecord = {
      id: runId,
      sceneId: scene.id,
      sceneName: scene.displayName,
      status: 'queued',
      concurrency,
      requestTimeout,
      total: devices.length,
      success: 0,
      failed: 0,
      stopped: 0,
      startTime: now,
      endTime: 0
    }
    this.runDao.insert(record)

    const taskIds: string[] = []
    devices.forEach((device, queueIndex) => {
      const taskId = crypto.randomUUID()
      taskIds.push(taskId)
      const deviceId = String(device.id)
      this.taskDao.insert({
        id: taskId,
        runId,
        sceneId: scene.id,
        deviceId,
        deviceName: device.user_name || deviceId,
        deviceHost: String(device.host_ip),
        status: 'queued',
        pid: 0,
        exitCode: null,
        error: '',
        logPath: path.join(runLogRoot, `${safeFileName(deviceId)}-${taskId.slice(0, 8)}.log`),
        queueIndex,
        startTime: 0,
        endTime: 0
      })
    })

    this.activeRuns.set(runId, {
      record,
      queuedTaskIds: taskIds,
      running: new Map(),
      stopping: false,
      screenshotStorageRoot,
      runtimeParameters
    })
    this.updateRun(runId)
    this.pump(runId)
    return this.runDao.getById(runId) || record
  }

  public stopTask(taskId: string): void {
    const task = this.taskDao.getById(taskId)
    if (!task) throw new Error('执行任务不存在')
    const run = this.activeRuns.get(task.runId)
    if (!run) return
    const queuedIndex = run.queuedTaskIds.indexOf(taskId)
    if (queuedIndex >= 0) {
      run.queuedTaskIds.splice(queuedIndex, 1)
      this.taskDao.update(taskId, { status: 'stopped', endTime: Date.now(), error: '用户停止' })
      this.emitTask(taskId)
      this.updateRun(task.runId)
      this.pump(task.runId)
      return
    }
    const process = run.running.get(taskId)
    if (process) {
      this.taskDao.update(taskId, { status: 'stopped', error: '用户停止' })
      this.emitTask(taskId)
      this.updateRun(task.runId)
      this.terminateProcess(taskId, process.child)
    }
  }

  public stopRun(runId: string): void {
    const run = this.activeRuns.get(runId)
    if (!run) return
    run.stopping = true
    const now = Date.now()
    for (const taskId of run.queuedTaskIds.splice(0)) {
      this.taskDao.update(taskId, { status: 'stopped', endTime: now, error: '批次已停止' })
      this.emitTask(taskId)
    }
    for (const [taskId, process] of run.running) {
      this.terminateProcess(taskId, process.child)
    }
    this.updateRun(runId)
    this.finishRunIfComplete(runId)
  }

  public async shutdown(): Promise<void> {
    const runIds = [...this.activeRuns.keys()]
    runIds.forEach((runId) => this.stopRun(runId))
    const deadline = Date.now() + 5000
    while (this.activeRuns.size > 0 && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 50))
    }
    for (const run of this.activeRuns.values()) {
      for (const [taskId, process] of run.running) {
        this.forceTerminateProcess(taskId, process.child)
      }
    }
    const forceDeadline = Date.now() + 2000
    while (this.activeRuns.size > 0 && Date.now() < forceDeadline) {
      await new Promise((resolve) => setTimeout(resolve, 50))
    }
    for (const [runId, run] of this.activeRuns) {
      for (const taskId of [...run.running.keys()]) {
        this.finalizeTask(runId, taskId, -1, '应用退出时强制终止')
      }
    }
  }

  public readLog(payload: ReadSceneLogPayload): string {
    const task = this.taskDao.getById(payload.taskId)
    if (!task || !fs.existsSync(task.logPath)) return ''
    const size = fs.statSync(task.logPath).size
    const tailBytes = Math.min(
      Math.max(Number(payload.tailBytes) || DEFAULT_TAIL_BYTES, 1),
      5 * 1024 * 1024
    )
    const start = Math.max(0, size - tailBytes)
    const length = size - start
    const descriptor = fs.openSync(task.logPath, 'r')
    try {
      const buffer = Buffer.alloc(length)
      fs.readSync(descriptor, buffer, 0, length, start)
      return buffer.toString('utf-8')
    } finally {
      fs.closeSync(descriptor)
    }
  }

  public openLogDirectory(taskId: string): void {
    const task = this.taskDao.getById(taskId)
    if (!task) throw new Error('执行任务不存在')
    if (fs.existsSync(task.logPath)) shell.showItemInFolder(task.logPath)
    else void shell.openPath(path.dirname(task.logPath))
  }

  private pump(runId: string): void {
    const run = this.activeRuns.get(runId)
    if (!run) return
    // 停止批次时不再补充排队任务，但最后一个子进程退出后仍必须完成批次并从
    // activeRuns 清理；否则已全部停止的空批次会永久阻止场景删除或重装。
    if (run.stopping) {
      this.finishRunIfComplete(runId)
      return
    }
    while (run.running.size < run.record.concurrency && run.queuedTaskIds.length > 0) {
      const taskId = run.queuedTaskIds.shift()
      if (taskId) this.startTask(run, taskId)
    }
    this.updateRun(runId)
    this.finishRunIfComplete(runId)
  }

  private startTask(run: ActiveRun, taskId: string): void {
    const task = this.taskDao.getById(taskId)
    if (!task) return
    const scene = this.sceneManager.getScene(task.sceneId)
    const manifest = this.sceneManager.getManifest(scene)
    const python = this.sceneManager.resolvePython()
    if (!python) {
      this.failTaskBeforeStart(task, '未检测到可用的 Python 3')
      return
    }
    const entryPath = resolveInside(scene.installPath, manifest.entry)
    const workDirectory = path.join(
      path.dirname(task.logPath),
      `${safeFileName(task.deviceId)}-work`
    )
    fs.mkdirSync(workDirectory, { recursive: true })
    const taskStartTime = Date.now()
    let screenshotDirectory: string | null = null
    if (run.screenshotStorageRoot) {
      try {
        screenshotDirectory = createScreenshotDirectory(
          run.screenshotStorageRoot,
          scene.displayName,
          task.deviceId,
          taskStartTime
        )
      } catch (error) {
        logger.error('[SceneProcessManager] 创建任务截图目录失败，继续执行场景', error)
      }
    }
    const args = [
      ...python.prefixArgs,
      '-u',
      entryPath,
      '--config',
      scene.configPath,
      '--device-id',
      task.deviceId,
      '--device-host',
      task.deviceHost,
      '--request-timeout',
      String(run.record.requestTimeout)
    ]
    const logStream = fs.createWriteStream(task.logPath, { flags: 'a' })
    logStream.write(
      `[system] ${new Date().toISOString()} 启动场景 ${scene.id}@${scene.version}，设备 ${task.deviceId}\n`
    )
    try {
      const childEnv = {
        ...process.env,
        PYTHONIOENCODING: 'utf-8',
        PYTHONUTF8: '1'
      }
      if (screenshotDirectory) childEnv[SCREENSHOT_STORAGE_ENV] = screenshotDirectory
      else delete childEnv[SCREENSHOT_STORAGE_ENV]
      if (run.runtimeParameters) childEnv[RUNTIME_PARAMETERS_ENV] = run.runtimeParameters
      else delete childEnv[RUNTIME_PARAMETERS_ENV]
      const child = spawn(python.command, args, {
        cwd: workDirectory,
        windowsHide: true,
        shell: false,
        detached: process.platform !== 'win32',
        env: childEnv,
        stdio: ['ignore', 'pipe', 'pipe']
      })
      const running: RunningProcess = { child, logStream, finalized: false }
      run.running.set(taskId, running)
      this.taskDao.update(taskId, {
        status: 'running',
        pid: child.pid || 0,
        startTime: taskStartTime
      })
      this.emitTask(taskId)
      child.stdout?.setEncoding('utf-8')
      child.stderr?.setEncoding('utf-8')
      child.stdout?.on('data', (chunk: string) =>
        this.appendLog(taskId, 'stdout', chunk, logStream)
      )
      child.stderr?.on('data', (chunk: string) =>
        this.appendLog(taskId, 'stderr', chunk, logStream)
      )
      child.once('error', (error) => this.finalizeTask(run.record.id, taskId, null, error.message))
      child.once('close', (code, signal) => {
        const error = signal ? `进程被信号 ${signal} 终止` : ''
        this.finalizeTask(run.record.id, taskId, code, error)
      })
    } catch (error) {
      logStream.end()
      this.failTaskBeforeStart(task, error instanceof Error ? error.message : String(error))
    }
  }

  private failTaskBeforeStart(task: SceneRunTaskRecord, error: string): void {
    this.taskDao.update(task.id, {
      status: 'failed',
      error,
      exitCode: -1,
      startTime: Date.now(),
      endTime: Date.now()
    })
    fs.appendFileSync(task.logPath, `[system] 启动失败：${error}\n`, 'utf-8')
    this.emitTask(task.id)
  }

  private prepareScreenshotStorageRoot(configuredPath?: string): string {
    const fallback = path.join(app.getPath('userData'), 'vmosedge', 'screenshots')
    const configured = String(configuredPath || '').trim()
    const saved = this.configManager?.getValue(CONFIG_KEYS.SCREENSHOT_STORAGE_PATH)?.trim() || ''
    const root = path.resolve(configured || saved || fallback)
    fs.mkdirSync(root, { recursive: true })
    if (!fs.statSync(root).isDirectory()) throw new Error('截图保存路径不是目录')
    return root
  }

  private appendLog(
    taskId: string,
    stream: SceneLogChunk['stream'],
    chunk: string,
    logStream: fs.WriteStream
  ): void {
    logStream.write(`[${stream}] ${chunk}`)
    const sequence = (this.logSequence.get(taskId) || 0) + 1
    this.logSequence.set(taskId, sequence)
    broadcast<SceneLogChunk>(CUSTOM_SCENE_EVENTS.LOG_APPENDED, {
      taskId,
      stream,
      text: chunk,
      sequence
    })
  }

  private finalizeTask(
    runId: string,
    taskId: string,
    exitCode: number | null,
    processError: string
  ): void {
    const run = this.activeRuns.get(runId)
    const process = run?.running.get(taskId)
    if (!run || !process || process.finalized) return
    process.finalized = true
    run.running.delete(taskId)
    process.logStream.write(
      `[system] ${new Date().toISOString()} 进程结束，exitCode=${String(exitCode)} ${processError}\n`
    )
    process.logStream.end()

    const previous = this.taskDao.getById(taskId)
    const stopped = run.stopping || previous?.status === 'stopped' || exitCode === 130
    const status = stopped ? 'stopped' : exitCode === 0 ? 'success' : 'failed'
    this.taskDao.update(taskId, {
      status,
      exitCode: exitCode ?? -1,
      error: processError,
      endTime: Date.now()
    })
    this.logSequence.delete(taskId)
    this.emitTask(taskId)
    this.updateRun(runId)
    this.pump(runId)
  }

  private updateRun(runId: string): void {
    const run = this.activeRuns.get(runId)
    const current = this.runDao.getById(runId)
    if (!current) return
    const tasks = this.taskDao.getByRunId(runId)
    const updates: Partial<SceneRunRecord> = {
      success: tasks.filter((task) => task.status === 'success').length,
      failed: tasks.filter((task) => task.status === 'failed').length,
      stopped: tasks.filter((task) => task.status === 'stopped').length,
      status: run?.stopping
        ? 'stopped'
        : tasks.some((task) => task.status === 'running')
          ? 'running'
          : tasks.some((task) => task.status === 'queued')
            ? 'queued'
            : 'completed'
    }
    this.runDao.update(runId, updates)
    const updated = this.runDao.getById(runId)
    if (updated) {
      if (run) run.record = updated
      broadcast(CUSTOM_SCENE_EVENTS.RUN_UPDATED, updated)
    }
  }

  private finishRunIfComplete(runId: string): void {
    const run = this.activeRuns.get(runId)
    if (!run || run.queuedTaskIds.length > 0 || run.running.size > 0) return
    this.updateRun(runId)
    this.runDao.update(runId, {
      status: run.stopping ? 'stopped' : 'completed',
      endTime: Date.now()
    })
    const updated = this.runDao.getById(runId)
    if (updated) broadcast(CUSTOM_SCENE_EVENTS.RUN_UPDATED, updated)
    this.activeRuns.delete(runId)
  }

  private emitTask(taskId: string): void {
    const task = this.taskDao.getById(taskId)
    if (task) broadcast(CUSTOM_SCENE_EVENTS.TASK_UPDATED, task)
  }

  private terminateProcess(taskId: string, child: ChildProcess): void {
    if (process.platform === 'win32' && child.pid) {
      spawn('taskkill', ['/PID', String(child.pid), '/T'], { windowsHide: true, shell: false })
    } else if (child.pid) {
      try {
        process.kill(-child.pid, 'SIGTERM')
      } catch {
        child.kill('SIGTERM')
      }
    } else {
      child.kill('SIGTERM')
    }
    setTimeout(() => {
      if (child.exitCode === null && child.signalCode === null)
        this.forceTerminateProcess(taskId, child)
    }, 3000).unref()
  }

  private forceTerminateProcess(taskId: string, child: ChildProcess): void {
    logger.warn(`[SceneProcessManager] 强制终止场景任务：${taskId}`)
    if (process.platform === 'win32' && child.pid) {
      spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], {
        windowsHide: true,
        shell: false
      })
    } else if (child.pid) {
      try {
        process.kill(-child.pid, 'SIGKILL')
      } catch {
        child.kill('SIGKILL')
      }
    } else {
      child.kill('SIGKILL')
    }
  }

  private cleanupLogs(): void {
    try {
      const files = listLogFiles(this.logsRoot)
        .map((filePath) => ({ filePath, stat: fs.statSync(filePath) }))
        .sort((left, right) => left.stat.mtimeMs - right.stat.mtimeMs)
      const cutoff = Date.now() - LOG_RETENTION_MS
      let total = files.reduce((sum, item) => sum + item.stat.size, 0)
      for (const item of files) {
        if (item.stat.mtimeMs < cutoff || total > LOG_MAX_TOTAL_BYTES) {
          fs.rmSync(item.filePath, { force: true })
          total -= item.stat.size
        }
      }
    } catch (error) {
      logger.warn('[SceneProcessManager] 清理历史日志失败', error)
    }
  }
}

function resolveInside(root: string, relativePath: string): string {
  const resolved = path.resolve(root, ...relativePath.split('/'))
  const relative = path.relative(root, resolved)
  if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) {
    throw new Error(`场景入口路径越界：${relativePath}`)
  }
  return resolved
}

function safeFileName(value: string): string {
  return value.replace(/[^0-9A-Za-z._-]/g, '_').slice(0, 100) || 'device'
}

function safePathSegment(value: string, fallback: string): string {
  const sanitized = [...value.trim()]
    .map((character) =>
      character.charCodeAt(0) <= 0x1f || '<>:"/\\|?*'.includes(character) ? '_' : character
    )
    .join('')
    .replace(/[. ]+$/g, '')
    .slice(0, 100)
  return sanitized || fallback
}

function localDateParts(timestamp: number): {
  date: string
  time: string
} {
  const value = new Date(timestamp)
  const pad = (part: number) => String(part).padStart(2, '0')
  return {
    date: `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`,
    time: `${pad(value.getHours())}-${pad(value.getMinutes())}-${pad(value.getSeconds())}`
  }
}

function createScreenshotDirectory(
  root: string,
  sceneName: string,
  deviceId: string,
  startedAt: number
): string {
  const parts = localDateParts(startedAt)
  const base = path.join(
    root,
    safePathSegment(sceneName, 'scene'),
    parts.date,
    safePathSegment(deviceId, 'device'),
    parts.time
  )
  let candidate = base
  let suffix = 1
  while (fs.existsSync(candidate)) {
    candidate = `${base}-${suffix}`
    suffix += 1
  }
  fs.mkdirSync(candidate, { recursive: true })
  return candidate
}

function listLogFiles(root: string): string[] {
  if (!fs.existsSync(root)) return []
  const files: string[] = []
  for (const entry of fs.readdirSync(root, { withFileTypes: true })) {
    const target = path.join(root, entry.name)
    if (entry.isDirectory()) files.push(...listLogFiles(target))
    else if (entry.isFile() && entry.name.endsWith('.log')) files.push(target)
  }
  return files
}
