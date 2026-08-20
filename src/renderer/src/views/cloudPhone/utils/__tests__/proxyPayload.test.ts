import { describe, expect, test } from 'vitest'
import type { Proxy } from '@shared/ipc/data.types'
import { parseProxyEngineType, parseProxyEngineVisible } from '@shared/constant'
import {
  buildProxyPayload,
  createDefaultProxyForm,
  resolveProxyEngineType
} from '../../services/proxyService'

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
  test('uses enhanced mode by default and accepts a configured engine type', () => {
    expect(createDefaultProxyForm().engineType).toBe(1)
    expect(createDefaultProxyForm(0).engineType).toBe(0)
    expect(createDefaultProxyForm(1).engineType).toBe(1)
  })

  test('uses the configured default when the engine selector is hidden', () => {
    expect(resolveProxyEngineType(false, 0, 1)).toBe(1)
    expect(resolveProxyEngineType(false, 1, 0)).toBe(0)
    expect(resolveProxyEngineType(true, 0, 1)).toBe(0)
    expect(resolveProxyEngineType(true, 1, 0)).toBe(1)
  })

  test('falls back to hidden enhanced mode for missing or invalid config', () => {
    expect(parseProxyEngineVisible(undefined)).toBe(false)
    expect(parseProxyEngineVisible('invalid')).toBe(false)
    expect(parseProxyEngineType(undefined)).toBe(1)
    expect(parseProxyEngineType('invalid')).toBe(1)
  })

  test('normalizes legacy string plugin options before sending SS config to CBS', () => {
    const form = { ...createDefaultProxyForm(), id: legacySsProxy.id }

    const payload = buildProxyPayload(form, [legacySsProxy], 'parse failed', {
      ipSimulatorMode: 'custom-params',
      isRestart: false
    }).params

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

    expect(() =>
      buildProxyPayload(form, [proxy], 'parse failed', {
        ipSimulatorMode: 'custom-params',
        isRestart: false
      })
    ).toThrow('parse failed')
  })
})
