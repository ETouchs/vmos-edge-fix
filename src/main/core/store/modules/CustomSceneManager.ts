import { app, dialog } from 'electron'
import crypto from 'crypto'
import fs from 'fs'
import https from 'https'
import path from 'path'
import { pipeline } from 'stream/promises'
import { spawn, spawnSync } from 'child_process'
import yaml from 'js-yaml'
import yauzl from 'yauzl'
import { BaseManager } from './BaseManager'
import { CustomSceneDao } from '../../dao/CustomSceneDao'
import type { ConfigManager } from './ConfigManager'
import { CONFIG_KEYS } from '@shared/constant'
import type {
  CustomSceneRecord,
  ImportScenePayload,
  ImportSceneResourcePayload,
  PythonEnvironmentStatus,
  SceneResourceManifest,
  SceneResourcePayload,
  SceneResourceView,
  SceneEnvironmentStatus,
  SceneConfigFormManifest,
  SceneConfigFormField,
  SceneManifest,
  SceneRunFormData,
  ViewSceneResourcePayload
} from '@shared/ipc/customScene.types'
import { logger } from '../../logger'
import { compareSceneSemver, safeSceneJoin } from './ScenePackageUtils'
import { parseGrizzlyCountries } from '@shared/utils/grizzlyCountries'

const MAX_ARCHIVE_SIZE = 500 * 1024 * 1024
const MAX_UNCOMPRESSED_SIZE = 1024 * 1024 * 1024
const MAX_ENTRY_COUNT = 10_000
const MAX_ICON_SIZE = 5 * 1024 * 1024
const MAX_RESOURCE_IMPORT_SIZE = 500 * 1024 * 1024
const MAX_RESOURCE_HOOK_OUTPUT_SIZE = 5 * 1024 * 1024
const RESOURCE_HOOK_TIMEOUT_MS = 120_000
const VALIDATION_HOOK_OUTPUT_SIZE = 512 * 1024
const VALIDATION_HOOK_TIMEOUT_MS = 30_000
const SUPPORTED_SCENE_SDK_MAJOR = 1
const SCENE_ID_PATTERN = /^[a-z0-9]+(?:[._-][a-z0-9]+)+$/
const VERSION_PATTERN =
  /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(?:0|[1-9]\d*|[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|[A-Za-z-][0-9A-Za-z-]*))*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/
const GRIZZLY_API_URL = 'https://api.grizzlysms.com/stubs/handler_api.php'
const GRIZZLY_RESPONSE_LIMIT = 1024 * 1024
const DEPENDENCY_CHECK_SCRIPT = String.raw`
import sys
from importlib.metadata import PackageNotFoundError, version
try:
    from packaging.requirements import Requirement
except ImportError:
    from pip._vendor.packaging.requirements import Requirement

errors = []
with open(sys.argv[1], encoding="utf-8") as requirements:
    for raw_line in requirements:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            requirement = Requirement(line)
            if requirement.marker and not requirement.marker.evaluate():
                continue
            installed = version(requirement.name)
            if installed not in requirement.specifier:
                errors.append(f"{requirement.name} {installed} does not satisfy {requirement.specifier}")
        except (PackageNotFoundError, ValueError) as error:
            errors.append(str(error) or line)

if errors:
    print("\n".join(errors), file=sys.stderr)
    raise SystemExit(1)
`

interface PythonCommand {
  command: string
  prefixArgs: string[]
  displayPath: string
  version: string
}

/**
 * 管理自定义场景资源包、用户配置和系统 Python 环境。
 *
 * 场景代码按版本存放，用户配置位于版本目录外，因此升级代码不会覆盖配置。
 */
export class CustomSceneManager extends BaseManager {
  private readonly sceneDao: CustomSceneDao
  private readonly scenesRoot: string
  private activeSceneChecker: (sceneId: string) => boolean = () => false

  constructor(private readonly configManager: ConfigManager) {
    super()
    this.sceneDao = new CustomSceneDao(this.dbInstance)
    this.scenesRoot = path.join(app.getPath('userData'), 'vmosedge', 'custom-scenes')
    fs.mkdirSync(this.scenesRoot, { recursive: true })
  }

  /**
   * 导入安装包随附的内置场景。
   *
   * 场景包位于 Electron 的 resources/scenes 目录，安装包本身不直接操作用户数据；
   * 统一复用导入校验、版本比较、原子替换和用户配置保留逻辑，避免出现两套安装规则。
   */
  public async installBundledScenes(): Promise<void> {
    if (!app.isPackaged) return

    const bundledScenesRoot = path.join(process.resourcesPath, 'scenes')
    let sceneFiles: string[]
    try {
      sceneFiles = fs
        .readdirSync(bundledScenesRoot, { withFileTypes: true })
        .filter((entry) => entry.isFile() && entry.name.endsWith('.vmos-scene'))
        .map((entry) => path.join(bundledScenesRoot, entry.name))
        .sort()
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') return
      logger.error('[CustomSceneManager] 读取安装包内置场景失败', error)
      return
    }

    for (const filePath of sceneFiles) {
      try {
        // 内置场景是随当前客户端发布的权威代码，同版本也允许重装；用户配置由导入流程保留。
        const record = await this.importScene({ filePath, allowReinstall: true })
        logger.info('[CustomSceneManager] 安装包内置场景已自动安装', {
          id: record.id,
          version: record.version
        })
      } catch (error) {
        // 单个场景损坏或版本不兼容时不阻塞客户端启动，其他内置场景仍继续安装。
        logger.error('[CustomSceneManager] 安装包内置场景自动安装失败', {
          filePath,
          error: error instanceof Error ? error.message : String(error)
        })
      }
    }
  }

  public listScenes(): CustomSceneRecord[] {
    return this.sceneDao.getAllOrderByUpdateTime()
  }

  public getScene(id: string): CustomSceneRecord {
    const scene = this.sceneDao.getById(id)
    if (!scene) throw new Error(`场景不存在：${id}`)
    return scene
  }

  public getManifest(scene: CustomSceneRecord): SceneManifest {
    try {
      return this.validateManifest(JSON.parse(scene.manifest))
    } catch (error) {
      throw new Error(
        `场景 ${scene.id} 的清单损坏：${error instanceof Error ? error.message : error}`
      )
    }
  }

