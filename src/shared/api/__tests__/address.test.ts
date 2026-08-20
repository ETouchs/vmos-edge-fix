import { describe, expect, test } from 'vitest'
import {
  formatHostForUrl,
  formatHostPort,
  isIpv6Address,
  normalizeHostAddress,
  resolveDiscoveredHostAddress
} from '../address'
import { buildApiUrl } from '../config'
import { buildDeviceApiUrl } from '../controlConfig'

describe('IPv6 address formatting', () => {
  test('recognizes and normalizes compressed and full IPv6 addresses', () => {
    expect(isIpv6Address('2001:db8::1')).toBe(true)
    expect(isIpv6Address('2001:db8:0:0:0:0:0:1')).toBe(true)
    expect(normalizeHostAddress('[2001:DB8:0:0:0:0:0:1]')).toBe('2001:db8::1')
  })

  test('keeps IPv4 and domains unchanged', () => {
    expect(formatHostForUrl('192.168.10.228')).toBe('192.168.10.228')
    expect(formatHostForUrl('edge.example.com')).toBe('edge.example.com')
  })

  test('adds IPv6 brackets exactly once at URL and host-port boundaries', () => {
    expect(formatHostForUrl('2001:db8::1')).toBe('[2001:db8::1]')
    expect(formatHostForUrl('[2001:db8::1]')).toBe('[2001:db8::1]')
    expect(formatHostPort('2001:db8::1', 25011)).toBe('[2001:db8::1]:25011')
  })

  test('builds valid Container and Control API URLs for IPv6', () => {
    expect(buildApiUrl('2001:db8::1', '/v1/get_hardware_cfg')).toBe(
      'http://[2001:db8::1]:18182/v1/get_hardware_cfg'
    )
    expect(buildDeviceApiUrl('2001:db8::1', 'EDGE123', '/base/version_info')).toBe(
      'http://[2001:db8::1]:18182/android_api/v2/EDGE123/base/version_info'
    )
  })

  test('rejects link-local zone IDs until scoped address support is implemented', () => {
    expect(isIpv6Address('fe80::1%en0')).toBe(false)
  })

  test('keeps a registered IPv6 address when IPv4 discovery finds the same host', () => {
    expect(resolveDiscoveredHostAddress('2409:8a20::1', '192.168.10.228')).toBe('2409:8a20::1')
    expect(resolveDiscoveredHostAddress('192.168.10.228', '192.168.10.229')).toBe('192.168.10.229')
  })

  test('keeps a registered domain when discovery finds an IP', () => {
    expect(resolveDiscoveredHostAddress('edge.example.com', '2409:8a20::1')).toBe(
      'edge.example.com'
    )
  })
})
