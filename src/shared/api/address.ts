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

/** IPv4 自动发现不覆盖同一主机已经登记的 IPv6 地址。 */
export function resolveDiscoveredHostAddress(existingHost: string, discoveredHost: string): string {
  if (isIpv6Address(existingHost) && !isIpv6Address(discoveredHost)) {
    return normalizeHostAddress(existingHost)
  }
  return normalizeHostAddress(discoveredHost)
}
