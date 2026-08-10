import { describe, expect, test } from 'vitest'
import { parseGrizzlyCountries } from '../grizzlyCountries'

describe('Grizzly 国家列表', () => {
  test('优先展示中文名称并在缺少中文时回退英文', () => {
    const countries = parseGrizzlyCountries(
      JSON.stringify([
        { id: 52, eng: 'Thailand', chn: '泰国' },
        { id: 47, eng: 'Yemen', chn: '也门' },
        { id: 16, eng: 'United Kingdom' }
      ])
    )
    expect(countries.find((country) => country.code === '52')?.name).toBe('泰国')
    expect(countries.find((country) => country.code === '47')?.name).toBe('也门')
    expect(countries.find((country) => country.code === '16')?.name).toBe('United Kingdom')
  })

  test('兼容以国家代码为键的对象响应', () => {
    expect(parseGrizzlyCountries(JSON.stringify({ 52: { eng: 'Thailand', zh: '泰国' } }))).toEqual([
      { code: '52', name: '泰国' }
    ])
  })
})
