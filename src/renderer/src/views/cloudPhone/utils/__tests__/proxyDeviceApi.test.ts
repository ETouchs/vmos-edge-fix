import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import type { Device, Proxy } from '@shared/ipc/data.types'

const apiMocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn()
}))

vi.mock('@shared/api', () => ({
  API_CONFIG: {
    PATHS: {
      CLOSE_PROXY: '/android_api/v1/proxy_stop',
      SET_PROXY: '/android_api/v1/proxy_set',
      GET_CLOUD_PHONE_PROXY: '/android_api/v1/proxy_get',
      GET_DB: '/container_api/v1/get_db',
      GET_ROM_STATUS: '/container_api/v1/rom_status',
      SET_DEVICE_COUNTRY: '/android_api/v1/country_set',
      SET_DEVICE_LANGUAGE: '/android_api/v1/language_set',
      SET_DEVICE_TIMEZONE: '/android_api/v1/timezone_set',
      SET_DEVICE_LOCATION: '/android_api/v1/gps_inject'
    }
  },
  buildApiUrl: (host: string, path: string) => `http://${host}:18182${path}`,
  request: apiMocks
}))

import {
  buildProxySetParamsFromSnapshot,
  findLocalProxyChainForSnapshot,
  findLocalProxyForSnapshot,
  getDeviceProxy,
  replaceDeviceProxy,
  resolveLocalProxyChainForSnapshot,
  restartAndReapplyDeviceProxy,
  waitForDeviceRunning,
  waitForRomReady
} from '../proxyDeviceApi'
import { applyDeviceSimulationProfile } from '../proxySimulation'

const device = {
  id: 'device-1',
  db_id: 'EDGE001',
  host_ip: '192.168.10.228'
} as Device

type ConsoleSpy = ReturnType<typeof vi.spyOn>

let infoSpy: ConsoleSpy
let warnSpy: ConsoleSpy
let errorSpy: ConsoleSpy

const findLogDetails = (calls: unknown[][], event: string) => {
  const call = calls.find(([message]) => message === `[ProxyDeviceApi] ${event}`)
  return call?.[1] as Record<string, unknown> | undefined
}

