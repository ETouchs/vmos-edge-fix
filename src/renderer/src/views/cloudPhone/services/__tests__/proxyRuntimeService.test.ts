import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Device, Proxy } from '@shared/ipc/data.types'
import { ipc } from '@renderer/core/ipc'
import type { ProxyFormModel } from '../proxyService'

vi.mock('@renderer/core/ipc', () => ({
  ipc: { invoke: vi.fn() }
}))

const proxyDeviceApiMocks = vi.hoisted(() => ({
  applyDeviceProxy: vi.fn(),
  stopDeviceProxy: vi.fn()
}))
vi.mock('../../utils/proxyDeviceApi', () => proxyDeviceApiMocks)

vi.mock('../../utils/proxySimulation', () => ({
  applyDeviceSimulationProfile: vi.fn(),
  buildProxySimulationProfile: vi.fn(),
  getDeviceLocaleSnapshot: vi.fn(),
  hasProxyCountry: vi.fn(() => true)
}))

const { applyCustomProxyToDeviceRobust, applyProxyToDeviceRobust, bindProxiesToDevice } =
  await import('../proxyRuntimeService')

const device = { id: 'device-1', db_id: 'EDGE001', host_ip: '192.168.10.228' } as Device

describe('proxyRuntimeService proxy chain binding (CR-003)', () => {
  beforeEach(() => {
    vi.mocked(ipc.invoke).mockReset().mockResolvedValue({ success: true })
    proxyDeviceApiMocks.applyDeviceProxy.mockReset().mockResolvedValue(undefined)
  })

  it('dedupes and drops empty ids before binding, and skips the IPC call when nothing is left', async () => {
    await bindProxiesToDevice(['a', 'a', undefined, 'b'], device)
    expect(ipc.invoke).toHaveBeenCalledWith(
      'PROXY:BIND_DEVICE',
      expect.objectContaining({ proxyIds: ['a', 'b'] })
    )

    vi.mocked(ipc.invoke).mockClear()
    await bindProxiesToDevice([undefined, undefined], device)
    expect(ipc.invoke).not.toHaveBeenCalled()
  })

  it('binds the exit and transfer proxy together after a custom proxy is applied, in one IPC call', async () => {
    await applyCustomProxyToDeviceRobust({
      device,
      params: { engineType: 1 },
      restartRequired: false,
      restartFailedMessage: 'restart failed',
      transferAgentId: 'transfer-1',
      onApplied: async () => 'exit-1'
    })

    expect(proxyDeviceApiMocks.applyDeviceProxy).toHaveBeenCalledTimes(1)
    expect(ipc.invoke).toHaveBeenCalledTimes(1)
    expect(ipc.invoke).toHaveBeenCalledWith(
      'PROXY:BIND_DEVICE',
      expect.objectContaining({ proxyIds: ['exit-1', 'transfer-1'] })
    )
  })

  it('still binds the transfer proxy when saving the custom exit proxy fails', async () => {
    await applyCustomProxyToDeviceRobust({
      device,
      params: { engineType: 1 },
      restartRequired: false,
      restartFailedMessage: 'restart failed',
      transferAgentId: 'transfer-1',
      onApplied: async () => undefined
    })

    expect(ipc.invoke).toHaveBeenCalledWith(
      'PROXY:BIND_DEVICE',
      expect.objectContaining({ proxyIds: ['transfer-1'] })
    )
  })

  it('binds the exit and transfer proxy together for a library proxy chain, in one IPC call', async () => {
    const exitProxy = {
      id: 'exit-1',
      protocol: 'socks5',
      host: 'exit.example.com',
      port: 1080
    } as Proxy
    const transferProxy = {
      id: 'transfer-1',
      protocol: 'socks5',
      host: 'transfer.example.com',
      port: 1081
    } as Proxy
    const form: ProxyFormModel = {
      id: exitProxy.id,
      dnsOverProxyDisabled: true,
      udpDisabled: true,
      ipSimulatorDisabled: false,
      isTransferAgent: true,
      transferAgentId: transferProxy.id,
      engineType: 1
    }

    await applyProxyToDeviceRobust({
      device,
      form,
      proxyList: [exitProxy, transferProxy],
      parseConfigFailedMessage: 'parse failed',
      successMessage: 'ok',
      restartMessage: 'restarted',
      restartFailedMessage: 'restart failed'
    })

    expect(ipc.invoke).toHaveBeenCalledTimes(1)
    expect(ipc.invoke).toHaveBeenCalledWith(
      'PROXY:BIND_DEVICE',
      expect.objectContaining({ proxyIds: ['exit-1', 'transfer-1'] })
    )
  })
})
