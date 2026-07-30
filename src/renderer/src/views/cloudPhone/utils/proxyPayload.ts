import { parseUri } from '@vmosedge/proxy-sdk/parser'
import type { Proxy } from '@shared/ipc/data.types'
import { parseCoordinate } from '@renderer/utils'
import { languages } from '../data/languages'

export interface ProxyFormState {
  id: string
  dnsOverProxyDisabled: boolean
  udpDisabled: boolean
  ipSimulatorDisabled: boolean
  isTransferAgent: boolean
  transferAgentId: string
  engineType: number
}

export interface ParsedProxy {
  protocol: Proxy['protocol']
  host: string
  port: number
  username?: string
  password?: string
  rawLink: string
  rawConfig?: Record<string, any>
}

export const createDefaultProxyForm = (): ProxyFormState => ({
  id: '',
  dnsOverProxyDisabled: true,
  udpDisabled: true,
  ipSimulatorDisabled: true,
  isTransferAgent: false,
  transferAgentId: '',
  engineType: 0
})

const proxyNameMap: Partial<Record<Proxy['protocol'], string>> = {
  vmess: 'vmess',
  ss: 'shadowsocks',
  ssr: 'shadowsocksr',
  vless: 'vless'
}

const normalizeProxyRuntimeConfig = (
  config: Record<string, any>,
  parseConfigFailedMessage: string
) => {
  const normalized = { ...config }
  if (typeof normalized['plugin-opts'] !== 'string') return normalized

  const rawPluginOpts = normalized['plugin-opts'].trim()
  if (!rawPluginOpts) {
    delete normalized['plugin-opts']
    return normalized
  }

  try {
    const pluginOpts = JSON.parse(rawPluginOpts)
    if (!pluginOpts || typeof pluginOpts !== 'object' || Array.isArray(pluginOpts)) {
      throw new Error(parseConfigFailedMessage)
    }
    normalized['plugin-opts'] = pluginOpts
    return normalized
  } catch {
    throw new Error(parseConfigFailedMessage)
  }
}

export const mergeProxyConfig = (
  params: Record<string, any>,
  rawLink: string | undefined,
  parseConfigFailedMessage: string
) => {
  if (!rawLink) return params

  if (/^[a-zA-Z][a-zA-Z0-9+\-.]*:\/\//.test(rawLink)) {
    try {
      return {
        ...params,
        ...normalizeProxyRuntimeConfig(parseUri(rawLink), parseConfigFailedMessage)
      }
    } catch {
      throw new Error(parseConfigFailedMessage)
    }
  }

  try {
    return {
      ...params,
      ...normalizeProxyRuntimeConfig(JSON.parse(rawLink), parseConfigFailedMessage)
    }
  } catch {
    throw new Error(parseConfigFailedMessage)
  }
}

const proxyIdentity = (
  proxy: Pick<Proxy, 'protocol' | 'host' | 'port' | 'username' | 'password' | 'rawLink'>
) =>
  proxy.rawLink ||
  `${proxy.protocol}://${proxy.username || ''}:${proxy.password || ''}@${proxy.host}:${proxy.port}`

