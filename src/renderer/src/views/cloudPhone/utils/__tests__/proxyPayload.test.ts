import { describe, expect, test } from 'vitest'
import type { Proxy } from '@shared/ipc/data.types'
import { buildProxyPayload, createDefaultProxyForm } from '../proxyPayload'

const legacySsProxy = {
  id: 'proxy-1',
  groupId: 'proxy_default',
  name: 'legacy-ss',
  protocol: 'ss',
  host: 'relay.example.com',
  port: 10021,
  rawLink: JSON.stringify({
    type: 'ss',
    server: 'relay.example.com',
    port: 10021,
    cipher: 'aes-128-gcm',
    password: 'secret',
    plugin: 'obfs',
    'plugin-opts': JSON.stringify({ mode: 'http', host: 'example.com' })
  }),
  lastCheckStatus: '',
  createTime: 0
} as Proxy

describe('proxyPayload', () => {
  test('normalizes legacy string plugin options before sending SS config to CBS', () => {
    const form = { ...createDefaultProxyForm(), id: legacySsProxy.id }

    const payload = buildProxyPayload(form, [legacySsProxy], 'parse failed', false)

    expect(payload['plugin-opts']).toEqual({ mode: 'http', host: 'example.com' })
    expect(payload.nodes[0]['plugin-opts']).toEqual({ mode: 'http', host: 'example.com' })
  })

  test('rejects malformed legacy plugin options instead of reporting a false setup success', () => {
    const form = { ...createDefaultProxyForm(), id: legacySsProxy.id }
    const proxy = {
      ...legacySsProxy,
      rawLink: JSON.stringify({
        type: 'ss',
        server: 'relay.example.com',
        port: 10021,
        'plugin-opts': 'mode=http'
      })
    }

    expect(() => buildProxyPayload(form, [proxy], 'parse failed', false)).toThrow('parse failed')
  })
})
