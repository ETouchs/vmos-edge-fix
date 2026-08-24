import type { Device, Proxy } from '@shared/ipc/data.types'
import { API_CONFIG, buildApiUrl, request } from '@shared/api'
import { buildProxyPayload } from '../services/proxyService'
import { isProxyContainerNotReadyError } from './proxyOperationRetry'

export type ProxyOperationPhase =
  | 'closing_proxy'
  | 'setting_proxy'
  | 'applying_device_profile'
  | 'restarting'
  | 'waiting_device'
  | 'waiting_rom'
  | 'waiting_service'

export interface DeviceProxySnapshot {
  enabled: boolean
  healthy?: boolean
  engineType?: number
  proxyConfig: Record<string, any>
}

type ProxyOperationLogLevel = 'info' | 'warn' | 'error'
type DeviceRestartMarker = { state?: string } | void

/**
 * Keep diagnostics intentionally limited to operation metadata. In particular, do not pass
 * request URLs, request bodies, or the original error object to the console because those may
 * contain device or proxy credentials.
 */
const logProxyOperation = (
  level: ProxyOperationLogLevel,
  event: string,
  details: Record<string, unknown> = {}
) => {
  const log = level === 'error' ? console.error : level === 'warn' ? console.warn : console.info
  log(`[ProxyDeviceApi] ${event}`, details)
}

const getErrorKind = (error: unknown) => {
  if (isProxyContainerNotReadyError(error)) return 'container_not_ready'
  if (error instanceof Error) return error.name

  if (typeof error === 'object' && error !== null) {
    const code = (error as { code?: unknown }).code
    if (code !== undefined && code !== null) return `code_${String(code)}`
  }

  return typeof error
}

const durationSince = (startedAt: number) => Math.max(0, Date.now() - startedAt)

const getDeviceLogContext = (device: Device) => ({
  deviceId: device.db_id || device.id || 'unknown'
})

const getProxyApiUrl = (device: Device, path: string) =>
  buildApiUrl(device.host_ip || '', `${path}/${device.db_id || ''}`)

const wait = (milliseconds: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    function handleAbort() {
      clearTimeout(timer)
      signal?.removeEventListener('abort', handleAbort)
      reject(signal?.reason || new Error('Request aborted'))
    }

    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', handleAbort)
      resolve()
    }, milliseconds)
    if (!signal) return
    if (signal.aborted) {
      handleAbort()
      return
    }
    signal.addEventListener('abort', handleAbort, { once: true })
  })

export const waitForDeviceRunning = async (
  device: Device,
  signal?: AbortSignal,
  options: {
    timeoutMs?: number
    pollIntervalMs?: number
    transitionObserved?: boolean
  } = {}
) => {
  const hostIp = device.host_ip || ''
  const dbId = device.db_id || device.id
  const timeoutMs = options.timeoutMs ?? 120 * 1000
  const pollIntervalMs = options.pollIntervalMs ?? 1500

  if (!hostIp || !dbId) throw new Error('Device host and id are required')

  const startedAt = Date.now()
  let pollCount = 0
  const deadline = Date.now() + timeoutMs
  let lastState: string | undefined
  let transitionObserved = options.transitionObserved ?? false

  logProxyOperation('info', 'wait_device_running_started', {
    ...getDeviceLogContext(device),
    timeoutMs,
    pollIntervalMs,
    transitionObserved
  })

  try {
    while (Date.now() <= deadline) {
      pollCount += 1
      const response = await request.post<any>(
        buildApiUrl(hostIp, API_CONFIG.PATHS.GET_DB),
        undefined,
        { signal, timeout: 20 * 1000 }
      )
      const devices = response?.data?.list || response?.list
      const currentDevice = Array.isArray(devices)
        ? devices.find((item: Device) => item?.db_id === dbId)
        : undefined

      lastState = currentDevice?.state
      if (lastState && lastState !== 'running') transitionObserved = true
      if (lastState === 'running' && transitionObserved) {
        logProxyOperation('info', 'wait_device_running_succeeded', {
          ...getDeviceLogContext(device),
          durationMs: durationSince(startedAt),
          pollCount
        })
        return currentDevice
      }

      const remaining = deadline - Date.now()
      if (remaining <= 0) break
      await wait(Math.min(pollIntervalMs, remaining), signal)
    }

    throw new Error(
      `Instance ${dbId} did not return to running state after restart${lastState ? ` (state: ${lastState})` : ''}`
    )
  } catch (error) {
    logProxyOperation('error', 'wait_device_running_failed', {
      ...getDeviceLogContext(device),
      durationMs: durationSince(startedAt),
      pollCount,
      errorKind: getErrorKind(error)
    })
    throw error
  }
}