const computeProxyHash = (identity: string) => {
  let hash = 2166136261
  for (let index = 0; index < identity.length; index++) {
    hash ^= identity.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return (hash >>> 0).toString(16)
}

const buildProxyConfig = (
  proxy: Pick<Proxy, 'protocol' | 'host' | 'port' | 'username' | 'password' | 'rawLink'>,
  parseConfigFailedMessage: string
) => {
  const config: Record<string, any> = {
    ip: proxy.host,
    port: proxy.port,
    proxyName: proxy.protocol
  }

  if (['http', 'https', 'socks5'].includes(proxy.protocol)) {
    config.account = proxy.username
    config.password = proxy.password
  } else {
    const proxyName = proxyNameMap[proxy.protocol]
    if (proxyName && proxy.rawLink) {
      config.proxyName = proxyName
      Object.assign(config, mergeProxyConfig({}, proxy.rawLink, parseConfigFailedMessage))
    }
  }

  config.proxyHash = computeProxyHash(proxyIdentity(proxy))
  return config
}

const buildExtraData = (proxy: Pick<Proxy, 'country' | 'timezone' | 'loc'>, isRestart: boolean) => {
  const language = proxy.country
    ? languages.find((item) => item.countryCode === proxy.country)?.languageCode
    : undefined
  const coordinate = proxy.loc ? parseCoordinate(proxy.loc, 'latlng') : undefined

  return {
    enabled: true,
    country: proxy.country,
    language,
    timezone: proxy.timezone,
    longitude: coordinate?.longitude,
    latitude: coordinate?.latitude,
    isRestart
  }
}

export const buildProxyPayload = (
  form: ProxyFormState,
  proxyList: Proxy[],
  parseConfigFailedMessage: string,
  isRestart: boolean
) => {
  const proxy = proxyList.find((item) => item.id === form.id)
  if (!proxy) throw new Error(parseConfigFailedMessage)

  const transferAgent = form.transferAgentId
    ? proxyList.find((item) => item.id === form.transferAgentId)
    : undefined

  const params: Record<string, any> = {
    dnsOverProxyDisabled: !form.dnsOverProxyDisabled,
    udpDisabled: !form.udpDisabled,
    engineType: Number(form.engineType || 0),
    ip: proxy.host,
    port: proxy.port,
    proxyType: 'proxy',
    proxyName: proxy.protocol,
    nodes: []
  }

  if (transferAgent) {
    params.nodes.push(buildProxyConfig(transferAgent, parseConfigFailedMessage))
  }

  if (['http', 'https', 'socks5'].includes(proxy.protocol)) {
    params.account = proxy.username
    params.password = proxy.password
  } else {
    const proxyName = proxyNameMap[proxy.protocol]
    if (proxyName && proxy.rawLink) {
      params.proxyName = proxyName
      Object.assign(params, mergeProxyConfig({}, proxy.rawLink, parseConfigFailedMessage))
    }
  }

  params.proxyHash = computeProxyHash(proxyIdentity(proxy))
  params.nodes.push(buildProxyConfig(proxy, parseConfigFailedMessage))
  params.extraData = form.ipSimulatorDisabled
    ? buildExtraData(proxy, isRestart)
    : { enabled: false, isRestart: false }

  return params
}

export const parseCustomProxy = (rawLink: string): ParsedProxy => {
  const config: any = parseUri(rawLink.trim())
  return {
    protocol: (config.type === 'http' && config.tls ? 'https' : config.type) as Proxy['protocol'],
    host: config.server || '',
    port: Number(config.port) || 0,
    username: config.username,
    password: config.password,
    rawLink: rawLink.trim(),
    rawConfig: config
  }
}

export const buildCustomProxyPayload = (
  parsed: ParsedProxy,
  form: ProxyFormState,
  proxyInfo: Record<string, any> | null,
  proxyList: Proxy[],
  parseConfigFailedMessage: string,
  isRestart: boolean
) => {
  const proxy = {
    protocol: parsed.protocol,
    host: parsed.host,
    port: parsed.port,
    username: parsed.username,
    password: parsed.password,
    rawLink: parsed.rawLink
  } as Proxy

  const params: Record<string, any> = {
    dnsOverProxyDisabled: !form.dnsOverProxyDisabled,
    udpDisabled: !form.udpDisabled,
    engineType: Number(form.engineType || 0),
    ip: proxy.host,
    port: proxy.port,
    proxyType: 'proxy',
    proxyName: proxy.protocol,
    nodes: []
  }

  if (['http', 'https', 'socks5'].includes(proxy.protocol)) {
    params.account = proxy.username
    params.password = proxy.password
  } else {
    const proxyName = proxyNameMap[proxy.protocol]
    if (proxyName && proxy.rawLink) {
      params.proxyName = proxyName
      Object.assign(params, mergeProxyConfig({}, proxy.rawLink, parseConfigFailedMessage))
    }
  }

  params.proxyHash = computeProxyHash(proxyIdentity(proxy))

  if (form.isTransferAgent && form.transferAgentId) {
    const transferAgent = proxyList.find((item) => item.id === form.transferAgentId)
    if (transferAgent) {
      params.nodes.push(buildProxyConfig(transferAgent, parseConfigFailedMessage))
    }
  }

  params.nodes.push(buildProxyConfig(proxy, parseConfigFailedMessage))

  if (form.ipSimulatorDisabled && proxyInfo) {
    params.extraData = buildExtraData(proxyInfo, isRestart)
  }

  return params
}

export const toProxyCheckPayload = (
  proxy: Pick<Proxy, 'protocol' | 'host' | 'port' | 'username' | 'password' | 'rawLink'>
) => ({
  protocol: proxy.protocol,
  host: proxy.host,
  port: proxy.port,
  username: proxy.username || undefined,
  password: proxy.password || undefined,
  rawLink: proxy.rawLink || undefined
})
