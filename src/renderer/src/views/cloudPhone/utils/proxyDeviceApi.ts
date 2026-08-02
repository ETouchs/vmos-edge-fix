import type { Device } from '@shared/ipc/data.types'
import { API_CONFIG, buildApiUrl, request } from '@shared/api'

export type ProxyOperationPhase =
  | 'closing_proxy'
  | 'setting_proxy'
  | 'restarting'
  | 'waiting_device'
  | 'waiting_rom'
  | 'waiting_service'

export interface DeviceProxySnapshot {
  enabled: boolean
  healthy?: boolean
  engineType?: number
}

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
  options: { timeoutMs?: number; pollIntervalMs?: number } = {}
) => {
  const hostIp = device.host_ip || ''
  const dbId = device.db_id || device.id
  const timeoutMs = options.timeoutMs ?? 120 * 1000
  const pollIntervalMs = options.pollIntervalMs ?? 1500

  if (!hostIp || !dbId) throw new Error('Device host and id are required')

  const deadline = Date.now() + timeoutMs
  let lastState: string | undefined

  while (Date.now() <= deadline) {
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
    if (lastState === 'running') return currentDevice

    const remaining = deadline - Date.now()
    if (remaining <= 0) break
    await wait(Math.min(pollIntervalMs, remaining), signal)
  }

  throw new Error(
    `Instance ${dbId} did not return to running state after restart${lastState ? ` (state: ${lastState})` : ''}`
  )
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

  const deadline = Date.now() + timeoutMs
  let lastCode: number | undefined

  while (Date.now() <= deadline) {
    try {
      const response = await request.get<any>(
        buildApiUrl(hostIp, `${API_CONFIG.PATHS.GET_ROM_STATUS}/${dbId}`),
        undefined,
        { signal, timeout: 20 * 1000 }
      )
      lastCode = Number(response?.code)
      if (lastCode === 200) return response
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
}

const isContainerNotReadyError = (error: unknown) => {
  const candidate = error as {
    msg?: unknown
    message?: unknown
    response?: { data?: { msg?: unknown; message?: unknown } }
  }
  const messages = [
    candidate?.msg,
    candidate?.message,
    candidate?.response?.data?.msg,
    candidate?.response?.data?.message
  ]
  return messages.some(
    (message) =>
      typeof message === 'string' &&
      (/container not ready:\s*no ipv4 found for container/i.test(message) ||
        /18183\/api\/setProxy[\s\S]*connection refused/i.test(message))
  )
}

export const stopDeviceProxy = (device: Device, signal?: AbortSignal) =>
  request.get(getProxyApiUrl(device, API_CONFIG.PATHS.CLOSE_PROXY), undefined, { signal })

export const setDeviceProxy = (device: Device, params: Record<string, any>, signal?: AbortSignal) =>
  request.post(getProxyApiUrl(device, API_CONFIG.PATHS.SET_PROXY), params, {
    timeout: 2 * 60 * 1000,
    signal
  })

const isEnabledValue = (value: unknown) =>
  value === true || value === 'true' || value === 1 || value === '1'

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
    engineType: Number.isFinite(Number(data?.engineType)) ? Number(data.engineType) : undefined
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
  const deadline = Date.now() + 120 * 1000
  let lastError: unknown

  while (Date.now() <= deadline) {
    try {
      onPhase?.('closing_proxy')
      await stopDeviceProxy(device, signal)
      onPhase?.('setting_proxy')
      return await setDeviceProxy(device, params, signal)
    } catch (error) {
      if (!isContainerNotReadyError(error)) throw error
      lastError = error
      onPhase?.('waiting_service')

      const remaining = deadline - Date.now()
      if (remaining <= 0) break
      await wait(Math.min(1500, remaining), signal)
    }
  }

  throw lastError || new Error('Container did not become ready before setting proxy')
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
  restart: () => Promise<void>
  signal?: AbortSignal
  onPhase?: (phase: ProxyOperationPhase) => void
}) => {
  onPhase?.('closing_proxy')
  await stopDeviceProxy(device, signal)
  onPhase?.('restarting')
  await restart()
  onPhase?.('waiting_device')
  await waitForDeviceRunning(device, signal)
  onPhase?.('waiting_rom')
  await waitForRomReady(device, signal)
  return replaceDeviceProxy(device, params, signal, onPhase)
}