  /**
   * 加载桌面端运行表单需要的只读数据。
   *
   * API Key 仅在主进程读取并用于请求，不会返回给渲染进程或写入日志。
   */
  public async loadRunFormData(sceneId: string): Promise<SceneRunFormData> {
    if (sceneId !== 'bilibili.login') throw new Error(`场景没有运行表单数据源：${sceneId}`)
    const scene = this.getScene(sceneId)
    const parsed = yaml.load(fs.readFileSync(scene.configPath, 'utf-8'))
    if (!isPlainRecord(parsed) || !isPlainRecord(parsed.sms)) {
      throw new Error('登录场景配置缺少 sms 节点')
    }
    const configuredKey = typeof parsed.sms.api_key === 'string' ? parsed.sms.api_key.trim() : ''
    const apiKey = configuredKey || String(process.env.GRIZZLY_SMS_API_KEY || '').trim()
    if (!apiKey) {
      throw new Error('未配置 Grizzly SMS API Key，请编辑场景配置或设置 GRIZZLY_SMS_API_KEY')
    }
    const requestTimeout = normalizeRuntimeFormTimeout(parsed.sms.request_timeout)
    const [balanceRaw, countriesRaw] = await Promise.all([
      requestGrizzly(apiKey, 'getBalance', requestTimeout),
      requestGrizzly(apiKey, 'getCountries', requestTimeout)
    ])
    return {
      balance: parseGrizzlyBalance(balanceRaw),
      service: { code: 'zs', name: 'bilibili' },
      countries: parseGrizzlyCountries(countriesRaw)
    }
  }

  public setActiveSceneChecker(checker: (sceneId: string) => boolean): void {
    this.activeSceneChecker = checker
  }

  public async importScene(payload: ImportScenePayload): Promise<CustomSceneRecord> {
    const filePath = path.resolve(String(payload.filePath || ''))
    if (!filePath.endsWith('.vmos-scene')) throw new Error('请选择 .vmos-scene 场景资源包')
    const stat = fs.statSync(filePath)
    if (!stat.isFile()) throw new Error('场景资源包不存在')
    if (stat.size > MAX_ARCHIVE_SIZE) throw new Error('场景资源包不能超过 500 MB')

    const stagingPath = path.join(this.scenesRoot, `.staging-${crypto.randomUUID()}`)
    fs.mkdirSync(stagingPath, { recursive: true })
    let installedTargetPath = ''
    let backupPath = ''
    let newSceneRoot = ''
    let committed = false
    try {
      await this.extractArchive(filePath, stagingPath)
      const manifest = this.readAndValidatePackage(stagingPath)
      const existing = this.sceneDao.getById(manifest.id)
      if (existing) {
        if (this.activeSceneChecker(manifest.id)) {
          throw new Error('场景仍有执行任务，停止后才能更新或重装')
        }
        const comparison = compareSceneSemver(manifest.version, existing.version)
        if (comparison < 0) {
          throw new Error(`不能用旧版本 ${manifest.version} 覆盖当前版本 ${existing.version}`)
        }
        if (comparison === 0 && !payload.allowReinstall) {
          throw new Error(`场景 ${manifest.id} 的 ${manifest.version} 版本已安装`)
        }
        const existingManifest = this.getManifest(existing)
        if (
          existing.configVersion === manifest.configVersion &&
          this.configFormStructureChanged(existingManifest.configForm, manifest.configForm)
        ) {
          throw new Error('场景配置字段结构已变化，请提升 scene.yaml 的 config_version 后重新构建')
        }
      }

      const sceneRoot = path.join(this.scenesRoot, manifest.id)
      if (!existing) newSceneRoot = sceneRoot
      const versionsRoot = path.join(sceneRoot, 'versions')
      const targetPath = path.join(versionsRoot, manifest.version)
      const configPath = path.join(sceneRoot, 'config.yaml')
      fs.mkdirSync(versionsRoot, { recursive: true })

      backupPath = `${targetPath}.old-${crypto.randomUUID()}`
      if (fs.existsSync(targetPath)) fs.renameSync(targetPath, backupPath)
      fs.renameSync(stagingPath, targetPath)
      installedTargetPath = targetPath

      let configState: CustomSceneRecord['configState'] = 'ready'
      const templatePath = path.join(targetPath, manifest.configTemplate)
      if (!existing || !fs.existsSync(configPath)) {
        fs.copyFileSync(templatePath, configPath)
      } else if (existing.configVersion !== manifest.configVersion) {
        fs.copyFileSync(templatePath, path.join(sceneRoot, 'config.yaml.new'))
        configState = 'needs_merge'
      } else {
        configState = existing.configState
      }

      const now = Date.now()
      const record: CustomSceneRecord = {
        id: manifest.id,
        displayName: manifest.name.trim(),
        description: manifest.description,
        version: manifest.version,
        sdkVersion: manifest.sdkVersion,
        configVersion: manifest.configVersion,
        manifest: JSON.stringify(manifest),
        installPath: targetPath,
        configPath,
        configState,
        createTime: existing?.createTime || now,
        updateTime: now
      }
      this.sceneDao.insert(record)
      committed = true
      if (fs.existsSync(backupPath)) {
        try {
          fs.rmSync(backupPath, { recursive: true, force: true })
        } catch (error) {
          logger.warn('[CustomSceneManager] 清理场景旧版本备份失败', error)
        }
      }
      logger.info('[CustomSceneManager] 场景导入成功', {
        id: record.id,
        version: record.version,
        update: !!existing
      })
      return record
    } catch (error) {
      if (fs.existsSync(stagingPath)) fs.rmSync(stagingPath, { recursive: true, force: true })
      if (!committed && installedTargetPath && fs.existsSync(installedTargetPath)) {
        fs.rmSync(installedTargetPath, { recursive: true, force: true })
      }
      if (!committed && backupPath && fs.existsSync(backupPath)) {
        fs.mkdirSync(path.dirname(installedTargetPath), { recursive: true })
        fs.renameSync(backupPath, installedTargetPath)
      }
      if (!committed && newSceneRoot && fs.existsSync(newSceneRoot)) {
        fs.rmSync(newSceneRoot, { recursive: true, force: true })
      }
      throw error
    }
  }

  public readConfig(sceneId: string): string {
    const scene = this.getScene(sceneId)
    return fs.readFileSync(scene.configPath, 'utf-8')
  }

  public readConfigTemplate(sceneId: string): string {
    const scene = this.getScene(sceneId)
    const manifest = this.getManifest(scene)
    return fs.readFileSync(safeSceneJoin(scene.installPath, manifest.configTemplate), 'utf-8')
  }

