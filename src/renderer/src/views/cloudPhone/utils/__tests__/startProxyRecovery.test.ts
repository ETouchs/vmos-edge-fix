import { beforeEach, describe, expect, test, vi } from 'vitest'
import type { Device, Proxy } from '@shared/ipc/data.types'

const proxyApiMocks = vi.hoisted(() => ({
  waitForDeviceRunning: vi.fn(),
  waitForRomReady: vi.fn(),
  getDeviceProxy: vi.fn(),
  resolveLocalProxyChainForSnapshot: vi.fn(),
  buildProxySetParamsFromSnapshot: vi.fn(),
  replaceDeviceProxy: vi.fn()
}))

vi.mock('../proxyDeviceApi', () => proxyApiMocks)

import { restoreProxyAfterDeviceStart, runWithConcurrency } from '../startProxyRecovery'

const device = {
  id: 'device-1',
  db_id: 'EDGE001',
  host_ip: '192.168.10.228'
} as Device

const proxy = {
  id: 'proxy-1',
  protocol: 'socks5',
  host: 'proxy.example.com',
  port: 1080
} as Proxy

describe('restoreProxyAfterDeviceStart', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    proxyApiMocks.waitForDeviceRunning.mockResolvedValue(device)
    proxyApiMocks.waitForRomReady.mockResolvedValue({ code: 200 })
    proxyApiMocks.getDeviceProxy.mockResolvedValue({
      enabled: true,
      engineType: 1,
      proxyConfig: { ip: proxy.host, port: proxy.port, proxyName: proxy.protocol }
    })
    proxyApiMocks.resolveLocalProxyChainForSnapshot.mockReturnValue({
      status: 'matched',
      chain: { exitProxy: proxy }
    })
    proxyApiMocks.buildProxySetParamsFromSnapshot.mockReturnValue({
      engineType: 1,
      proxyName: 'socks5'
    })
    proxyApiMocks.replaceDeviceProxy.mockImplementation(
      async (_device: Device, _params: Record<string, unknown>, _signal: AbortSignal, onPhase) => {
        onPhase?.('closing_proxy')
        onPhase?.('setting_proxy')
      }
    )
  })

  test('waits for startup readiness before rebuilding and replacing the proxy', async () => {
    const phases: string[] = []

    await expect(
      restoreProxyAfterDeviceStart({
        device,
        proxies: [proxy],
        parseConfigFailedMessage: 'parse failed',
        onPhase: (phase) => phases.push(phase)
      })
    ).resolves.toEqual({ status: 'restored', chain: { exitProxy: proxy } })

    expect(proxyApiMocks.waitForDeviceRunning).toHaveBeenCalledWith(device, undefined, {
      transitionObserved: true
    })
    expect(proxyApiMocks.waitForRomReady).toHaveBeenCalledWith(device, undefined)
    expect(proxyApiMocks.getDeviceProxy).toHaveBeenCalledWith(device, undefined)
    expect(proxyApiMocks.replaceDeviceProxy).toHaveBeenCalledWith(
      device,
      { engineType: 1, proxyName: 'socks5' },
      undefined,
      expect.any(Function)
    )
    expect(phases).toEqual([
      'waiting_device',
      'waiting_rom',
      'reading_proxy',
      'closing_proxy',
      'setting_proxy'
    ])
  })

  test('skips replacement when the persisted proxy is not enabled', async () => {
    proxyApiMocks.getDeviceProxy.mockResolvedValue({ enabled: false, proxyConfig: {} })

    await expect(
      restoreProxyAfterDeviceStart({
        device,
        proxies: [proxy],
        parseConfigFailedMessage: 'parse failed'
      })
    ).resolves.toEqual({ status: 'skipped' })

    expect(proxyApiMocks.resolveLocalProxyChainForSnapshot).not.toHaveBeenCalled()
    expect(proxyApiMocks.replaceDeviceProxy).not.toHaveBeenCalled()
  })

  test('reports an unmatched local proxy without sending proxy_set', async () => {
    proxyApiMocks.resolveLocalProxyChainForSnapshot.mockReturnValue({ status: 'not_found' })

    await expect(
      restoreProxyAfterDeviceStart({
        device,
        proxies: [],
        parseConfigFailedMessage: 'parse failed'
      })
    ).resolves.toEqual({ status: 'proxy_not_found' })

    expect(proxyApiMocks.buildProxySetParamsFromSnapshot).not.toHaveBeenCalled()
    expect(proxyApiMocks.replaceDeviceProxy).not.toHaveBeenCalled()
  })

  test('reports duplicate local proxy records without sending proxy_set', async () => {
    const duplicateProxy = { ...proxy, id: 'proxy-2' }
    proxyApiMocks.resolveLocalProxyChainForSnapshot.mockReturnValue({
      status: 'ambiguous',
      proxies: [proxy, duplicateProxy]
    })

    await expect(
      restoreProxyAfterDeviceStart({
        device,
        proxies: [proxy],
        parseConfigFailedMessage: 'parse failed'
      })
    ).resolves.toEqual({ status: 'proxy_ambiguous', proxies: [proxy, duplicateProxy] })

    expect(proxyApiMocks.buildProxySetParamsFromSnapshot).not.toHaveBeenCalled()
    expect(proxyApiMocks.replaceDeviceProxy).not.toHaveBeenCalled()
  })

  test('reports a configuration rebuild failure without sending proxy_set', async () => {
    proxyApiMocks.buildProxySetParamsFromSnapshot.mockReturnValue(undefined)

    await expect(
      restoreProxyAfterDeviceStart({
        device,
        proxies: [proxy],
        parseConfigFailedMessage: 'parse failed'
      })
    ).resolves.toEqual({ status: 'config_unavailable' })

    expect(proxyApiMocks.replaceDeviceProxy).not.toHaveBeenCalled()
  })

  test('limits parallel recovery work to the configured concurrency', async () => {
    let active = 0
    let maxActive = 0

    await runWithConcurrency([1, 2, 3, 4, 5, 6, 7], 3, async () => {
      active += 1
      maxActive = Math.max(maxActive, active)
      await Promise.resolve()
      active -= 1
    })

    expect(maxActive).toBe(3)
  })

  test('stops before reading the proxy when startup readiness fails', async () => {
    proxyApiMocks.waitForRomReady.mockRejectedValue(new Error('ROM timeout'))

    await expect(
      restoreProxyAfterDeviceStart({
        device,
        proxies: [proxy],
        parseConfigFailedMessage: 'parse failed'
      })
    ).rejects.toThrow('ROM timeout')

    expect(proxyApiMocks.getDeviceProxy).not.toHaveBeenCalled()
    expect(proxyApiMocks.replaceDeviceProxy).not.toHaveBeenCalled()
  })
})
