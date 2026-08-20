import type { Device, Proxy } from '@shared/ipc/data.types'
import { API_CONFIG, buildApiUrl, request } from '@shared/api'
import { parseCoordinate } from '@renderer/utils'
import { languages } from '../data/languages'
import { retryProxyDeviceOperation } from './proxyOperationRetry'

export interface ProxySimulationProfile {
  enabled: true
  country?: string
  language?: string
  timezone?: string
  longitude?: number
  latitude?: number
  isRestart: boolean
}

export interface DeviceLocaleSnapshot {
  country?: string
  timezone?: string
}

export const hasProxyCountry = (proxy?: { country?: unknown } | null) =>
  typeof proxy?.country === 'string' && proxy.country.trim().length > 0

export const buildProxySimulationProfile = (
  proxy: Pick<Proxy, 'country' | 'timezone' | 'loc'>,
  isRestart: boolean
): ProxySimulationProfile => {
  const country = typeof proxy.country === 'string' ? proxy.country.trim() || undefined : undefined
  const timezone =
    typeof proxy.timezone === 'string' ? proxy.timezone.trim() || undefined : undefined
  const language = country
    ? languages.find((item) => item.countryCode === country)?.languageCode
    : undefined
  const coordinate = proxy.loc ? parseCoordinate(proxy.loc, 'latlng') : undefined

  return {
    enabled: true,
    country,
    language,
    timezone,
    longitude: coordinate?.longitude,
    latitude: coordinate?.latitude,
    isRestart
  }
}

const getDeviceApiUrl = (device: Device, path: string) =>
  buildApiUrl(device.host_ip || '', `${path}/${device.db_id || device.id || ''}`)

export const getDeviceLocaleSnapshot = async (
  device: Device,
  signal?: AbortSignal
): Promise<DeviceLocaleSnapshot> => {
  const response = await request.get<any>(
    getDeviceApiUrl(device, API_CONFIG.PATHS.GET_DEVICE_COUNTRY_LANGUAGE_TIMEZONE),
    undefined,
    { signal, timeout: 20 * 1000 }
  )
  return {
    country:
      typeof response?.data?.country === 'string'
        ? response.data.country.trim() || undefined
        : undefined,
    timezone:
      typeof response?.data?.timezone === 'string'
        ? response.data.timezone.trim() || undefined
        : undefined
  }
}

export const applyDeviceSimulationProfile = async (
  device: Device,
  profile: ProxySimulationProfile,
  options: {
    current?: DeviceLocaleSnapshot
    applyLocale?: boolean
    applyGps?: boolean
    signal?: AbortSignal
    retryTimeoutMs?: number
    retryIntervalMs?: number
  } = {}
) => {
  const {
    current,
    applyLocale = true,
    applyGps = true,
    signal,
    retryTimeoutMs,
    retryIntervalMs
  } = options
  const requestOptions = { signal, timeout: 20 * 1000 }
  const postWithRetry = (path: string, data: Record<string, unknown>) =>
    retryProxyDeviceOperation(
      () => request.post(getDeviceApiUrl(device, path), data, requestOptions),
      signal,
      { timeoutMs: retryTimeoutMs, intervalMs: retryIntervalMs }
    )

  if (applyLocale) {
    if (profile.country && profile.country !== current?.country) {
      await postWithRetry(API_CONFIG.PATHS.SET_DEVICE_COUNTRY, { country: profile.country })
    }

    if (profile.country && profile.language) {
      await postWithRetry(API_CONFIG.PATHS.SET_DEVICE_LANGUAGE, {
        country: profile.country,
        language: profile.language
      })
    }

    if (profile.timezone && profile.timezone !== current?.timezone) {
      await postWithRetry(API_CONFIG.PATHS.SET_DEVICE_TIMEZONE, {
        timezone: profile.timezone
      })
    }
  }

  if (
    applyGps &&
    typeof profile.longitude === 'number' &&
    Number.isFinite(profile.longitude) &&
    typeof profile.latitude === 'number' &&
    Number.isFinite(profile.latitude)
  ) {
    await postWithRetry(API_CONFIG.PATHS.SET_DEVICE_LOCATION, {
      longitude: profile.longitude,
      latitude: profile.latitude
    })
  }
}

export const summarizeMissingProxyCountries = (
  proxyIds: string[],
  proxies: Pick<Proxy, 'id' | 'country'>[]
) => {
  const proxyMap = new Map(proxies.map((proxy) => [proxy.id, proxy]))
  const missingIds = proxyIds.filter((proxyId) => !hasProxyCountry(proxyMap.get(proxyId)))
  return {
    proxyCount: new Set(missingIds).size,
    deviceCount: missingIds.length
  }
}
