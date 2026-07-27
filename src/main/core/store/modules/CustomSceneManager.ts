import { app } from 'electron'
import crypto from 'crypto'
import fs from 'fs'
import path from 'path'
import { pipeline } from 'stream/promises'
import { spawnSync } from 'child_process'
import yaml from 'js-yaml'
import yauzl from 'yauzl'
import { BaseManager } from './BaseManager'
import { CustomSceneDao } from '../../dao/CustomSceneDao'
import type { ConfigManager } from './ConfigManager'
import { CONFIG_KEYS } from '@shared/constant'
import type {
  CustomSceneRecord,
  ImportScenePayload,
  PythonEnvironmentStatus,
  SceneEnvironmentStatus,
  SceneManifest
} from '@shared/ipc/customScene.types'
import { logger } from '../../logger'
import { compareSceneSemver, safeSceneJoin } from './ScenePackageUtils'

const MAX_ARCHIVE_SIZE = 500 * 1024 * 1024
const MAX_UNCOMPRESSED_SIZE = 1024 * 1024 * 1024
const MAX_ENTRY_COUNT = 10_000
const MAX_ICON_SIZE = 5 * 1024 * 1024
const SUPPORTED_SCENE_SDK_MAJOR = 1
const SCENE_ID_PATTERN = /^[a-z0-9]+(?:[._-][a-z0-9]+)+$/
const VERSION_PATTERN =
  /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(?:0|[1-9]\d*|[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|[A-Za-z-][0-9A-Za-z-]*))*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/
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

  public saveConfig(sceneId: string, content: string): void {
    const scene = this.getScene(sceneId)
    const parsed = yaml.load(content)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('config.yaml 根节点必须是 YAML 对象')
    }
    if (Object.prototype.hasOwnProperty.call(parsed, 'device')) {
      throw new Error('设备连接信息必须通过运行参数传入，config.yaml 不得包含 device 节点')
    }
    const temporaryPath = `${scene.configPath}.tmp`
    fs.writeFileSync(temporaryPath, content, 'utf-8')
    fs.renameSync(temporaryPath, scene.configPath)
  }

  public confirmConfig(sceneId: string): CustomSceneRecord {
    const scene = this.getScene(sceneId)
    this.saveConfig(sceneId, this.readConfig(sceneId))
    const pendingPath = path.join(path.dirname(scene.configPath), 'config.yaml.new')
    if (fs.existsSync(pendingPath)) fs.rmSync(pendingPath, { force: true })
    this.sceneDao.update(sceneId, { configState: 'ready', updateTime: Date.now() })
    return this.getScene(sceneId)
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

  public checkEnvironment(sceneId: string): SceneEnvironmentStatus {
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
    const ok = versionReady && pipAvailable && dependenciesReady
    const message = !versionReady
      ? `Python ${python.version} 不满足 ${manifest.python}`
      : !pipAvailable
        ? '当前 Python 未安装 pip'
        : !dependenciesReady
          ? '场景依赖尚未满足，请复制安装命令执行'
          : 'Python 与场景依赖检查通过'
    return {
      ok,
      pythonPath: python.displayPath,
      pythonVersion: python.version,
      pythonRequirement: manifest.python,
      pipAvailable,
      dependenciesReady,
      message,
      installCommand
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
      requestTimeoutDefault: Number(manifest.requestTimeoutDefault)
    }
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
      ...(manifest.icon ? [manifest.icon] : [])
    ]) {
      const target = safeSceneJoin(root, relativePath)
      if (!fs.existsSync(target) || !fs.statSync(target).isFile()) {
        throw new Error(`场景清单引用的文件不存在：${relativePath}`)
      }
    }
    return manifest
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

function satisfiesPython(version: string, requirement: string): boolean {
  const minimum = requirement.match(/>=\s*(\d+)\.(\d+)/)
  if (!minimum) return true
  const [major, minor] = version.split('.').map(Number)
  return major > Number(minimum[1]) || (major === Number(minimum[1]) && minor >= Number(minimum[2]))
}

function quoteCommand(value: string): string {
  return `"${value.replaceAll('"', '\\"')}"`
}
