import { v4 as uuidv4 } from 'uuid'
import type {
  Device,
  Host,
  Proxy,
  ProxyDeviceBinding,
  ProxyUsageSummary
} from '@shared/ipc/data.types'
import { API_CONFIG, buildApiUrl } from '@shared/api/config'
import { request } from '@shared/api/request'
import { parseUri } from '@vmosedge/proxy-sdk/parser'
import { logger } from '../../logger'
import { ProxyDeviceBindingDao } from '../../dao/ProxyDeviceBindingDao'
import { ProxyDao } from '../../dao/ProxyDao'
import { DeviceDao } from '../../dao/DeviceDao'
import { HostDao } from '../../dao/HostDao'
import { SQLiteDB } from '../../db/SQLiteDB'

export interface ProxyBindingReconcileResult {
  total: number
  matched: number
  unmatched: number
  failed: number
}

export class ProxyUsageManager {
  private readonly dbInstance = SQLiteDB.getInstance()
  private readonly bindingDao = new ProxyDeviceBindingDao(this.dbInstance)
  private readonly proxyDao = new ProxyDao(this.dbInstance)
  private readonly deviceDao = new DeviceDao(this.dbInstance)
  private readonly hostDao = new HostDao(this.dbInstance)

  private getDeviceKey(device: Pick<Device, 'hostId' | 'host_ip' | 'db_id' | 'id'>): string {
    const hostKey = device.hostId || device.host_ip || 'unknown-host'
    const deviceId = device.db_id || device.id
    if (!deviceId) throw new Error('Device id is required for proxy usage tracking')
    return `${hostKey}:${deviceId}`
  }

  private getProxyHash(
    proxy: Pick<Proxy, 'protocol' | 'host' | 'port' | 'username' | 'password' | 'rawLink'>
  ): string {
    const identity =
      proxy.rawLink ||
      `${proxy.protocol}://${proxy.username || ''}:${proxy.password || ''}@${proxy.host}:${proxy.port}`
    let hash = 2166136261
    for (let index = 0; index < identity.length; index++) {
      hash ^= identity.charCodeAt(index)
      hash = Math.imul(hash, 16777619)
    }
    return (hash >>> 0).toString(16)
  }

  private getHostName(device: Device): string | undefined {
    return device.hostId ? this.hostDao.getById(device.hostId)?.name : undefined
  }

  /**
   * proxy_get 的 nodes 同时包含中转和出口。新版接口用 role=exit 标记出口；
   * 旧版接口没有 role，仍按既有的“中转在前、出口在后”顺序取最后一个节点。
   */
  private getExitConfig(config: any): any | undefined {
    const nodes = Array.isArray(config?.nodes) ? config.nodes : []
    const exitNode = nodes.find((node) => node?.role === 'exit')
    if (exitNode) return exitNode

    // 旧版 CBS 不返回 role；nodes 的最后一个节点是出口。若已经出现其他 role，
    // 说明回包采用新版结构，此时不能把 transit 等节点误当成出口。
    const hasExplicitRole = nodes.some((node) => Boolean(node?.role))
    if (nodes.length > 0 && !hasExplicitRole) return nodes[nodes.length - 1]

    // 兼容没有 nodes 的旧接口：顶层 proxy_config 本身就是出口配置。
    return nodes.length === 0 ? config : undefined
  }

  private isProxyEnabled(config: any): boolean {
    const enabled = config?.enabled ?? config?.enable
    return enabled !== false && enabled !== 'false' && enabled !== 0 && enabled !== '0'
  }

  private getProtocol(config: any): Proxy['protocol'] | undefined {
    const protocolMap: Record<string, Proxy['protocol']> = {
      http: 'http',
      https: 'https',
      socks: 'socks5',
      socks5: 'socks5',
      vmess: 'vmess',
      shadowsocks: 'ss',
      ss: 'ss',
      shadowsocksr: 'ssr',
      ssr: 'ssr',
      vless: 'vless'
    }
    const rawProtocol = String(
      config?.proxyName || config?.protocol || config?.proxyType || ''
    ).toLowerCase()
    return protocolMap[rawProtocol]
  }

  private getComparableProxyConfig(proxy: Proxy): Record<string, any> {
    const config: Record<string, any> = {
      proxyName: proxy.protocol,
      ip: proxy.host,
      host: proxy.host,
      server: proxy.host,
      port: proxy.port,
      account: proxy.username,
      username: proxy.username,
      password: proxy.password
    }
    if (!proxy.rawLink) return config

    try {
      const rawConfig = /^[a-zA-Z][a-zA-Z0-9+\-.]*:\/\//.test(proxy.rawLink)
        ? parseUri(proxy.rawLink)
        : JSON.parse(proxy.rawLink)
      return { ...config, ...rawConfig }
    } catch {
      // 原始链接解析失败时仍可使用代理表中的基础连接字段匹配。
      return config
    }
  }