export const waitForRomReady = async (
  device: Device,
  signal?: AbortSignal,
  options: { timeoutMs?: number; pollIntervalMs?: number } = {}
) => {
  const hostIp = device.host_ip || ''
  const dbId = device.db_id || device.id
  const timeoutMs = options.timeoutMs ?? 120 * 1000
  const pollIntervalMs = options.pollIntervalMs ?? 1500

  if (!hostIp || !dbId) throw new Error('Device host and id are required')

  const startedAt = Date.now()
  let pollCount = 0
  const deadline = Date.now() + timeoutMs
  let lastCode: number | undefined

  logProxyOperation('info', 'wait_rom_ready_started', {
    ...getDeviceLogContext(device),
    timeoutMs,
    pollIntervalMs
  })

  try {
    while (Date.now() <= deadline) {
      pollCount += 1
      try {
        const response = await request.get<any>(
          buildApiUrl(hostIp, `${API_CONFIG.PATHS.GET_ROM_STATUS}/${dbId}`),
          undefined,
          { signal, timeout: 20 * 1000 }
        )
        lastCode = Number(response?.code)
        if (lastCode === 200) {
          logProxyOperation('info', 'wait_rom_ready_succeeded', {
            ...getDeviceLogContext(device),
            durationMs: durationSince(startedAt),
            pollCount
          })
          return response
        }
      } catch (error) {
        const errorCode = Number((error as { code?: unknown })?.code)
        if (errorCode !== 0 && errorCode !== 1) throw error
        lastCode = errorCode
      }

      const remaining = deadline - Date.now()
      if (remaining <= 0) break
      await wait(Math.min(pollIntervalMs, remaining), signal)
    }

    throw new Error(
      `Instance ${dbId} ROM did not become ready after restart${lastCode !== undefined ? ` (code: ${lastCode})` : ''}`
    )
  } catch (error) {
    logProxyOperation('error', 'wait_rom_ready_failed', {
      ...getDeviceLogContext(device),
      durationMs: durationSince(startedAt),
      pollCount,
      errorKind: getErrorKind(error)
    })
    throw error
  }
}

export const stopDeviceProxy = async (device: Device, signal?: AbortSignal) => {
  const startedAt = Date.now()
  logProxyOperation('info', 'proxy_stop_started', getDeviceLogContext(device))

  try {
    const response = await request.get(
      getProxyApiUrl(device, API_CONFIG.PATHS.CLOSE_PROXY),
      undefined,
      {
        signal
      }
    )
    logProxyOperation('info', 'proxy_stop_succeeded', {
      ...getDeviceLogContext(device),
      durationMs: durationSince(startedAt)
    })
    return response
  } catch (error) {
    logProxyOperation('error', 'proxy_stop_failed', {
      ...getDeviceLogContext(device),
      durationMs: durationSince(startedAt),
      errorKind: getErrorKind(error)
    })
    throw error
  }
}

export const setDeviceProxy = async (
  device: Device,
  params: Record<string, any>,
  signal?: AbortSignal
) => {
  const startedAt = Date.now()
  logProxyOperation('info', 'proxy_set_started', getDeviceLogContext(device))

  try {
    const response = await request.post(
      getProxyApiUrl(device, API_CONFIG.PATHS.SET_PROXY),
      params,
      {
        timeout: 2 * 60 * 1000,
        signal
      }
    )
    logProxyOperation('info', 'proxy_set_succeeded', {
      ...getDeviceLogContext(device),
      durationMs: durationSince(startedAt)
    })
    return response
  } catch (error) {
    logProxyOperation('error', 'proxy_set_failed', {
      ...getDeviceLogContext(device),
      durationMs: durationSince(startedAt),
      errorKind: getErrorKind(error)
    })
    throw error
  }
}

const isEnabledValue = (value: unknown) =>
  value === true || value === 'true' || value === 1 || value === '1'

const normalizeProxyProtocol = (value: unknown) => {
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
  return protocolMap[String(value || '').toLowerCase()]
}

const normalizeProxyHost = (value: unknown) =>
  String(value || '')
    .trim()
    .replace(/^\[|\]$/g, '')
    .toLowerCase()

const getProxyConfigCandidates = (config: Record<string, any>) => {
  const nodes = Array.isArray(config.nodes) ? config.nodes : []
  const exitNode = nodes.find((node) => node?.role === 'exit')
  if (exitNode) return [exitNode, config]
  if (nodes.length > 0) return [nodes[nodes.length - 1], config]
  return [config]
}

