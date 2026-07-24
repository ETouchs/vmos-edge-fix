import { describe, expect, it } from 'vitest'
import { normalizeProxyImportLine } from '../proxyImportNormalizer'

describe('normalizeProxyImportLine', () => {
  it('normalizes host:port:username:password SOCKS5 input', () => {
    expect(normalizeProxyImportLine('82.26.238.214:6521:feeftajo:3yg6eiagk9wu')).toBe(
      'socks5://feeftajo:3yg6eiagk9wu@82.26.238.214:6521'
    )
  })

  it('encodes credentials and preserves colons in the password', () => {
    expect(normalizeProxyImportLine('proxy.example.com:1080:user name:p:a:ss')).toBe(
      'socks5://user%20name:p%3Aa%3Ass@proxy.example.com:1080'
    )
  })

  it('leaves URI formats unchanged in mixed input', () => {
    const uri = 'vless://uuid@proxy.example.com:443?security=tls'
    expect(normalizeProxyImportLine(uri)).toBe(uri)
  })

  it('leaves malformed shorthand unchanged for normal parser validation', () => {
    const invalid = 'proxy.example.com:not-a-port:user:password'
    expect(normalizeProxyImportLine(invalid)).toBe(invalid)
  })
})
