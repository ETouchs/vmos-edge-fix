/**
 * Manager 单例管理器
 * 统一管理各个 Manager 实例，确保依赖关系正确
 */
import { GroupManager } from './modules/GroupManager'
import { HostManager } from './modules/HostManager'
import { DeviceManager } from './modules/DeviceManager'
import { ConfigManager } from './modules/ConfigManager'
import { ImageManager } from './modules/ImageManager'
import { AdiManager } from './modules/AdiManager'
import { ProxyManager } from './modules/ProxyManager'
import { ProxyUsageManager } from './modules/ProxyUsageManager'
import { GroupControlManager } from './modules/GroupControlManager'
import { MediaMtxManager } from './modules/MediaMtxManager'
import { AutomationScriptManager } from './modules/AutomationScriptManager'
import { CustomSceneManager } from './modules/CustomSceneManager'
import { SceneProcessManager } from './modules/SceneProcessManager'
import { logger } from '../logger'

// 重新导出类型，保持向后兼容
export type { Group, Host, Device, FlatData } from '@shared/ipc/data.types'

class Managers {
  private static instance: Managers

  public readonly deviceManager: DeviceManager
  public readonly hostManager: HostManager
  public readonly groupManager: GroupManager
  public readonly configManager: ConfigManager
  public readonly imageManager: ImageManager
  public readonly adiManager: AdiManager
  public readonly proxyManager: ProxyManager
  public readonly proxyUsageManager: ProxyUsageManager
  public readonly groupControlManager: GroupControlManager
  public readonly mediaMtxManager: MediaMtxManager
  public readonly automationScriptManager: AutomationScriptManager
  public readonly customSceneManager: CustomSceneManager
  public readonly sceneProcessManager: SceneProcessManager
  private constructor() {
    logger.info('[Managers] Initializing managers...')
    this.configManager = new ConfigManager()
    // 按照依赖顺序初始化
    this.adiManager = new AdiManager()
    this.proxyManager = new ProxyManager()
    this.proxyUsageManager = new ProxyUsageManager()
    this.mediaMtxManager = new MediaMtxManager()
    this.automationScriptManager = new AutomationScriptManager()
    this.customSceneManager = new CustomSceneManager(this.configManager)
    this.sceneProcessManager = new SceneProcessManager(this.customSceneManager, this.configManager)
    this.customSceneManager.setActiveSceneChecker((sceneId) =>
      this.sceneProcessManager.hasActiveScene(sceneId)
    )
    this.deviceManager = new DeviceManager(this.configManager, this.proxyUsageManager)
    this.hostManager = new HostManager(this.deviceManager)
    this.groupManager = new GroupManager(this.hostManager, this.deviceManager, this.proxyManager)
    this.imageManager = new ImageManager(this.configManager)
    this.groupControlManager = new GroupControlManager()
  }

  public static getInstance(): Managers {
    if (!Managers.instance) {
      Managers.instance = new Managers()
    }
    return Managers.instance
  }
}

// 导出单例实例
export const managers = Managers.getInstance()

// 导出各个 Manager 的便捷访问
export const deviceManager = managers.deviceManager
export const hostManager = managers.hostManager
export const groupManager = managers.groupManager
export const configManager = managers.configManager
export const imageManager = managers.imageManager
export const adiManager = managers.adiManager
export const proxyManager = managers.proxyManager
export const proxyUsageManager = managers.proxyUsageManager
export const groupControlManager = managers.groupControlManager
export const mediaMtxManager = managers.mediaMtxManager
export const automationScriptManager = managers.automationScriptManager
export const customSceneManager = managers.customSceneManager
export const sceneProcessManager = managers.sceneProcessManager