const getProxyAddress = (config: Record<string, any>) => ({
  hosts: [config.ip, config.host, config.server].map(normalizeProxyHost).filter(Boolean),
  port: Number(config.port),
  protocol: normalizeProxyProtocol(config.proxyName ?? config.protocol ?? config.proxyType)
})

type LocalProxyMatchResult =
  | { status: 'matched'; proxy: Proxy }
  | { status: 'not_found' }
  | { status: 'ambiguous'; proxies: Proxy[] }

const resolveLocalProxyForConfig = (
  config: Record<string, any>,
  proxies: Proxy[]
): LocalProxyMatchResult => {
  if (!config || typeof config !== 'object' || Array.isArray(config)) {
    return { status: 'not_found' }
  }

  const address = getProxyAddress(config)
  if (address.hosts.length === 0 || !address.port || !address.protocol) {
    return { status: 'not_found' }
  }

  const matches = proxies.filter((proxy) => {
    const localHosts = [proxy.host, proxy.ip].map(normalizeProxyHost).filter(Boolean)
    return (
      localHosts.some((host) => address.hosts.includes(host)) &&
      Number(proxy.port) === address.port &&
      proxy.protocol === address.protocol
    )
  })
  if (matches.length === 1) return { status: 'matched', proxy: matches[0] }
  return matches.length > 1 ? { status: 'ambiguous', proxies: matches } : { status: 'not_found' }
}

export interface LocalProxyChain {
  exitProxy: Proxy
  transferProxy?: Proxy
}

export type LocalProxyChainResolution =
  | { status: 'matched'; chain: LocalProxyChain }
  | { status: 'not_found' }
  | { status: 'ambiguous'; proxies: Proxy[] }

const resolveProxyCandidates = (
  candidates: Record<string, any>[],
  proxies: Proxy[]
): LocalProxyMatchResult => {
  const ambiguousProxies = new Map<string, Proxy>()
  for (const candidate of candidates) {
    const result = resolveLocalProxyForConfig(candidate, proxies)
    if (result.status === 'matched') return result
    if (result.status === 'ambiguous') {
      result.proxies.forEach((proxy) => ambiguousProxies.set(proxy.id, proxy))
    }
  }
  return ambiguousProxies.size > 0
    ? { status: 'ambiguous', proxies: [...ambiguousProxies.values()] }
    : { status: 'not_found' }
}

/**
 * Resolve the complete proxy chain from proxy_get. The CBS response orders transfer nodes before
 * the exit node; newer versions also mark the exit node with role=exit.
 */
export const resolveLocalProxyChainForSnapshot = (
  snapshot: Pick<DeviceProxySnapshot, 'proxyConfig'>,
  proxies: Proxy[]
): LocalProxyChainResolution => {
  const config = snapshot.proxyConfig
  if (!config || typeof config !== 'object' || Array.isArray(config)) {
    return { status: 'not_found' }
  }

  const nodes = Array.isArray(config.nodes)
    ? config.nodes.filter(
        (node): node is Record<string, any> =>
          Boolean(node) && typeof node === 'object' && !Array.isArray(node)
      )
    : []
  const exitNodeIndex = nodes.findIndex((node) => node.role === 'exit')
  const resolvedExitIndex = exitNodeIndex >= 0 ? exitNodeIndex : nodes.length - 1
  const exitCandidates = getProxyConfigCandidates(config)
  const exitResult = resolveProxyCandidates(exitCandidates, proxies)
  if (exitResult.status !== 'matched') return exitResult

  const transferConfigs = nodes.filter((_, index) => index !== resolvedExitIndex)
  if (transferConfigs.length === 0) {
    return { status: 'matched', chain: { exitProxy: exitResult.proxy } }
  }

  // The current UI and request builder support one transfer agent. Refuse repair rather than
  // silently dropping part of a longer chain.
  if (transferConfigs.length !== 1) return { status: 'not_found' }

  const transferResult = resolveLocalProxyForConfig(transferConfigs[0], proxies)
  if (transferResult.status !== 'matched') return transferResult

  return {
    status: 'matched',
    chain: { exitProxy: exitResult.proxy, transferProxy: transferResult.proxy }
  }
}

export const findLocalProxyChainForSnapshot = (
  snapshot: Pick<DeviceProxySnapshot, 'proxyConfig'>,
  proxies: Proxy[]
): LocalProxyChain | undefined => {
  const result = resolveLocalProxyChainForSnapshot(snapshot, proxies)
  return result.status === 'matched' ? result.chain : undefined
}

/**
 * Match proxy_get's current exit connection by host/IP, port, and protocol only.
 * A proxy_get response is only an identity hint here; it is not used as a proxy_set body.
 */
