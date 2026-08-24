import { toRaw } from 'vue'
import { ipc } from '@renderer/core/ipc'
import { getErrorMessage } from '@shared/api'
import { DATA_EVENTS, type Device, type Proxy } from '@shared/ipc/data.types'
import { PROXY_EVENTS } from '@shared/ipc/proxy.types'
import {
  buildProxyPayload,
  type ApplyProxyOptions,
  type ApplyProxyResult
} from './proxyService'
import {
  applyDeviceProxy,
  stopDeviceProxy,
  type ProxyOperationPhase
} from '../utils/proxyDeviceApi'
import {
  applyDeviceSimulationProfile,
  buildProxySimulationProfile,
  getDeviceLocaleSnapshot,
  hasProxyCountry
} from '../utils/proxySimulation'

type RestartedDevice = Device & { state?: string }

export interface RobustApplyProxyOptions extends ApplyProxyOptions {
  onPhase?: (phase: ProxyOperationPhase) => void
}

interface ApplyCustomProxyOptions {
  device: Device
  params: Record<string, any>
  restartRequired: boolean
  restartFailedMessage: string
  /** 中转代理来自本地代理库，下发前已知，不必等设备应用成功。 */
  transferAgentId?: string
  /**
   * 设备下发成功后再落库，避免远端从未成功也在本地代理库留下记录。
   * 返回值作为出口代理的绑定 id；不传或返回 undefined 时只绑定中转代理（如果有）。
   */
  onApplied?: () => Promise<string | undefined>
  onPhase?: (phase: ProxyOperationPhase) => void
}

const restartDevice = async (device: Device, restartFailedMessage: string) => {
  const response = await ipc.invoke<{
    restartedDevices: RestartedDevice[]
    failedDevices: Device[]
  }>(DATA_EVENTS.DEVICE_RESTARTED, [toRaw(device)])

  if (
    !response.success ||
    !response.data?.restartedDevices?.length ||
    response.data.failedDevices?.length
  ) {
    throw new Error(getErrorMessage(response.error) || restartFailedMessage)
  }

  return (
    response.data.restartedDevices.find((item) => item.db_id === device.db_id) ||
    response.data.restartedDevices[0]
  )
}

/** 一次性建立出口 + 中转代理（如果有）的绑定，避免只记出口导致中转代理被误判为未使用。 */
export const bindProxiesToDevice = async (
  proxyIds: Array<string | undefined>,
  device: Device
) => {
  const ids = [...new Set(proxyIds.filter((id): id is string => Boolean(id)))]
  if (!ids.length) return

  const response = await ipc.invoke(PROXY_EVENTS.BIND_DEVICE, {
    proxyIds: ids,
    device: toRaw(device)
  })
  if (!response.success) {
    console.warn('[ProxyRuntimeService] Failed to record proxy binding', {
      proxyIds: ids,
      deviceId: device.db_id || device.id,
      error: response.error
    })
  }
}

export const closeProxyForDeviceRobust = async (device: Device, successMessage: string) => {
  await stopDeviceProxy(device)

  const response = await ipc.invoke(PROXY_EVENTS.UNBIND_DEVICE, {
    device: toRaw(device),
    status: 'closed'
  })
  if (!response.success) {
    console.warn('[ProxyRuntimeService] Failed to record proxy closure', {
      deviceId: device.db_id || device.id,
      error: response.error
    })
  }

  return { message: successMessage }
}

/**
 * 使用本地代理库生成完整请求，并统一执行关闭旧代理、必要时重启、等待就绪和重新下发。
 */
export const applyProxyToDeviceRobust = async ({
  device,
  form,
  proxyList,
  parseConfigFailedMessage,
  successMessage,
  restartMessage,
  restartFailedMessage,
  autoRestartOnCountryChange = false,
  ipSimulatorMode = 'api',
  extraDataKey = 'extraData',
  isRestart,
  onPhase
}: RobustApplyProxyOptions): Promise<ApplyProxyResult> => {
  const { params, proxy, transferAgent } = buildProxyPayload(
    form,
    proxyList,
    parseConfigFailedMessage,
    { ipSimulatorMode, extraDataKey, isRestart }
  )

  const simulationProfile =
    ipSimulatorMode === 'api' && form.ipSimulatorDisabled
      ? buildProxySimulationProfile(proxy, false)
      : undefined

  if (simulationProfile && !hasProxyCountry(proxy)) {
    throw new Error('Proxy country is required for IP simulation')
  }

  const currentLocale = simulationProfile ? await getDeviceLocaleSnapshot(device) : undefined
  const countryChanged = Boolean(
    simulationProfile?.country && simulationProfile.country !== currentLocale?.country
  )
  const restartRequired = Boolean(isRestart || (countryChanged && autoRestartOnCountryChange))

  await applyDeviceProxy({
    device,
    params,
    restartRequired,
    onPhase,
    beforeRestart: simulationProfile
      ? async () => {
          onPhase?.('applying_device_profile')
          await applyDeviceSimulationProfile(device, simulationProfile, {
            current: currentLocale,
            applyGps: false
          })
        }
      : undefined,
    restart: restartRequired
      ? () => restartDevice(device, restartFailedMessage)
      : undefined
  })

  if (simulationProfile) {
    onPhase?.('applying_device_profile')
    await applyDeviceSimulationProfile(device, simulationProfile, {
      current: restartRequired ? undefined : currentLocale,
      applyLocale: !restartRequired,
      applyGps: true
    })
  }

  await bindProxiesToDevice([proxy.id, transferAgent?.id], device)

  return {
    countryChanged,
    restarted: restartRequired,
    message: restartRequired ? restartMessage : successMessage
  }
}

/** 自定义代理使用调用方生成的请求体，但复用与库代理相同的可靠切换链路。 */
export const applyCustomProxyToDeviceRobust = async ({
  device,
  params,
  restartRequired,
  restartFailedMessage,
  transferAgentId,
  onApplied,
  onPhase
}: ApplyCustomProxyOptions) => {
  await applyDeviceProxy({
    device,
    params,
    restartRequired,
    onPhase,
    restart: restartRequired
      ? () => restartDevice(device, restartFailedMessage)
      : undefined
  })
  const proxyId = await onApplied?.()
  await bindProxiesToDevice([proxyId, transferAgentId], device)
}

export const requiresProxyCountry = (proxy: Proxy | undefined, simulationEnabled: boolean) =>
  simulationEnabled && !hasProxyCountry(proxy)
