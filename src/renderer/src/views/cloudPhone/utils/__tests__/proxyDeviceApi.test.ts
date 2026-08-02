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
      SET_PROXY: '/android_api/v1/proxy_set',
      GET_DB: '/container_api/v1/get_db',
      GET_ROM_STATUS: '/container_api/v1/rom_status'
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
      }
    })

    expect(events).toEqual(['stop', 'restart', 'poll', 'rom', 'stop', 'set'])
  })

  test('retries stop and set while the container IPv4 is not ready', async () => {
    apiMocks.get
      .mockRejectedValueOnce({ msg: 'container not ready: no IPv4 found for container: EDGE001' })
      .mockResolvedValueOnce({ code: 200 })

    await replaceDeviceProxy(device, { engineType: 1 })

    expect(apiMocks.get).toHaveBeenCalledTimes(2)
    expect(apiMocks.post).toHaveBeenCalledTimes(1)
  })

  test('retries when the Android proxy service has not started listening yet', async () => {
    apiMocks.post
      .mockRejectedValueOnce({
        msg: '请求容器失败: Post "http://172.17.0.6:18183/api/setProxy": dial tcp 172.17.0.6:18183: connect: connection refused'
      })
      .mockResolvedValueOnce({ code: 200 })

    await replaceDeviceProxy(device, { engineType: 1 })

    expect(apiMocks.get).toHaveBeenCalledTimes(2)
    expect(apiMocks.post).toHaveBeenCalledTimes(2)
  })

  test('does not set the proxy when cleanup fails', async () => {
    apiMocks.get.mockRejectedValueOnce(new Error('stop failed'))

    await expect(replaceDeviceProxy(device, { engineType: 0 })).rejects.toThrow('stop failed')
    expect(apiMocks.post).not.toHaveBeenCalled()
  })
})