export const findLocalProxyForSnapshot = (
  snapshot: Pick<DeviceProxySnapshot, 'proxyConfig'>,
  proxies: Proxy[]
): Proxy | undefined => {
  return findLocalProxyChainForSnapshot(snapshot, proxies)?.exitProxy
}

/**
 * Build proxy_set from a proxy library connection. proxy_get is used only for engine/options,
 * so stale runtime-only fields such as an empty dnsServers array are not sent back.
 */
export const buildProxySetParamsFromSnapshot = (
  snapshot: Pick<DeviceProxySnapshot, 'proxyConfig' | 'engineType'>,
  proxy: Proxy | undefined,
  parseConfigFailedMessage: string,
  transferProxy?: Proxy
): Record<string, any> | undefined => {
  if (!proxy) return undefined

  const currentConfig = snapshot.proxyConfig
  if (!currentConfig || typeof currentConfig !== 'object' || Array.isArray(currentConfig)) {
    return undefined
  }

  const dnsOverProxyDisabled =
    typeof currentConfig.dnsOverProxyDisabled === 'boolean'
      ? !currentConfig.dnsOverProxyDisabled
      : true
  const udpDisabled =
    typeof currentConfig.udpDisabled === 'boolean' ? !currentConfig.udpDisabled : true
  const engineType = Number(snapshot.engineType ?? 0)
  if (!Number.isFinite(engineType)) return undefined

  let params: Record<string, any>
  try {
    params = buildProxyPayload(
      {
        id: proxy.id,
        dnsOverProxyDisabled,
        udpDisabled,
        ipSimulatorDisabled: false,
        isTransferAgent: Boolean(transferProxy),
        transferAgentId: transferProxy?.id || '',
        engineType
      },
      transferProxy ? [proxy, transferProxy] : [proxy],
      parseConfigFailedMessage,
      { ipSimulatorMode: 'custom-params', isRestart: false }
    ).params
  } catch {
    return undefined
  }

  params.engineType = engineType

  for (const field of ['bypassDomainList', 'bypassIpList', 'bypassPackageList']) {
    if (Array.isArray(currentConfig[field])) params[field] = [...currentConfig[field]]
  }

  if (Array.isArray(currentConfig.dnsServers)) {
    const dnsServers = currentConfig.dnsServers
      .filter((server: unknown) => typeof server === 'string')
      .map((server: string) => server.trim())
      .filter(Boolean)
    if (dnsServers.length) params.dnsServers = dnsServers
    else delete params.dnsServers
  }

  if (
    currentConfig.extraData &&
    typeof currentConfig.extraData === 'object' &&
    !Array.isArray(currentConfig.extraData)
  ) {
    params.extraData = { ...currentConfig.extraData, isRestart: false }
  }

  return params
}

export const getDeviceProxy = async (
  device: Device,
  signal?: AbortSignal
): Promise<DeviceProxySnapshot> => {
  const response = await request.get<any>(
    getProxyApiUrl(device, API_CONFIG.PATHS.GET_CLOUD_PHONE_PROXY),
    undefined,
    { signal, timeout: 20 * 1000 }
  )
  const data = response?.data || response || {}
  const config = data?.proxy_config || {}
  const configuredEnabled = config?.enabled ?? config?.enable
  const hasProxyConfig = Boolean(
    config?.ip || config?.port || (Array.isArray(config?.nodes) && config.nodes.length > 0)
  )
  const enabled =
    configuredEnabled === undefined ? hasProxyConfig : isEnabledValue(configuredEnabled)
  return {
    enabled,
    healthy: typeof data?.healthy === 'boolean' ? data.healthy : undefined,
    engineType: Number.isFinite(Number(data?.engineType)) ? Number(data.engineType) : undefined,
    proxyConfig: config
  }
}

/**
 * CBS 的标准/增强模式互切和增强模式热更新都依赖先清理旧运行态。
 * 对外保留“设置代理”语义，在客户端内部统一执行 stop -> set。
 */
