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
  proxyId?: string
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

const bindProxy = async (proxyId: string | undefined, device: Device) => {
  if (!proxyId) return

  const response = await ipc.invoke(PROXY_EVENTS.BIND_DEVICE, {
    proxyId,
    device: toRaw(device)
  })
  if (!response.success) {
    console.warn('[ProxyRuntimeService] Failed to record proxy binding', {
      proxyId,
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
  const { params, proxy } = buildProxyPayload(form, proxyList, parseConfigFailedMessage, {
    ipSimulatorMode,
    extraDataKey,
    isRestart
  })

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

  await bindProxy(proxy.id, device)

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
  proxyId,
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
  await bindProxy(proxyId, device)
}

export const requiresProxyCountry = (proxy: Proxy | undefined, simulationEnabled: boolean) =>
  simulationEnabled && !hasProxyCountry(proxy)
