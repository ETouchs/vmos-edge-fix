import { describe, expect, test } from 'vitest'
import { serializeSceneRuntimeParameters } from '../sceneRuntimeParameters'

describe('场景临时运行参数', () => {
  test('序列化 BI 站国家参数且不补充任何密钥', () => {
    expect(
      serializeSceneRuntimeParameters('bilibili.login', {
        schemaVersion: 1,
        countryCode: '52'
      })
    ).toBe('{"schemaVersion":1,"countryCode":"52"}')
  })

  test('拒绝登录场景未知字段和非法国家代码', () => {
    expect(() => serializeSceneRuntimeParameters('bilibili.login', undefined)).toThrow(
      '缺少运行参数'
    )
    expect(() =>
      serializeSceneRuntimeParameters('bilibili.login', {
        schemaVersion: 1,
        countryCode: '52',
        apiKey: 'secret'
      })
    ).toThrow('字段无效')
    expect(() =>
      serializeSceneRuntimeParameters('bilibili.login', {
        schemaVersion: 1,
        countryCode: '../../escape'
      })
    ).toThrow('有效的接码国家')
  })

  test('拒绝超过上限的通用运行参数', () => {
    expect(() =>
      serializeSceneRuntimeParameters('example.scene', {
        value: 'x'.repeat(17 * 1024)
      })
    ).toThrow('16 KB')
  })
})