describe('proxyDeviceApi', () => {
  beforeEach(() => {
    apiMocks.get.mockReset().mockResolvedValue({ code: 200 })
    apiMocks.post.mockReset().mockResolvedValue({ code: 200 })
    infoSpy = vi.spyOn(console, 'info').mockImplementation(() => {})
    warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {})
    errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  test('replaces a proxy by stopping the old runtime before setting the new config', async () => {
    const params = { engineType: 1, proxyName: 'socks5' }

    await replaceDeviceProxy(device, params)

    expect(apiMocks.get).toHaveBeenCalledWith(
      'http://192.168.10.228:18182/android_api/v1/proxy_stop/EDGE001',
      undefined,
      { signal: undefined }
    )
    expect(apiMocks.post).toHaveBeenCalledWith(
      'http://192.168.10.228:18182/android_api/v1/proxy_set/EDGE001',
      params,
      { timeout: 120000, signal: undefined }
    )
    expect(apiMocks.get.mock.invocationCallOrder[0]).toBeLessThan(
      apiMocks.post.mock.invocationCallOrder[0]
    )
    expect(findLogDetails(infoSpy.mock.calls, 'proxy_stop_started')).toEqual(
      expect.objectContaining({ deviceId: device.db_id })
    )
    expect(findLogDetails(infoSpy.mock.calls, 'proxy_stop_succeeded')).toEqual(
      expect.objectContaining({ deviceId: device.db_id, durationMs: expect.any(Number) })
    )
    expect(findLogDetails(infoSpy.mock.calls, 'proxy_set_started')).toEqual(
      expect.objectContaining({ deviceId: device.db_id })
    )
    expect(findLogDetails(infoSpy.mock.calls, 'proxy_set_succeeded')).toEqual(
      expect.objectContaining({ deviceId: device.db_id, durationMs: expect.any(Number) })
    )
  })

  test('matches proxy_get with the local proxy and builds a valid proxy_set body', async () => {
    const proxyConfig = {
      enabled: true,
      healthy: true,
      ip: 'proxy.example.com',
      port: 1080,
      proxyType: 'proxy',
      proxyName: 'socks5',
      account: 'proxy-user',
      password: 'proxy-password',
      dnsOverProxyDisabled: false,
      udpDisabled: true,
      dnsServers: [] as string[],
      bypassDomainList: ['localhost'],
      bypassIpList: [],
      bypassPackageList: [],
      nodes: [
        {
          ip: 'proxy.example.com',
          port: 1080,
          role: 'exit',
          proxyName: 'socks5',
          account: 'proxy-user',
          password: 'proxy-password'
        }
      ],
      extraData: { enabled: true, isRestart: true, country: 'US' }
    }
    const localProxy = {
      id: 'proxy-1',
      protocol: 'socks5',
      host: 'proxy.example.com',
      port: 1080,
      username: 'proxy-user',
      password: 'proxy-password'
    } as Proxy
    apiMocks.get.mockResolvedValueOnce({
      data: { engineType: 1, healthy: true, proxy_config: proxyConfig }
    })

    const snapshot = await getDeviceProxy(device)
    const matchedProxy = findLocalProxyForSnapshot(snapshot, [localProxy])
    const params = buildProxySetParamsFromSnapshot(snapshot, matchedProxy, 'parse failed')

    expect(snapshot.proxyConfig).toBe(proxyConfig)
    expect(matchedProxy).toBe(localProxy)
    expect(params).toMatchObject({
      engineType: 1,
      ip: proxyConfig.ip,
      port: proxyConfig.port,
      proxyType: proxyConfig.proxyType,
      proxyName: proxyConfig.proxyName,
      account: localProxy.username,
      password: localProxy.password,
      dnsOverProxyDisabled: proxyConfig.dnsOverProxyDisabled,
      udpDisabled: proxyConfig.udpDisabled,
      bypassDomainList: proxyConfig.bypassDomainList,
      nodes: [expect.objectContaining({ ip: localProxy.host, port: localProxy.port })]
    })
    expect(params).not.toHaveProperty('dnsServers')
    expect(params?.extraData).toEqual({ ...proxyConfig.extraData, isRestart: false })

    proxyConfig.dnsServers = ['1.1.1.1', '']
    const paramsWithDns = buildProxySetParamsFromSnapshot(snapshot, localProxy, 'parse failed')
    expect(paramsWithDns?.dnsServers).toEqual(['1.1.1.1'])
  })

  test('does not prepare a proxy_set body when the local proxy is not found', async () => {
    const snapshot = {
      enabled: true,
      proxyConfig: { ip: 'missing.example.com', port: 1080, proxyName: 'socks5' }
    }

    expect(findLocalProxyForSnapshot(snapshot, [])).toBeUndefined()
    expect(buildProxySetParamsFromSnapshot(snapshot, undefined, 'parse failed')).toBeUndefined()
  })

  test('preserves the transfer node when rebuilding a chained proxy', () => {
    const transferProxy = {
      id: 'transfer-proxy',
      protocol: 'socks5',
      host: 'transfer.example.com',
      port: 1080,
      username: 'transfer-user',
      password: 'transfer-password'
    } as Proxy
    const exitProxy = {
      id: 'exit-proxy',
      protocol: 'socks5',
      host: 'exit.example.com',
      port: 1081,
      username: 'exit-user',
      password: 'exit-password'
    } as Proxy
    const snapshot = {
      enabled: true,
      engineType: 1,
      proxyConfig: {
        ip: exitProxy.host,
        port: exitProxy.port,
        proxyName: exitProxy.protocol,
        nodes: [
          {
            ip: transferProxy.host,
            port: transferProxy.port,
            proxyName: transferProxy.protocol,
            account: transferProxy.username,
            password: transferProxy.password
          },
          {
            role: 'exit',
            ip: exitProxy.host,
            port: exitProxy.port,
            proxyName: exitProxy.protocol,
            account: exitProxy.username,
            password: exitProxy.password
          }
        ]
      }
    }

    const chain = findLocalProxyChainForSnapshot(snapshot, [exitProxy, transferProxy])
    const params = buildProxySetParamsFromSnapshot(
      snapshot,
      chain?.exitProxy,
      'parse failed',
      chain?.transferProxy
    )

    expect(chain).toEqual({ exitProxy, transferProxy })
    expect(params?.nodes).toEqual([
      expect.objectContaining({ ip: transferProxy.host, port: transferProxy.port }),
      expect.objectContaining({ ip: exitProxy.host, port: exitProxy.port })
    ])
  })

  test('matches a chained proxy by host, port, and protocol without comparing credentials', () => {
    const transferProxy = {
      id: 'transfer-proxy',
      protocol: 'ss',
      host: 'transfer.example.com',
      port: 10021,
      rawLink: JSON.stringify({
        type: 'ss',
        server: 'transfer.example.com',
        port: 10021,
        cipher: 'aes-128-gcm',
        password: 'local-transfer-password'
      })
    } as Proxy
    const exitProxy = {
      id: 'exit-proxy',
      protocol: 'socks5',
      host: 'exit.example.com',
      port: 6554,
      username: 'local-user',
      password: 'local-password'
    } as Proxy
    const snapshot = {
      enabled: true,
      proxyConfig: {
        nodes: [
          {
            role: 'transit',
            ip: transferProxy.host,
            port: transferProxy.port,
            proxyName: 'shadowsocks',
            password: 'runtime-transfer-password'
          },
          {
            role: 'exit',
            ip: exitProxy.host,
            port: exitProxy.port,
            proxyName: exitProxy.protocol,
            account: 'runtime-user',
            password: 'runtime-password',
            proxyHash: 'stale-runtime-hash'
          }
        ]
      }
    }

    expect(findLocalProxyChainForSnapshot(snapshot, [exitProxy, transferProxy])).toEqual({
      exitProxy,
      transferProxy
    })
  })

  test('does not match when host, port, or protocol differs', () => {
    const localProxy = {
      id: 'proxy-1',
      protocol: 'socks5',
      host: 'proxy.example.com',
      port: 1080
    } as Proxy

    expect(
      findLocalProxyForSnapshot(
        {
          proxyConfig: { ip: 'other.example.com', port: 1080, proxyName: 'socks5' }
        },
        [localProxy]
      )
    ).toBeUndefined()
    expect(
      findLocalProxyForSnapshot(
        { proxyConfig: { ip: localProxy.host, port: 1081, proxyName: 'socks5' } },
        [localProxy]
      )
    ).toBeUndefined()
    expect(
      findLocalProxyForSnapshot(
        { proxyConfig: { ip: localProxy.host, port: 1080, proxyName: 'http' } },
        [localProxy]
      )
    ).toBeUndefined()
  })

  test('does not match when multiple local proxies share the same address and protocol', () => {
    const firstProxy = {
      id: 'proxy-1',
      protocol: 'socks5',
      host: 'shared.example.com',
      port: 1080,
      username: 'first-user',
      password: 'first-password'
    } as Proxy
    const secondProxy = {
      ...firstProxy,
      id: 'proxy-2',
      username: 'second-user',
      password: 'second-password'
    } as Proxy

    expect(
      findLocalProxyForSnapshot(
        {
          proxyConfig: {
            ip: firstProxy.host,
            port: firstProxy.port,
            proxyName: firstProxy.protocol
          }
        },
        [firstProxy, secondProxy]
      )
    ).toBeUndefined()
    expect(
      resolveLocalProxyChainForSnapshot(
        {
          proxyConfig: {
            ip: firstProxy.host,
            port: firstProxy.port,
            proxyName: firstProxy.protocol
          }
        },
        [firstProxy, secondProxy]
      )
    ).toEqual({ status: 'ambiguous', proxies: [firstProxy, secondProxy] })
  })

  test('reports duplicate transfer proxy records as ambiguous', () => {
    const exitProxy = {
      id: 'exit-proxy',
      protocol: 'socks5',
      host: 'exit.example.com',
      port: 1080
    } as Proxy
    const firstTransferProxy = {
      id: 'transfer-1',
      protocol: 'ss',
      host: 'transfer.example.com',
      port: 10021
    } as Proxy
    const secondTransferProxy = { ...firstTransferProxy, id: 'transfer-2' } as Proxy

    expect(
      resolveLocalProxyChainForSnapshot(
        {
          proxyConfig: {
            nodes: [
              {
                role: 'transit',
                ip: firstTransferProxy.host,
                port: firstTransferProxy.port,
                proxyName: firstTransferProxy.protocol
              },
              {
                role: 'exit',
                ip: exitProxy.host,
                port: exitProxy.port,
                proxyName: exitProxy.protocol
              }
            ]
          }
        },
        [exitProxy, firstTransferProxy, secondTransferProxy]
      )
    ).toEqual({ status: 'ambiguous', proxies: [firstTransferProxy, secondTransferProxy] })
  })

  test('does not repair a chained proxy when the transfer node cannot be restored', () => {
    const exitProxy = {
      id: 'exit-proxy',
      protocol: 'socks5',
      host: 'exit.example.com',
      port: 1081
    } as Proxy
    const snapshot = {
      enabled: true,
      proxyConfig: {
        nodes: [
          { ip: 'missing-transfer.example.com', port: 1080, proxyName: 'socks5' },
          { role: 'exit', ip: exitProxy.host, port: exitProxy.port, proxyName: 'socks5' }
        ]
      }
    }

    expect(findLocalProxyChainForSnapshot(snapshot, [exitProxy])).toBeUndefined()
  })

  test('clears the runtime before restart and reapplies the full config afterwards', async () => {
    const events: string[] = []
    const phases: string[] = []
    apiMocks.get.mockImplementation(async (url: string) => {
      if (url.endsWith('/container_api/v1/rom_status/EDGE001')) {
        events.push('rom')
        return { code: 200 }
      }
      events.push('stop')
      return { code: 200 }
    })
    apiMocks.post.mockImplementation(async (url: string) => {
      if (url.endsWith('/container_api/v1/get_db')) {
        events.push('poll')
        return { data: { list: [{ db_id: device.db_id, state: 'running' }] } }
      }
      events.push('set')
      return { code: 200 }
    })

    await restartAndReapplyDeviceProxy({
      device,
      params: { engineType: 1 },
      restart: async () => {
        events.push('restart')
        return { state: 'rebooting' }
      },
      onPhase: (phase) => phases.push(phase)
    })

    expect(events).toEqual(['stop', 'restart', 'poll', 'rom', 'stop', 'set'])
    expect(phases).toEqual([
      'closing_proxy',
      'restarting',
      'waiting_device',
      'waiting_rom',
      'closing_proxy',
      'setting_proxy'
    ])

    expect(findLogDetails(infoSpy.mock.calls, 'device_reboot_callback_succeeded')).toEqual(
      expect.objectContaining({ durationMs: expect.any(Number) })
    )
    expect(findLogDetails(infoSpy.mock.calls, 'wait_device_running_succeeded')).toEqual(
      expect.objectContaining({ durationMs: expect.any(Number) })
    )
    expect(findLogDetails(infoSpy.mock.calls, 'wait_rom_ready_succeeded')).toEqual(
      expect.objectContaining({ durationMs: expect.any(Number) })
    )
  })

  test('forces isRestart to false on the final proxy_set after the client already restarted', async () => {
    apiMocks.get.mockImplementation(async (url: string) => {
      if (url.endsWith('/container_api/v1/rom_status/EDGE001')) return { code: 200 }
      return { code: 200 }
    })
    apiMocks.post.mockImplementation(async (url: string) => {
      if (url.endsWith('/container_api/v1/get_db')) {
        return { data: { list: [{ db_id: device.db_id, state: 'running' }] } }
      }
      return { code: 200 }
    })

    const params = {
      engineType: 1,
      extraData: { enabled: true, isRestart: true, country: 'US' }
    }

    await restartAndReapplyDeviceProxy({
      device,
      params,
      restart: async () => ({ state: 'rebooting' })
    })

    const setCall = apiMocks.post.mock.calls.find((call: unknown[]) =>
      (call[0] as string).endsWith('/android_api/v1/proxy_set/EDGE001')
    )
    expect(setCall?.[1]).toEqual({
      engineType: 1,
      extraData: { enabled: true, isRestart: false, country: 'US' }
    })
    // The caller's params object must not be mutated so it can be reused elsewhere.
    expect(params.extraData.isRestart).toBe(true)
  })

  test('does not accept the stale running state before a reboot transition', async () => {
    const states = ['running', 'starting', 'running']
    apiMocks.post.mockImplementation(async (url: string) => {
      if (url.endsWith('/container_api/v1/get_db')) {
        return {
          data: { list: [{ db_id: device.db_id, state: states.shift() }] }
        }
      }
      return { code: 200 }
    })

    const result = await waitForDeviceRunning(device, undefined, {
      timeoutMs: 100,
      pollIntervalMs: 0
    })

    expect(result).toEqual(expect.objectContaining({ state: 'running' }))
    expect(apiMocks.post).toHaveBeenCalledTimes(3)
  })

  test('retries stop and set while the container IPv4 is not ready', async () => {
    const phases: string[] = []
    apiMocks.get
      .mockRejectedValueOnce({ msg: 'container not ready: no IPv4 found for container: EDGE001' })
      .mockResolvedValueOnce({ code: 200 })

    await replaceDeviceProxy(device, { engineType: 1 }, undefined, (phase) => phases.push(phase))

    expect(apiMocks.get).toHaveBeenCalledTimes(2)
    expect(apiMocks.post).toHaveBeenCalledTimes(1)
    expect(phases).toEqual(['closing_proxy', 'waiting_service', 'closing_proxy', 'setting_proxy'])
    expect(findLogDetails(warnSpy.mock.calls, 'proxy_replace_retrying')).toEqual(
      expect.objectContaining({ errorKind: 'container_not_ready' })
    )
  })

  test('retries when the Android proxy service has not started listening yet', async () => {
    const phases: string[] = []
    apiMocks.post
      .mockRejectedValueOnce({
        msg: '请求容器失败: Post "http://172.17.0.6:18183/api/setProxy": dial tcp 172.17.0.6:18183: connect: connection refused'
      })
      .mockResolvedValueOnce({ code: 200 })

    await replaceDeviceProxy(device, { engineType: 1 }, undefined, (phase) => phases.push(phase))

    expect(apiMocks.get).toHaveBeenCalledTimes(2)
    expect(apiMocks.post).toHaveBeenCalledTimes(2)
    expect(phases).toEqual([
      'closing_proxy',
      'setting_proxy',
      'waiting_service',
      'closing_proxy',
      'setting_proxy'
    ])
  })

  test('retries while the instance is in the localized starting state', async () => {
    apiMocks.get
      .mockRejectedValueOnce({ msg: '实例未运行，当前状态: starting' })
      .mockResolvedValueOnce({ code: 200 })

    await replaceDeviceProxy(device, { engineType: 1 })

    expect(apiMocks.get).toHaveBeenCalledTimes(2)
    expect(apiMocks.post).toHaveBeenCalledTimes(1)
    expect(findLogDetails(warnSpy.mock.calls, 'proxy_replace_retrying')).toEqual(
      expect.objectContaining({ errorKind: 'container_not_ready' })
    )
  })

  test('retries simulation profile writes while the instance is starting', async () => {
    apiMocks.post
      .mockRejectedValueOnce({ msg: '实例未运行，当前状态: starting' })
      .mockResolvedValueOnce({ code: 200 })

    await applyDeviceSimulationProfile(
      device,
      { enabled: true, country: 'US', isRestart: true },
      { applyGps: false, retryTimeoutMs: 100, retryIntervalMs: 0 }
    )

    expect(apiMocks.post).toHaveBeenCalledTimes(2)
    expect(apiMocks.post).toHaveBeenLastCalledWith(
      'http://192.168.10.228:18182/android_api/v1/country_set/EDGE001',
      { country: 'US' },
      { signal: undefined, timeout: 20000 }
    )
  })

  test('does not set the proxy when cleanup fails', async () => {
    apiMocks.get.mockRejectedValueOnce(new Error('stop failed'))

    await expect(replaceDeviceProxy(device, { engineType: 0 })).rejects.toThrow('stop failed')
    expect(apiMocks.post).not.toHaveBeenCalled()
    expect(findLogDetails(errorSpy.mock.calls, 'proxy_stop_failed')).toEqual(
      expect.objectContaining({ durationMs: expect.any(Number) })
    )
  })

  test('logs wait failures without exposing request or proxy data', async () => {
    const secretParams = {
      engineType: 1,
      proxyName: 'socks5',
      account: 'proxy-user-secret',
      password: 'proxy-password-secret'
    }
    apiMocks.post.mockRejectedValue(new Error('device wait failed'))

    await expect(
      waitForDeviceRunning(device, undefined, { timeoutMs: 100, pollIntervalMs: 0 })
    ).rejects.toThrow('device wait failed')

    await expect(replaceDeviceProxy(device, secretParams)).rejects.toThrow('device wait failed')

    const serializedLogs = JSON.stringify([
      ...infoSpy.mock.calls,
      ...warnSpy.mock.calls,
      ...errorSpy.mock.calls
    ])
    expect(serializedLogs).not.toContain('proxy-user-secret')
    expect(serializedLogs).not.toContain('proxy-password-secret')
    expect(findLogDetails(errorSpy.mock.calls, 'wait_device_running_failed')).toEqual(
      expect.objectContaining({ durationMs: expect.any(Number) })
    )
    expect(findLogDetails(errorSpy.mock.calls, 'proxy_set_failed')).toEqual(
      expect.objectContaining({ durationMs: expect.any(Number) })
    )
  })

  test('logs reboot callback failures with duration metadata', async () => {
    const restartError = new Error('restart failed')

    await expect(
      restartAndReapplyDeviceProxy({
        device,
        params: { engineType: 1 },
        restart: vi.fn().mockRejectedValue(restartError)
      })
    ).rejects.toThrow('restart failed')

    expect(findLogDetails(errorSpy.mock.calls, 'device_reboot_callback_failed')).toEqual(
      expect.objectContaining({ deviceId: device.db_id, durationMs: expect.any(Number) })
    )
  })

  test('logs ROM wait failures with duration metadata', async () => {
    apiMocks.get.mockResolvedValue({ code: 500 })

    await expect(
      waitForRomReady(device, undefined, { timeoutMs: 0, pollIntervalMs: 0 })
    ).rejects.toThrow('ROM did not become ready')

    expect(findLogDetails(errorSpy.mock.calls, 'wait_rom_ready_failed')).toEqual(
      expect.objectContaining({ deviceId: device.db_id, durationMs: expect.any(Number) })
    )
  })
})
