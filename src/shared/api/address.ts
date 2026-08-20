function stripIpv6Brackets(host: string): string {
  const value = host.trim()
  return value.startsWith('[') && value.endsWith(']') ? value.slice(1, -1) : value
}

/** 判断字符串是否为可用于 URL 的 IPv6 字面量。 */
export function isIpv6Address(host: string): boolean {
  const value = stripIpv6Brackets(host)
  if (!value.includes(':')) return false

  try {
    const hostname = new URL(`http://[${value}]/`).hostname
    return hostname.startsWith('[') && hostname.endsWith(']')
  } catch {
    return false
  }
}

/**
 * 规范化主机地址用于存储和比较。
 * IPv6 去除方括号并按 URL 标准压缩，IPv4 和域名仅去除首尾空白。
 */
export function normalizeHostAddress(host: string): string {
  const value = stripIpv6Brackets(host)
  if (!isIpv6Address(value)) return value

  return new URL(`http://[${value}]/`).hostname.slice(1, -1)
}

/** 将主机地址格式化为 URL authority 中可安全使用的形式。 */
export function formatHostForUrl(host: string): string {
  const value = normalizeHostAddress(host)
  return isIpv6Address(value) ? `[${value}]` : value
}

/** 格式化带端口的网络地址，适用于 ADB 地址等展示。 */
export function formatHostPort(host: string, port: string | number): string {
  return `${formatHostForUrl(host)}:${port}`
}

/**
 * 自动发现的 IP 不覆盖用户手工登记的 IPv6 地址或域名。
 * 域名是动态地址的稳定入口，保留它可以让后续请求重新经过 DNS 解析。
 */
export function resolveDiscoveredHostAddress(existingHost: string, discoveredHost: string): string {
  const existing = normalizeHostAddress(existingHost)
  if (!isIpv6Address(existing) && !/^\d{1,3}(?:\.\d{1,3}){3}$/.test(existing)) {
    return existing
  }
  if (isIpv6Address(existing) && !isIpv6Address(discoveredHost)) {
    return existing
  }
  return normalizeHostAddress(discoveredHost)
}