  public readPendingConfig(sceneId: string): string {
    const scene = this.getScene(sceneId)
    const pendingPath = path.join(path.dirname(scene.configPath), 'config.yaml.new')
    return fs.existsSync(pendingPath) ? fs.readFileSync(pendingPath, 'utf-8') : ''
  }

  public getIconDataUrl(sceneId: string): string {
    const scene = this.getScene(sceneId)
    const manifest = this.getManifest(scene)
    if (!manifest.icon) return ''
    const iconPath = safeSceneJoin(scene.installPath, manifest.icon)
    const stat = fs.statSync(iconPath)
    if (!stat.isFile() || stat.size > MAX_ICON_SIZE) return ''
    const extension = path.extname(iconPath).toLowerCase()
    const mimeType =
      extension === '.png'
        ? 'image/png'
        : extension === '.jpg' || extension === '.jpeg'
          ? 'image/jpeg'
          : extension === '.webp'
            ? 'image/webp'
            : ''
    if (!mimeType) return ''
    return `data:${mimeType};base64,${fs.readFileSync(iconPath).toString('base64')}`
  }

  public listResources(sceneId: string): SceneResourceManifest[] {
    return this.getManifest(this.getScene(sceneId)).resources
  }

  public async importResource(payload: ImportSceneResourcePayload): Promise<void> {
    const { scene, manifest, resource } = this.getResourceContext(payload)
    if (!resource.actions.includes('import')) {
      throw new Error(`场景资源“${resource.name}”不支持导入`)
    }
    if (this.activeSceneChecker(scene.id)) {
      throw new Error(`场景仍有执行任务，停止后才能导入${resource.name}`)
    }
    const filePath = path.resolve(String(payload.filePath || ''))
    const stat = fs.statSync(filePath)
    if (!stat.isFile()) throw new Error(`导入${resource.name}的文件不存在`)
    if (stat.size > MAX_RESOURCE_IMPORT_SIZE) {
      throw new Error(`导入${resource.name}的文件不能超过 500 MB`)
    }
    const extension = path.extname(filePath).slice(1).toLowerCase()
    if (!resource.extensions.includes(extension)) {
      throw new Error(
        `导入${resource.name}只支持：${resource.extensions.map((item) => `.${item}`).join('、')}`
      )
    }
    await this.runResourceHook(scene, manifest, [
      '--action',
      'import',
      '--resource-id',
      resource.id,
      '--input',
      filePath
    ])
    logger.info('[CustomSceneManager] 场景资源导入成功', {
      sceneId: scene.id,
      resourceId: resource.id
    })
  }

  public async exportResource(payload: SceneResourcePayload): Promise<string> {
    const { scene, manifest, resource } = this.getResourceContext(payload)
    if (!resource.actions.includes('export')) {
      throw new Error(`场景资源“${resource.name}”不支持导出`)
    }
    const extension = resource.extensions[0]
    const defaultName = safeExportName(`${scene.displayName}-${resource.name}.${extension}`)
    const { canceled, filePath } = await dialog.showSaveDialog({
      defaultPath: defaultName,
      filters: [{ name: resource.name, extensions: resource.extensions }]
    })
    if (canceled || !filePath) return ''
    await this.runResourceHook(scene, manifest, [
      '--action',
      'export',
      '--resource-id',
      resource.id,
      '--output',
      filePath
    ])
    logger.info('[CustomSceneManager] 场景资源导出成功', {
      sceneId: scene.id,
      resourceId: resource.id,
      filePath
    })
    return filePath
  }