  private hasSameExitIdentity(localConfig: Record<string, any>, exitConfig: any): boolean {
    const fieldPairs: Array<[string[], string[]]> = [
      [['password'], ['password']],
      [['uuid'], ['uuid']],
      [['id'], ['id', 'uuid']],
      [['cipher'], ['cipher']]
    ]
    return fieldPairs.every(([remoteFields, localFields]) => {
      const remoteValue = remoteFields
        .map((field) => exitConfig?.[field])
        .find((value) => value != null)
      if (remoteValue == null) return true
      const localValue = localFields
        .map((field) => localConfig[field])
        .find((value) => value != null)
      return String(localValue ?? '') === String(remoteValue)
    })
  }

  private getProxiesFromConfig(
    config: any,
    proxies: Proxy[],
    proxiesByHash: Map<string, Proxy[]>
  ): Proxy[] {
    const exitConfig = this.getExitConfig(config)
    if (!exitConfig || !this.isProxyEnabled(config)) return []

    // proxyHash 只接受出口节点自身或顶层出口配置的值，不能从中转节点取值。
    const proxyHash = exitConfig.proxyHash || config?.proxyHash
    if (proxyHash) return proxiesByHash.get(String(proxyHash)) || []

    // 部分 CBS 版本不返回 proxyHash。按出口节点可见的实际连接参数匹配，
    // 故意返回全部命中的代理：代理库可以有多条完全相同的记录。
    const protocol = this.getProtocol(exitConfig)
    const host = exitConfig.ip || exitConfig.host || exitConfig.server
    const port = Number(exitConfig.port)
    if (!protocol || !host || !port) return []

    return proxies.filter((proxy) => {
      if (proxy.protocol !== protocol || proxy.host !== host || Number(proxy.port) !== port)
        return false

      const localConfig = this.getComparableProxyConfig(proxy)
      if (['http', 'https', 'socks5'].includes(protocol)) {
        return (
          (localConfig.account || localConfig.username || '') ===
            (exitConfig.account || exitConfig.username || '') &&
          (localConfig.password || '') === (exitConfig.password || '')
        )
      }

      // 非标准协议的响应字段随服务版本不同而不同。只比对服务明确返回的
      // 身份字段。CBS 可能为 SS 等协议生成运行时 account，它不是本地代理
      // 配置的身份字段，不能参与匹配。
      return this.hasSameExitIdentity(localConfig, exitConfig)
    })
  }

  public bindDevice(proxyId: string, device: Device, verified = false): void {
    this.bindDevices([proxyId], device, verified)
  }

  public bindDevices(proxyIds: string[], device: Device, verified = false): void {
    const uniqueProxyIds = [...new Set(proxyIds)]
    if (!uniqueProxyIds.length) return
    const existingIds = new Set(this.proxyDao.getAllProxies().map((proxy) => proxy.id))
    const missingProxyId = uniqueProxyIds.find((proxyId) => !existingIds.has(proxyId))
    if (missingProxyId) throw new Error(`Proxy not found: ${missingProxyId}`)

    const now = Date.now()
    const deviceKey = this.getDeviceKey(device)
    const deviceId = device.db_id || device.id
    const deviceName = device.user_name || device.adi_name || deviceId
    const hostName = this.getHostName(device)

    this.dbInstance.transaction(() => {
      this.bindingDao.markActiveBindingsExcept(deviceKey, uniqueProxyIds, now)
      const statement = this.dbInstance.db.prepare(
        `INSERT INTO proxy_device_bindings
            (id, proxyId, deviceKey, deviceId, hostId, hostIp, deviceName, hostName, status, firstBoundAt, lastBoundAt, lastVerifiedAt, endedAt)
           VALUES (@id, @proxyId, @deviceKey, @deviceId, @hostId, @hostIp, @deviceName, @hostName, 'active', @now, @now, @verifiedAt, NULL)
           ON CONFLICT(proxyId, deviceKey) DO UPDATE SET
             deviceId = excluded.deviceId,
             hostId = excluded.hostId,
             hostIp = excluded.hostIp,
             deviceName = excluded.deviceName,
             hostName = excluded.hostName,
             status = 'active',
             lastBoundAt = excluded.lastBoundAt,
             lastVerifiedAt = COALESCE(excluded.lastVerifiedAt, proxy_device_bindings.lastVerifiedAt),
             endedAt = NULL`
      )
      uniqueProxyIds.forEach((proxyId) => {
        statement.run({
          id: uuidv4(),
          proxyId,
          deviceKey,
          deviceId,
          hostId: device.hostId || null,
          hostIp: device.host_ip || null,
          deviceName,
          hostName: hostName || null,
          now,
          verifiedAt: verified ? now : null
        })
      })
    })
  }

