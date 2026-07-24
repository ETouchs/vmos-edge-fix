const URI_SCHEME_PATTERN = /^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//

/**
 * Convert host:port:username:password SOCKS5 lines to a standard URI.
 * Other supported proxy URI formats are returned unchanged.
 */
export function normalizeProxyImportLine(line: string): string {
  const raw = line.trim().replace(/^\ufeff/, '')
  if (!raw || URI_SCHEME_PATTERN.test(raw)) return raw

  const parts = raw.split(':')
  if (parts.length < 4) return raw

  const host = parts[0].trim()
  const portText = parts[1].trim()
  const username = parts[2]
  const password = parts.slice(3).join(':')
  const port = Number(portText)

  if (
    !host ||
    !username ||
    !/^\d+$/.test(portText) ||
    !Number.isInteger(port) ||
    port < 1 ||
    port > 65535
  ) {
    return raw
  }

  return `socks5://${encodeURIComponent(username)}:${encodeURIComponent(password)}@${host}:${port}`
}