  public async viewResource(payload: ViewSceneResourcePayload): Promise<SceneResourceView> {
    const { scene, manifest, resource } = this.getResourceContext(payload)
    if (!resource.actions.includes('view')) {
      throw new Error(`场景资源“${resource.name}”不支持查看`)
    }
    const page = Math.max(1, Math.trunc(Number(payload.page) || 1))
    const pageSize = Math.min(200, Math.max(1, Math.trunc(Number(payload.pageSize) || 50)))
    const data = await this.runResourceHook(scene, manifest, [
      '--action',
      'view',
      '--resource-id',
      resource.id,
      '--page',
      String(page),
      '--page-size',
      String(pageSize)
    ])
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      throw new Error(`查看${resource.name}的 Hook 返回格式无效`)
    }
    const result = data as Record<string, unknown>
    if (
      !Array.isArray(result.columns) ||
      !Array.isArray(result.rows) ||
      typeof result.total !== 'number'
    ) {
      throw new Error(`查看${resource.name}的 Hook 缺少 columns、rows 或 total`)
    }
    return {
      resource,
      columns: result.columns as SceneResourceView['columns'],
      rows: result.rows as SceneResourceView['rows'],
      total: Math.max(0, Math.trunc(result.total)),
      page,
      pageSize
    }
  }

  public saveConfig(sceneId: string, content: string): void {
    const scene = this.getScene(sceneId)
    this.validateConfigContent(content)
    const temporaryPath = `${scene.configPath}.tmp`
    fs.writeFileSync(temporaryPath, content, 'utf-8')
    fs.renameSync(temporaryPath, scene.configPath)
  }

  /**
   * 校验新配置并在 Hook 通过后原子替换正式配置文件。
   * 未声明或未通过参数校验时不会修改现有 config.yaml。
   */
  public async saveConfigWithValidation(sceneId: string, content: string): Promise<void> {
    const scene = this.getScene(sceneId)
    const manifest = this.getManifest(scene)
    this.validateConfigContent(content)
    if (!manifest.validationHook) {
      throw new Error('场景未实现参数校验 Hook，不允许保存配置')
    }

    const temporaryPath = path.join(
      path.dirname(scene.configPath),
      `.${path.basename(scene.configPath)}.validate-${crypto.randomUUID()}.tmp`
    )
    try {
      fs.writeFileSync(temporaryPath, content, 'utf-8')
      await this.validateConfig(scene.id, temporaryPath)
      fs.renameSync(temporaryPath, scene.configPath)
    } finally {
      if (fs.existsSync(temporaryPath)) fs.rmSync(temporaryPath, { force: true })
    }
  }

  /**
   * 校验指定配置文件的场景参数；Hook 缺失或返回失败都会抛出错误。
   * 该方法用于运行前检查，不会写入配置文件。
   */
  public async validateConfig(sceneId: string, configPath?: string): Promise<void> {
    const scene = this.getScene(sceneId)
    const manifest = this.getManifest(scene)
    if (!manifest.validationHook) {
      throw new Error('场景未实现参数校验 Hook')
    }
    await this.runValidationHook(scene, manifest, configPath || scene.configPath)
  }

  public confirmConfig(sceneId: string): CustomSceneRecord {
    const scene = this.getScene(sceneId)
    this.saveConfig(sceneId, this.readConfig(sceneId))
    const pendingPath = path.join(path.dirname(scene.configPath), 'config.yaml.new')
    if (fs.existsSync(pendingPath)) fs.rmSync(pendingPath, { force: true })
    this.sceneDao.update(sceneId, { configState: 'ready', updateTime: Date.now() })
    return this.getScene(sceneId)
  }

  private validateConfigContent(content: string): void {
    const parsed = yaml.load(content)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('config.yaml 根节点必须是 YAML 对象')
    }
    if (Object.prototype.hasOwnProperty.call(parsed, 'device')) {
      throw new Error('设备连接信息必须通过运行参数传入，config.yaml 不得包含 device 节点')
    }
  }

  public deleteScene(sceneId: string): void {
    const scene = this.getScene(sceneId)
    const sceneRoot = path.dirname(scene.configPath)
    this.sceneDao.delete(sceneId)
    if (fs.existsSync(sceneRoot)) fs.rmSync(sceneRoot, { recursive: true, force: true })
  }

  public getPythonPath(): string {
    return this.configManager.getValue(CONFIG_KEYS.CUSTOM_SCENE_PYTHON_PATH) || ''
  }

  public setPythonPath(pythonPath: string): void {
    const normalized = String(pythonPath || '').trim()
    if (normalized) {
      const result = this.probePython({ command: normalized, prefixArgs: [] })
      if (!result) throw new Error('指定路径不是可用的 Python 3 解释器')
    }
    this.configManager.setValue(CONFIG_KEYS.CUSTOM_SCENE_PYTHON_PATH, normalized)
  }

  public resolvePython(): PythonCommand | null {
    const configured = this.getPythonPath()
    if (configured) {
      return this.probePython({ command: configured, prefixArgs: [] })
    }

    const candidates =
      process.platform === 'win32'
        ? [
            { command: 'py', prefixArgs: ['-3'] },
            { command: 'python', prefixArgs: [] }
          ]
        : [
            { command: 'python3', prefixArgs: [] },
            { command: 'python', prefixArgs: [] }
          ]
    for (const candidate of candidates) {
      const probed = this.probePython(candidate)
      if (probed) return probed
    }
    return null
  }

  public checkPythonEnvironment(): PythonEnvironmentStatus {
    const python = this.resolvePython()
    if (!python) {
      return {
        ok: false,
        pythonPath: '',
        pythonVersion: '',
        pipAvailable: false,
        pipVersion: '',
        message: '未检测到可用的 Python 3，请先安装或在上方选择解释器'
      }
    }

    const pipResult = spawnSync(
      python.command,
      [...python.prefixArgs, '-m', 'pip', '--version'],
      this.spawnOptions()
    )
    const pipAvailable = pipResult.status === 0
    const pipOutput = `${pipResult.stdout || ''}\n${pipResult.stderr || ''}`
    const pipVersion = pipOutput.match(/\bpip\s+([^\s]+)/i)?.[1] || ''
    return {
      ok: pipAvailable,
      pythonPath: python.displayPath,
      pythonVersion: python.version,
      pipAvailable,
      pipVersion,
      message: pipAvailable
        ? `Python ${python.version} 与 pip ${pipVersion || ''} 检测成功`.trim()
        : `Python ${python.version} 可用，但当前解释器未安装 pip`
    }
  }

  public async checkEnvironment(sceneId: string): Promise<SceneEnvironmentStatus> {
    const scene = this.getScene(sceneId)
    const manifest = this.getManifest(scene)
    const python = this.resolvePython()
    const requirementsPath = path.join(scene.installPath, manifest.requirements)
    if (!python) {
      return {
        ok: false,
        pythonPath: '',
        pythonVersion: '',
        pythonRequirement: manifest.python,
        pipAvailable: false,
        dependenciesReady: false,
        message: '未检测到可用的 Python 3，请先安装或在设置中选择解释器',
        installCommand: ''
      }
    }

    const versionReady = satisfiesPython(python.version, manifest.python)
    const pipResult = spawnSync(
      python.command,
      [...python.prefixArgs, '-m', 'pip', '--version'],
      this.spawnOptions()
    )
    const pipAvailable = pipResult.status === 0
    let dependenciesReady = false
    if (versionReady && pipAvailable) {
      dependenciesReady = this.checkSceneDependencies(python, requirementsPath)
    }
    const pythonCommand = [quoteCommand(python.displayPath), ...python.prefixArgs].join(' ')
    const installCommand = `${pythonCommand} -m pip install --user -r ${quoteCommand(requirementsPath)}`
    let validationError = ''
    let validationChecked = false
    if (versionReady && pipAvailable && dependenciesReady && manifest.validationHook) {
      validationChecked = true
      try {
        await this.validateConfig(scene.id)
      } catch (error) {
        validationError = error instanceof Error ? error.message : String(error)
      }
    }
    const ok = versionReady && pipAvailable && dependenciesReady && !validationError
    const message = !versionReady
      ? `Python ${python.version} 不满足 ${manifest.python}`
      : !pipAvailable
        ? '当前 Python 未安装 pip'
        : !dependenciesReady
          ? '场景依赖尚未满足，请复制安装命令执行'
          : validationError
            ? `场景参数校验失败：${validationError}`
            : validationChecked
              ? 'Python、场景依赖与场景参数校验通过'
              : 'Python 与场景依赖检查通过'
    return {
      ok,
      pythonPath: python.displayPath,
      pythonVersion: python.version,
      pythonRequirement: manifest.python,
      pipAvailable,
      dependenciesReady,
      message,
      installCommand: validationError ? '' : installCommand
    }
  }

  private spawnOptions() {
    return {
      encoding: 'utf-8' as BufferEncoding,
      windowsHide: true,
      shell: false,
      timeout: 15_000,
      maxBuffer: 2 * 1024 * 1024
    }
  }

  private checkSceneDependencies(python: PythonCommand, requirementsPath: string): boolean {
    const dryRunResult = spawnSync(
      python.command,
      [
        ...python.prefixArgs,
        '-m',
        'pip',
        'install',
        '--dry-run',
        '--no-index',
        '-r',
        requirementsPath
      ],
      this.spawnOptions()
    )
    if (dryRunResult.status === 0) return true

    const output = `${dryRunResult.stdout || ''}\n${dryRunResult.stderr || ''}`
    if (!/no such option:\s*--dry-run/i.test(output)) return false

    const fallbackResult = spawnSync(
      python.command,
      [...python.prefixArgs, '-c', DEPENDENCY_CHECK_SCRIPT, requirementsPath],
      this.spawnOptions()
    )
    return fallbackResult.status === 0
  }

  private probePython(candidate: { command: string; prefixArgs: string[] }): PythonCommand | null {
    const result = spawnSync(
      candidate.command,
      [...candidate.prefixArgs, '--version'],
      this.spawnOptions()
    )
    if (result.status !== 0) return null
    const output = `${result.stdout || ''}\n${result.stderr || ''}`
    const match = output.match(/Python\s+(\d+\.\d+(?:\.\d+)?)/i)
    if (!match || Number(match[1].split('.')[0]) !== 3) return null
    return {
      ...candidate,
      displayPath: candidate.command,
      version: match[1]
    }
  }

  private validateManifest(value: unknown): SceneManifest {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new Error('manifest.json 根节点必须是对象')
    }
    const manifest = value as Record<string, unknown>
    const strings = [
      'id',
      'name',
      'version',
      'sdkVersion',
      'python',
      'entry',
      'configTemplate',
      'requirements'
    ]
    for (const key of strings) {
      if (typeof manifest[key] !== 'string' || !String(manifest[key]).trim()) {
        throw new Error(`manifest.json 字段 ${key} 必须是非空字符串`)
      }
    }
    if (manifest.schemaVersion !== 1) throw new Error('不支持的场景包格式版本')
    if (!SCENE_ID_PATTERN.test(String(manifest.id))) throw new Error('场景 ID 格式无效')
    if (
      !VERSION_PATTERN.test(String(manifest.version)) ||
      !VERSION_PATTERN.test(String(manifest.sdkVersion))
    ) {
      throw new Error('场景版本必须使用 SemVer')
    }
    if (Number(String(manifest.sdkVersion).split('.')[0]) !== SUPPORTED_SCENE_SDK_MAJOR) {
      throw new Error(`当前客户端仅支持场景 SDK ${SUPPORTED_SCENE_SDK_MAJOR}.x`)
    }
    if (
      !Number.isInteger(manifest.configVersion) ||
      Number(manifest.configVersion) < 1 ||
      typeof manifest.requestTimeoutDefault !== 'number' ||
      manifest.requestTimeoutDefault <= 0
    ) {
      throw new Error('配置版本或默认请求超时无效')
    }
    if (manifest.icon !== null && typeof manifest.icon !== 'string') {
      throw new Error('manifest.json 字段 icon 无效')
    }
    const resources = this.validateResources(manifest.resources)
    const configForm = this.validateConfigForm(manifest.configForm)
    const resourceHook =
      manifest.resourceHook === null || manifest.resourceHook === undefined
        ? null
        : String(manifest.resourceHook)
    const validationHook =
      manifest.validationHook === null || manifest.validationHook === undefined
        ? null
        : String(manifest.validationHook)
    if (
      (resources.length > 0 &&
        (!resourceHook ||
          !resourceHook.startsWith('payload/') ||
          !resourceHook.endsWith('/resource_hook.py'))) ||
      (resources.length === 0 && resourceHook !== null)
    ) {
      throw new Error('场景资源声明与固定 resource_hook.py 不匹配')
    }
    if (
      validationHook !== null &&
      (!validationHook.startsWith('payload/') || !validationHook.endsWith('/validate_hook.py'))
    ) {
      throw new Error('场景参数校验 Hook 必须使用固定 validate_hook.py')
    }
    if (
      !String(manifest.entry).startsWith('payload/') ||
      !String(manifest.entry).endsWith('.py') ||
      !/^>=\d+\.\d+$/.test(String(manifest.python)) ||
      String(manifest.configTemplate) !== 'config.template.yaml' ||
      String(manifest.requirements) !== 'requirements.txt' ||
      (manifest.icon !== null && !/\.(?:png|jpe?g|webp)$/i.test(String(manifest.icon)))
    ) {
      throw new Error('场景入口、配置模板、依赖或图标路径不符合资源包规范')
    }
    return {
      schemaVersion: 1,
      id: String(manifest.id),
      name: String(manifest.name),
      description: typeof manifest.description === 'string' ? manifest.description : '',
      version: String(manifest.version),
      sdkVersion: String(manifest.sdkVersion),
      configVersion: Number(manifest.configVersion),
      python: String(manifest.python),
      entry: String(manifest.entry),
      configTemplate: String(manifest.configTemplate),
      requirements: String(manifest.requirements),
      icon: manifest.icon === null ? null : String(manifest.icon),
      requestTimeoutDefault: Number(manifest.requestTimeoutDefault),
      resourceHook,
      validationHook,
      resources,
      configForm
    }
  }

  /** 校验场景包内的通用配置表单声明，避免渲染端接收不受支持的控件结构。 */
  private validateConfigForm(value: unknown): SceneConfigFormManifest | null {
    if (value === null || value === undefined) return null
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new Error('manifest.json 字段 configForm 必须是对象或 null')
    }
    const form = value as Record<string, unknown>
    if (form.schemaVersion !== 1 || !Array.isArray(form.groups) || form.groups.length === 0) {
      throw new Error('manifest.json 配置表单版本或分组无效')
    }

    const groupIds = new Set<string>()
    const fieldPaths = new Set<string>()
    const widgetTypes: Record<string, string[]> = {
      text: ['string'],
      password: ['string'],
      url: ['string'],
      path: ['string'],
      number: ['integer', 'number'],
      switch: ['boolean'],
      select: ['string', 'integer', 'number'],
      number_range: ['number_range']
    }
    const groups = form.groups.map((item, groupIndex) => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) {
        throw new Error(`manifest.json configForm.groups[${groupIndex}] 必须是对象`)
      }
      const group = item as Record<string, unknown>
      const id = String(group.id || '')
      const label = String(group.label || '').trim()
      if (!/^[a-z][a-z0-9_]*$/.test(id) || groupIds.has(id) || !label) {
        throw new Error(`manifest.json configForm.groups[${groupIndex}] 的 ID 或名称无效`)
      }
      if (!Array.isArray(group.fields) || group.fields.length === 0) {
        throw new Error(`manifest.json configForm.groups[${groupIndex}] 缺少字段`)
      }
      groupIds.add(id)
      const fields = group.fields.map((fieldItem, fieldIndex) => {
        const prefix = `manifest.json configForm.groups[${groupIndex}].fields[${fieldIndex}]`
        if (!fieldItem || typeof fieldItem !== 'object' || Array.isArray(fieldItem)) {
          throw new Error(`${prefix} 必须是对象`)
        }
        const field = fieldItem as Record<string, unknown>
        const fieldPath = String(field.path || '')
        const fieldLabel = String(field.label || '').trim()
        const fieldType = String(field.type || '')
        const widget = String(field.widget || '')
        if (
          !/^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$/.test(fieldPath) ||
          fieldPath.split('.', 1)[0] !== id ||
          fieldPaths.has(fieldPath) ||
          !fieldLabel
        ) {
          throw new Error(`${prefix} 的路径或名称无效`)
        }
        if (!widgetTypes[widget]?.includes(fieldType)) {
          throw new Error(`${prefix} 的字段类型与控件不兼容`)
        }
        if (typeof field.nullable !== 'boolean') throw new Error(`${prefix}.nullable 无效`)
        const minimum = this.optionalFiniteNumber(field.minimum, `${prefix}.minimum`)
        const maximum = this.optionalFiniteNumber(field.maximum, `${prefix}.maximum`)
        const step = this.optionalFiniteNumber(field.step, `${prefix}.step`)
        if (minimum !== null && maximum !== null && maximum < minimum) {
          throw new Error(`${prefix} 的 maximum 不能小于 minimum`)
        }
        if (step !== null && step <= 0) throw new Error(`${prefix}.step 必须大于 0`)
        const rawOptions = field.options
        if (!Array.isArray(rawOptions)) throw new Error(`${prefix}.options 必须是列表`)
        const optionValues = new Set<string | number>()
        const options = rawOptions.map((optionItem, optionIndex) => {
          if (!optionItem || typeof optionItem !== 'object' || Array.isArray(optionItem)) {
            throw new Error(`${prefix}.options[${optionIndex}] 必须是对象`)
          }
          const option = optionItem as Record<string, unknown>
          const optionLabel = String(option.label || '').trim()
          const optionValue = option.value
          const optionTypeMatches =
            (fieldType === 'string' && typeof optionValue === 'string') ||
            (fieldType === 'integer' &&
              typeof optionValue === 'number' &&
              Number.isInteger(optionValue)) ||
            (fieldType === 'number' &&
              typeof optionValue === 'number' &&
              Number.isFinite(optionValue))
          if (
            !optionLabel ||
            !optionTypeMatches ||
            optionValues.has(optionValue as string | number)
          ) {
            throw new Error(`${prefix}.options[${optionIndex}] 无效`)
          }
          optionValues.add(optionValue as string | number)
          return { label: optionLabel, value: optionValue as string | number }
        })
        if (
          (widget === 'select' && options.length === 0) ||
          (widget !== 'select' && options.length)
        ) {
          throw new Error(`${prefix} 的 select 控件与 options 不匹配`)
        }
        fieldPaths.add(fieldPath)
        return {
          path: fieldPath,
          label: fieldLabel,
          description: typeof field.description === 'string' ? field.description.trim() : '',
          type: fieldType,
          widget,
          nullable: field.nullable,
          minimum,
          maximum,
          step,
          unit: typeof field.unit === 'string' ? field.unit.trim() : '',
          placeholder: typeof field.placeholder === 'string' ? field.placeholder.trim() : '',
          options
        } as SceneConfigFormField
      })
      return {
        id,
        label,
        description: typeof group.description === 'string' ? group.description.trim() : '',
        fields
      }
    })
    return { schemaVersion: 1, groups }
  }

  private optionalFiniteNumber(value: unknown, field: string): number | null {
    if (value === null || value === undefined) return null
    if (typeof value !== 'number' || !Number.isFinite(value)) throw new Error(`${field} 必须是数字`)
    return value
  }

  /**
   * 比较会影响 YAML 值兼容性的表单结构。
   * 首次补充可视化声明不改变原 YAML，因此旧包没有表单时不要求提升配置版本。
   */
  private configFormStructureChanged(
    previous: SceneConfigFormManifest | null,
    next: SceneConfigFormManifest | null
  ): boolean {
    if (!previous || !next) return false
    const signature = (form: SceneConfigFormManifest) =>
      form.groups
        .flatMap((group) => group.fields)
        .map((field) => ({
          path: field.path,
          type: field.type,
          nullable: field.nullable,
          minimum: field.minimum,
          maximum: field.maximum,
          options: field.options.map((option) => option.value)
        }))
        .sort((left, right) => left.path.localeCompare(right.path))
    return JSON.stringify(signature(previous)) !== JSON.stringify(signature(next))
  }

  private validateResources(value: unknown): SceneResourceManifest[] {
    if (value === undefined) return []
    if (!Array.isArray(value)) throw new Error('manifest.json 字段 resources 必须是列表')
    const ids = new Set<string>()
    return value.map((item, index) => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) {
        throw new Error(`manifest.json resources[${index}] 必须是对象`)
      }
      const resource = item as Record<string, unknown>
      const id = String(resource.id || '')
      const name = String(resource.name || '').trim()
      const description =
        typeof resource.description === 'string' ? resource.description.trim() : ''
      const extensions = resource.extensions
      const actions = resource.actions
      if (!/^[a-z][a-z0-9_-]*$/.test(id) || ids.has(id) || !name) {
        throw new Error(`manifest.json resources[${index}] 的 ID 或名称无效`)
      }
      ids.add(id)
      if (
        !Array.isArray(extensions) ||
        extensions.length === 0 ||
        extensions.some(
          (extension) => typeof extension !== 'string' || !/^[A-Za-z0-9]{1,16}$/.test(extension)
        )
      ) {
        throw new Error(`manifest.json resources[${index}] 的扩展名无效`)
      }
      if (
        !Array.isArray(actions) ||
        actions.length === 0 ||
        actions.some((action) => !['view', 'import', 'export'].includes(String(action)))
      ) {
        throw new Error(`manifest.json resources[${index}] 的 actions 无效`)
      }
      return {
        id,
        name,
        description,
        extensions: [...new Set(extensions.map((extension) => String(extension).toLowerCase()))],
        actions: [...new Set(actions)] as SceneResourceManifest['actions']
      }
    })
  }

  private readAndValidatePackage(root: string): SceneManifest {
    const manifestPath = path.join(root, 'manifest.json')
    const checksumsPath = path.join(root, 'checksums.json')
    if (!fs.existsSync(manifestPath) || !fs.existsSync(checksumsPath)) {
      throw new Error('场景包缺少 manifest.json 或 checksums.json')
    }
    const manifest = this.validateManifest(JSON.parse(fs.readFileSync(manifestPath, 'utf-8')))
    const checksums = JSON.parse(fs.readFileSync(checksumsPath, 'utf-8')) as Record<string, unknown>
    if (!checksums || typeof checksums !== 'object' || Array.isArray(checksums)) {
      throw new Error('checksums.json 格式无效')
    }
    if (!Object.prototype.hasOwnProperty.call(checksums, 'manifest.json')) {
      throw new Error('checksums.json 缺少 manifest.json 校验值')
    }
    if (Object.prototype.hasOwnProperty.call(checksums, 'checksums.json')) {
      throw new Error('checksums.json 不能包含自身校验值')
    }
    const expectedFiles = new Set(['checksums.json'])
    for (const [relativePath, expectedHash] of Object.entries(checksums)) {
      const resolved = safeSceneJoin(root, relativePath)
      if (typeof expectedHash !== 'string' || !/^[a-f0-9]{64}$/.test(expectedHash)) {
        throw new Error(`文件校验值无效：${relativePath}`)
      }
      if (!fs.existsSync(resolved) || !fs.statSync(resolved).isFile()) {
        throw new Error(`场景包缺少文件：${relativePath}`)
      }
      const actual = crypto.createHash('sha256').update(fs.readFileSync(resolved)).digest('hex')
      if (actual !== expectedHash) throw new Error(`场景包文件校验失败：${relativePath}`)
      expectedFiles.add(relativePath)
    }
    const actualFiles = listFiles(root).map((file) =>
      path.relative(root, file).split(path.sep).join('/')
    )
    for (const relativePath of actualFiles) {
      if (!expectedFiles.has(relativePath)) throw new Error(`场景包包含未登记文件：${relativePath}`)
    }
    for (const relativePath of [
      manifest.entry,
      manifest.configTemplate,
      manifest.requirements,
      ...(manifest.icon ? [manifest.icon] : []),
      ...(manifest.resourceHook ? [manifest.resourceHook] : []),
      ...(manifest.validationHook ? [manifest.validationHook] : [])
    ]) {
      const target = safeSceneJoin(root, relativePath)
      if (!fs.existsSync(target) || !fs.statSync(target).isFile()) {
        throw new Error(`场景清单引用的文件不存在：${relativePath}`)
      }
    }
    return manifest
  }

  private getResourceContext(payload: SceneResourcePayload): {
    scene: CustomSceneRecord
    manifest: SceneManifest
    resource: SceneResourceManifest
  } {
    const scene = this.getScene(String(payload.sceneId || ''))
    const manifest = this.getManifest(scene)
    const resource = manifest.resources.find((item) => item.id === String(payload.resourceId || ''))
    if (!resource) throw new Error(`场景资源不存在：${payload.resourceId}`)
    return { scene, manifest, resource }
  }

  private async runResourceHook(
    scene: CustomSceneRecord,
    manifest: SceneManifest,
    actionArgs: string[]
  ): Promise<unknown> {
    if (!manifest.resourceHook) throw new Error('场景没有声明 resource_hook.py')
    return this.runSceneHook(
      scene,
      manifest.resourceHook,
      actionArgs,
      '场景资源 Hook',
      MAX_RESOURCE_HOOK_OUTPUT_SIZE,
      RESOURCE_HOOK_TIMEOUT_MS,
      '5 MB'
    )
  }

  private async runValidationHook(
    scene: CustomSceneRecord,
    manifest: SceneManifest,
    configPath?: string
  ): Promise<void> {
    if (!manifest.validationHook) return
    await this.runSceneHook(
      scene,
      manifest.validationHook,
      [],
      '场景参数校验 Hook',
      VALIDATION_HOOK_OUTPUT_SIZE,
      VALIDATION_HOOK_TIMEOUT_MS,
      '512 KB',
      configPath
    )
  }

  private async runSceneHook(
    scene: CustomSceneRecord,
    hook: string,
    actionArgs: string[],
    hookName: string,
    maxOutputSize: number,
    timeoutMs: number,
    outputLimit: string,
    configPath = scene.configPath
  ): Promise<unknown> {
    const python = this.resolvePython()
    if (!python) throw new Error('未检测到可用的 Python 3 解释器')
    const hookPath = safeSceneJoin(scene.installPath, hook)
    if (!fs.existsSync(hookPath) || !fs.statSync(hookPath).isFile()) {
      throw new Error(`${hookName}文件不存在`)
    }
    const args = [...python.prefixArgs, hookPath, '--config', configPath, ...actionArgs]
    return new Promise((resolve, reject) => {
      const child = spawn(python.command, args, {
        cwd: scene.installPath,
        windowsHide: true,
        shell: false,
        env: {
          ...process.env,
          PYTHONIOENCODING: 'utf-8',
          PYTHONUTF8: '1'
        }
      })
      let stdout = ''
      let stderr = ''
      let outputExceeded = false
      let timedOut = false
      const timeout = setTimeout(() => {
        timedOut = true
        child.kill()
      }, timeoutMs)
      const append = (current: string, chunk: Buffer): string => {
        const next = current + chunk.toString('utf-8')
        if (Buffer.byteLength(next, 'utf-8') > maxOutputSize) {
          outputExceeded = true
          child.kill()
        }
        return next
      }
      child.stdout.on('data', (chunk: Buffer) => {
        stdout = append(stdout, chunk)
      })
      child.stderr.on('data', (chunk: Buffer) => {
        stderr = append(stderr, chunk)
      })
      child.on('error', (error) => {
        clearTimeout(timeout)
        reject(error)
      })
      child.on('close', (code) => {
        clearTimeout(timeout)
        if (timedOut) {
          reject(new Error(`${hookName} 执行超时`))
          return
        }
        if (outputExceeded) {
          reject(new Error(`${hookName} 输出超过 ${outputLimit}`))
          return
        }
        let response: { success?: boolean; data?: unknown; error?: string }
        try {
          response = JSON.parse(stdout.trim())
        } catch {
          reject(
            new Error(`${hookName} 未返回合法 JSON${stderr.trim() ? `：${stderr.trim()}` : ''}`)
          )
          return
        }
        if (code !== 0 || response.success !== true) {
          reject(new Error(response.error || stderr.trim() || `${hookName} 退出码 ${code}`))
          return
        }
        resolve(response.data)
      })
    })
  }

  private extractArchive(zipPath: string, destination: string): Promise<void> {
    return new Promise((resolve, reject) => {
      yauzl.open(zipPath, { lazyEntries: true }, (openError, archive) => {
        if (openError || !archive) {
          reject(openError || new Error('无法打开场景资源包'))
          return
        }
        let entries = 0
        let totalSize = 0
        let settled = false
        const fail = (error: unknown) => {
          if (settled) return
          settled = true
          archive.close()
          reject(error)
        }
        archive.on('error', fail)
        archive.on('end', () => {
          if (!settled) {
            settled = true
            resolve()
          }
        })
        archive.on('entry', async (entry) => {
          try {
            entries += 1
            totalSize += entry.uncompressedSize
            if (entries > MAX_ENTRY_COUNT) throw new Error('场景包文件数量超过 10000')
            if (totalSize > MAX_UNCOMPRESSED_SIZE) throw new Error('场景包解压后不能超过 1 GB')
            if (isUnsafeZipEntry(entry)) throw new Error(`场景包包含不安全路径：${entry.fileName}`)
            const isDirectory = entry.fileName.endsWith('/')
            const normalizedName = isDirectory ? entry.fileName.slice(0, -1) : entry.fileName
            const target = safeSceneJoin(destination, normalizedName)
            if (isDirectory) {
              fs.mkdirSync(target, { recursive: true })
              archive.readEntry()
              return
            }
            fs.mkdirSync(path.dirname(target), { recursive: true })
            archive.openReadStream(entry, async (streamError, readStream) => {
              if (streamError || !readStream) {
                fail(streamError || new Error(`无法读取场景包文件：${entry.fileName}`))
                return
              }
              try {
                await pipeline(readStream, fs.createWriteStream(target, { flags: 'wx' }))
                archive.readEntry()
              } catch (error) {
                fail(error)
              }
            })
          } catch (error) {
            fail(error)
          }
        })
        archive.readEntry()
      })
    })
  }
}

