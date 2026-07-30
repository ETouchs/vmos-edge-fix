import type { Device } from '@shared/ipc/data.types'
import { API_CONFIG, buildApiUrl, request } from '@shared/api'

const getProxyApiUrl = (device: Device, path: string) =>
  buildApiUrl(device.host_ip || '', `${path}/${device.db_id || ''}`)

export const stopDeviceProxy = (device: Device, signal?: AbortSignal) =>
  request.get(getProxyApiUrl(device, API_CONFIG.PATHS.CLOSE_PROXY), undefined, { signal })

export const setDeviceProxy = (device: Device, params: Record<string, any>, signal?: AbortSignal) =>
  request.post(getProxyApiUrl(device, API_CONFIG.PATHS.SET_PROXY), params, {
    timeout: 2 * 60 * 1000,
    signal
  })

/**
 * CBS 的标准/增强模式互切和增强模式热更新都依赖先清理旧运行态。
 * 对外保留“设置代理”语义，在客户端内部统一执行 stop -> set。
 */
export const replaceDeviceProxy = async (
  device: Device,
  params: Record<string, any>,
  signal?: AbortSignal
) => {
  await stopDeviceProxy(device, signal)
  return setDeviceProxy(device, params, signal)
}

/**
 * 增强模式随云机重启时，CBS 的自动恢复可能只恢复持久化后的裁剪配置。
 * 重启前先关闭运行态，重启完成后再用客户端完整请求体重新设置。
 */
export const restartAndReapplyDeviceProxy = async ({
  device,
  params,
  restart,
  signal
}: {
  device: Device
  params: Record<string, any>
  restart: () => Promise<void>
  signal?: AbortSignal
}) => {
  await stopDeviceProxy(device, signal)
  await restart()
  return replaceDeviceProxy(device, params, signal)
}
