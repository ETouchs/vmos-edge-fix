import type { Device, Proxy } from '@shared/ipc/data.types'
import {
  buildProxySetParamsFromSnapshot,
  getDeviceProxy,
  replaceDeviceProxy,
  resolveLocalProxyChainForSnapshot,
  waitForDeviceRunning,
  waitForRomReady,
  type LocalProxyChain,
  type ProxyOperationPhase
} from './proxyDeviceApi'
import { retryProxyDeviceOperation } from './proxyOperationRetry'

export type StartProxyRecoveryPhase =
  | 'waiting_device'
  | 'waiting_rom'
  | 'reading_proxy'
  | Extract<ProxyOperationPhase, 'closing_proxy' | 'setting_proxy' | 'waiting_service'>

export type StartProxyRecoveryResult =
  | { status: 'restored'; chain: LocalProxyChain }
  | { status: 'skipped' }
  | { status: 'proxy_not_found' }
  | { status: 'proxy_ambiguous'; proxies: Proxy[] }
  | { status: 'config_unavailable' }

export interface StartProxyRecoveryOptions {
  device: Device
  proxies: Proxy[]
  parseConfigFailedMessage: string
  signal?: AbortSignal
  onPhase?: (phase: StartProxyRecoveryPhase) => void
}

export const runWithConcurrency = async <T>(
  items: T[],
  concurrency: number,
  worker: (item: T) => Promise<void>
) => {
  let nextIndex = 0
  const workerCount = Math.min(Math.max(1, concurrency), items.length)
  await Promise.all(
    Array.from({ length: workerCount }, async () => {
      while (nextIndex < items.length) {
        const currentIndex = nextIndex
        nextIndex += 1
        await worker(items[currentIndex])
      }
    })
  )
}

/**
 * 等待开机完成后，根据 proxy_get 中仍处于启用状态的配置恢复代理运行态。
 * proxy_get 只用于识别原配置，proxy_set 请求体始终由本地代理库重新构建。
 */
export const restoreProxyAfterDeviceStart = async ({
  device,
  proxies,
  parseConfigFailedMessage,
  signal,
  onPhase
}: StartProxyRecoveryOptions): Promise<StartProxyRecoveryResult> => {
  onPhase?.('waiting_device')
  await waitForDeviceRunning(device, signal, { transitionObserved: true })

  onPhase?.('waiting_rom')
  await waitForRomReady(device, signal)

  onPhase?.('reading_proxy')
  const snapshot = await retryProxyDeviceOperation(() => getDeviceProxy(device, signal), signal, {
    retryOnTimeout: true
  })
  if (!snapshot.enabled) return { status: 'skipped' }

  const localProxyResolution = resolveLocalProxyChainForSnapshot(snapshot, proxies)
  if (localProxyResolution.status === 'ambiguous') {
    return { status: 'proxy_ambiguous', proxies: localProxyResolution.proxies }
  }
  if (localProxyResolution.status === 'not_found') return { status: 'proxy_not_found' }
  const localProxyChain = localProxyResolution.chain

  const params = buildProxySetParamsFromSnapshot(
    snapshot,
    localProxyChain.exitProxy,
    parseConfigFailedMessage,
    localProxyChain.transferProxy
  )
  if (!params) return { status: 'config_unavailable' }

  await replaceDeviceProxy(device, params, signal, (phase) => {
    if (phase === 'closing_proxy' || phase === 'setting_proxy' || phase === 'waiting_service') {
      onPhase?.(phase)
    }
  })

  return { status: 'restored', chain: localProxyChain }
}