export const replaceDeviceProxy = async (
  device: Device,
  params: Record<string, any>,
  signal?: AbortSignal,
  onPhase?: (phase: ProxyOperationPhase) => void
) => {
  const startedAt = Date.now()
  const deadline = Date.now() + 120 * 1000
  let lastError: unknown
  let attempt = 0

  logProxyOperation('info', 'proxy_replace_started', getDeviceLogContext(device))

  while (Date.now() <= deadline) {
    attempt += 1
    try {
      onPhase?.('closing_proxy')
      await stopDeviceProxy(device, signal)
      onPhase?.('setting_proxy')
      const response = await setDeviceProxy(device, params, signal)
      logProxyOperation('info', 'proxy_replace_succeeded', {
        ...getDeviceLogContext(device),
        durationMs: durationSince(startedAt),
        attempt
      })
      return response
    } catch (error) {
      if (!isProxyContainerNotReadyError(error)) {
        logProxyOperation('error', 'proxy_replace_failed', {
          ...getDeviceLogContext(device),
          durationMs: durationSince(startedAt),
          attempt,
          errorKind: getErrorKind(error)
        })
        throw error
      }
      lastError = error
      onPhase?.('waiting_service')

      const remaining = deadline - Date.now()
      if (remaining <= 0) break
      logProxyOperation('warn', 'proxy_replace_retrying', {
        ...getDeviceLogContext(device),
        attempt,
        waitMs: Math.min(1500, remaining),
        errorKind: 'container_not_ready'
      })
      await wait(Math.min(1500, remaining), signal)
    }
  }

  const error = lastError || new Error('Container did not become ready before setting proxy')
  logProxyOperation('error', 'proxy_replace_failed', {
    ...getDeviceLogContext(device),
    durationMs: durationSince(startedAt),
    attempt,
    errorKind: getErrorKind(error)
  })
  throw error
}

/**
 * 增强模式随云机重启时，CBS 的自动恢复可能只恢复持久化后的裁剪配置。
 * 重启前先关闭运行态，重启完成后再用客户端完整请求体重新设置。
 */
export const restartAndReapplyDeviceProxy = async ({
  device,
  params,
  restart,
  signal,
  onPhase
}: {
  device: Device
  params: Record<string, any>
  restart: () => Promise<DeviceRestartMarker>
  signal?: AbortSignal
  onPhase?: (phase: ProxyOperationPhase) => void
}) => {
  const startedAt = Date.now()
  logProxyOperation('info', 'proxy_restart_reapply_started', getDeviceLogContext(device))

  try {
    onPhase?.('closing_proxy')
    await stopDeviceProxy(device, signal)
    onPhase?.('restarting')

    const restartStartedAt = Date.now()
    let restartState: string | undefined
    logProxyOperation('info', 'device_reboot_callback_started', getDeviceLogContext(device))
    try {
      const restartResult = await restart()
      restartState = restartResult?.state
      logProxyOperation('info', 'device_reboot_callback_succeeded', {
        ...getDeviceLogContext(device),
        durationMs: durationSince(restartStartedAt),
        restartState
      })
    } catch (error) {
      logProxyOperation('error', 'device_reboot_callback_failed', {
        ...getDeviceLogContext(device),
        durationMs: durationSince(restartStartedAt),
        errorKind: getErrorKind(error)
      })
      throw error
    }

    onPhase?.('waiting_device')
    await waitForDeviceRunning(device, signal, {
      transitionObserved: Boolean(restartState && restartState !== 'running')
    })
    onPhase?.('waiting_rom')
    await waitForRomReady(device, signal)
    // 客户端已经主动完成一次重启，最终下发必须固定 isRestart=false，
    // 否则会用同一个 params 引用把“需要重启”再次告诉 CBS，触发第二次重启。
    const finalParams =
      params.extraData && typeof params.extraData === 'object' && !Array.isArray(params.extraData)
        ? { ...params, extraData: { ...params.extraData, isRestart: false } }
        : params
    const response = await replaceDeviceProxy(device, finalParams, signal, onPhase)
    logProxyOperation('info', 'proxy_restart_reapply_succeeded', {
      ...getDeviceLogContext(device),
      durationMs: durationSince(startedAt)
    })
    return response
  } catch (error) {
    logProxyOperation('error', 'proxy_restart_reapply_failed', {
      ...getDeviceLogContext(device),
      durationMs: durationSince(startedAt),
      errorKind: getErrorKind(error)
    })
    throw error
  }
}

/**
 * 设置代理的统一入口。重启分支不能先调用 replaceDeviceProxy，否则会重复设置。
 */
export const applyDeviceProxy = async ({
  device,
  params,
  restartRequired,
  beforeRestart,
  restart,
  signal,
  onPhase
}: {
  device: Device
  params: Record<string, any>
  restartRequired: boolean
  beforeRestart?: () => Promise<void>
  restart?: () => Promise<DeviceRestartMarker>
  signal?: AbortSignal
  onPhase?: (phase: ProxyOperationPhase) => void
}) => {
  if (!restartRequired) {
    return replaceDeviceProxy(device, params, signal, onPhase)
  }
  if (!restart) throw new Error('Restart callback is required')

  await beforeRestart?.()
  return restartAndReapplyDeviceProxy({ device, params, restart, signal, onPhase })
}