  public unbindDevice(device: Device, status: 'closed' | 'replaced' = 'closed'): void {
    this.bindingDao.closeActiveBindings(this.getDeviceKey(device), status, Date.now())
  }

  public markDevicesDeleted(devices: Device[]): void {
    const keys = devices.flatMap((device) => {
      try {
        return [this.getDeviceKey(device)]
      } catch {
        return []
      }
    })
    this.bindingDao.markDeleted(keys, Date.now())
  }

  public getUsageDetail(proxyId: string): ProxyDeviceBinding[] {
    return this.bindingDao.getByProxyId(proxyId)
  }

  public getActiveProxiesForDevice(device: Device): Proxy[] {
    const proxiesById = new Map(
      this.proxyDao.getAllProxies().map((proxy) => [proxy.id, proxy] as const)
    )
    return this.bindingDao.getActiveByDeviceKey(this.getDeviceKey(device)).flatMap((binding) => {
      const proxy = proxiesById.get(binding.proxyId)
      return proxy ? [proxy] : []
    })
  }

  public attachSummaries(proxies: Proxy[]): Proxy[] {
    const summaries = this.bindingDao.getSummaries()
    return proxies.map((proxy) => ({
      ...proxy,
      usageSummary: summaries.get(proxy.id) || { historicalBindingCount: 0, currentBindingCount: 0 }
    }))
  }

  public getSummaries(): Map<string, ProxyUsageSummary> {
    return this.bindingDao.getSummaries()
  }

  public async reconcileBindings(): Promise<ProxyBindingReconcileResult> {
    const proxies = this.proxyDao.getAllProxies()
    const proxiesByHash = new Map<string, Proxy[]>()
    proxies.forEach((proxy) => {
      const hash = this.getProxyHash(proxy)
      proxiesByHash.set(hash, [...(proxiesByHash.get(hash) || []), proxy])
    })

    const devices: Device[] = []
    const deviceKeys = new Set<string>()
    this.hostDao.getAll().forEach((host: Host) => {
      if (host.status !== 'online') return
      const hostDevices = this.deviceDao.getByHostId(host.id)
      const candidates = hostDevices.length ? hostDevices : this.deviceDao.getByHostIp(host.ip)
      candidates.forEach((device) => {
        const key = this.getDeviceKey(device)
        if (!deviceKeys.has(key)) {
          deviceKeys.add(key)
          devices.push(device)
        }
      })
    })

    const result: ProxyBindingReconcileResult = {
      total: devices.length,
      matched: 0,
      unmatched: 0,
      failed: 0
    }
    let nextIndex = 0
    const worker = async () => {
      while (nextIndex < devices.length) {
        const device = devices[nextIndex++]
        try {
          const response: any = await request.get(
            buildApiUrl(
              device.host_ip || '',
              `${API_CONFIG.PATHS.GET_CLOUD_PHONE_PROXY}/${device.db_id || device.id}`
            )
          )
          const responseData = response?.data || response || {}
          const config = responseData?.proxy_config || {}
          const matchedProxies = this.getProxiesFromConfig(config, proxies, proxiesByHash)
          if (matchedProxies.length) {
            this.bindDevices(
              matchedProxies.map((proxy) => proxy.id),
              device,
              true
            )
            result.matched++
          } else {
            const exitConfig = this.getExitConfig(config)
            const hasProxy = Boolean(
              this.isProxyEnabled(config) &&
              (exitConfig?.proxyType ||
                exitConfig?.proxyName ||
                exitConfig?.ip ||
                exitConfig?.proxyHash ||
                config?.proxyHash)
            )
            this.unbindDevice(device, hasProxy ? 'replaced' : 'closed')
            result.unmatched++
          }
        } catch (error) {
          result.failed++
          logger.warn('[ProxyUsageManager] reconcile proxy failed', {
            deviceId: device.db_id || device.id,
            hostIp: device.host_ip,
            error: error instanceof Error ? error.message : String(error)
          })
        }
      }
    }
    await Promise.all(Array.from({ length: Math.min(5, devices.length) }, () => worker()))
    return result
  }
}