function isUnsafeZipEntry(entry: yauzl.Entry): boolean {
  const unixMode = (entry.externalFileAttributes >>> 16) & 0o170000
  return (
    entry.fileName.includes('\\') ||
    entry.fileName.includes('\0') ||
    entry.fileName.startsWith('/') ||
    entry.fileName.split('/').some((part) => part === '..' || part === '.') ||
    unixMode === 0o120000
  )
}

function listFiles(root: string): string[] {
  const files: string[] = []
  for (const entry of fs.readdirSync(root, { withFileTypes: true })) {
    const target = path.join(root, entry.name)
    if (entry.isDirectory()) files.push(...listFiles(target))
    else if (entry.isFile()) files.push(target)
  }
  return files
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function normalizeRuntimeFormTimeout(value: unknown): number {
  const seconds = Number(value)
  if (!Number.isFinite(seconds) || seconds <= 0) return 15_000
  return Math.min(60_000, Math.max(1_000, Math.round(seconds * 1000)))
}

/** 调用 Grizzly 只读接口；错误信息不包含查询字符串，避免泄露 API Key。 */
function requestGrizzly(apiKey: string, action: string, timeoutMs: number): Promise<string> {
  const url = new URL(GRIZZLY_API_URL)
  url.searchParams.set('api_key', apiKey)
  url.searchParams.set('action', action)
  return new Promise((resolve, reject) => {
    const request = https.get(
      url,
      {
        headers: {
          Accept: 'application/json, text/plain;q=0.9',
          'User-Agent': 'VMOS-Edge-Desktop'
        }
      },
      (response) => {
        let body = ''
        response.setEncoding('utf-8')
        response.on('data', (chunk: string) => {
          body += chunk
          if (Buffer.byteLength(body, 'utf-8') > GRIZZLY_RESPONSE_LIMIT) {
            request.destroy(new Error('Grizzly SMS 响应超过 1 MB'))
          }
        })
        response.on('end', () => {
          if (!response.statusCode || response.statusCode < 200 || response.statusCode >= 300) {
            reject(new Error(`Grizzly SMS ${action} 请求失败：HTTP ${response.statusCode || 0}`))
            return
          }
          const trimmed = body.trim()
          if (!trimmed) {
            reject(new Error(`Grizzly SMS ${action} 返回空响应`))
            return
          }
          if (/^(?:BAD_KEY|BAD_ACTION|SERVICE_UNAVAILABLE_REGION)/i.test(trimmed)) {
            reject(new Error(`Grizzly SMS ${action} 返回错误：${trimmed}`))
            return
          }
          resolve(trimmed)
        })
      }
    )
    request.setTimeout(timeoutMs, () =>
      request.destroy(new Error(`Grizzly SMS ${action} 请求超时`))
    )
    request.on('error', (error) => reject(error))
  })
}

function parseGrizzlyBalance(raw: string): string {
  const match = raw.match(/^ACCESS_BALANCE:([+-]?\d+(?:\.\d+)?)$/i)
  if (!match) throw new Error(`Grizzly SMS getBalance 返回格式无效：${raw.slice(0, 120)}`)
  return match[1]
}

function satisfiesPython(version: string, requirement: string): boolean {
  const minimum = requirement.match(/>=\s*(\d+)\.(\d+)/)
  if (!minimum) return true
  const [major, minor] = version.split('.').map(Number)
  return major > Number(minimum[1]) || (major === Number(minimum[1]) && minor >= Number(minimum[2]))
}

function quoteCommand(value: string): string {
  return `"${value.replaceAll('"', '\\"')}"`
}

function safeExportName(value: string): string {
  return [...value]
    .map((character) =>
      character.charCodeAt(0) < 32 || '<>:"/\\|?*'.includes(character) ? '_' : character
    )
    .join('')
}
