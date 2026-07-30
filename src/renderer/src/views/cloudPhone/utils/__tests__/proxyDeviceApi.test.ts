import { beforeEach, describe, expect, test, vi } from 'vitest'
import type { Device } from '@shared/ipc/data.types'

const apiMocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn()
}))

vi.mock('@shared/api', () => ({
  API_CONFIG: {
    PATHS: {
      CLOSE_PROXY: '/android_api/v1/proxy_stop',
      SET_PROXY: '/android_api/v1/proxy_set'
    }
  },
  buildApiUrl: (host: string, path: string) => `http://${host}:18182${path}`,
  request: apiMocks
}))

import { replaceDeviceProxy, restartAndReapplyDeviceProxy } from '../proxyDeviceApi'

const device = {
  id: 'device-1',
  db_id: 'EDGE001',
  host_ip: '192.168.10.228'
} as Device

describe('proxyDeviceApi', () => {
  beforeEach(() => {
    apiMocks.get.mockReset().mockResolvedValue({ code: 200 })
    apiMocks.post.mockReset().mockResolvedValue({ code: 200 })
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
  })

  test('clears the runtime before restart and reapplies the full config afterwards', async () => {
    const events: string[] = []
    apiMocks.get.mockImplementation(async () => {
      events.push('stop')
      return { code: 200 }
    })
    apiMocks.post.mockImplementation(async () => {
      events.push('set')
      return { code: 200 }
    })

    await restartAndReapplyDeviceProxy({
      device,
      params: { engineType: 1 },
      restart: async () => {
        events.push('restart')
      }
    })

    expect(events).toEqual(['stop', 'restart', 'stop', 'set'])
  })

  test('does not set the proxy when cleanup fails', async () => {
    apiMocks.get.mockRejectedValueOnce(new Error('stop failed'))

    await expect(replaceDeviceProxy(device, { engineType: 0 })).rejects.toThrow('stop failed')
    expect(apiMocks.post).not.toHaveBeenCalled()
  })
})
