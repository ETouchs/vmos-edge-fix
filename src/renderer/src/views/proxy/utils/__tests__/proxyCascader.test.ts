import { describe, expect, test } from 'vitest'
import type { Group, Proxy } from '@shared/ipc/data.types'
import {
  buildProxyCascaderOptions,
  matchesProxyCascaderKeyword,
  normalizeProxyCascaderValue
} from '../proxyCascader'

const groups: Group[] = [
  { id: 'g2', name: 'Group 2', type: 'proxy', sortIndex: 2, createTime: 2 },
  { id: 'host', name: 'Host Group', type: 'host', sortIndex: 0, createTime: 1 },
  { id: 'g1', name: 'Group 1', type: 'proxy', sortIndex: 1, createTime: 1 },
  { id: 'empty', name: 'Empty', type: 'proxy', sortIndex: 3, createTime: 3 }
]

const createProxy = (id: string, name: string, groupId: string): Proxy => ({
  id,
  groupId,
  name,
  protocol: 'http',
  host: `host-${id}`,
  port: 8080,
  lastCheckStatus: '',
  createTime: 1
})

describe('buildProxyCascaderOptions', () => {
  test('groups proxy records and sorts groups and children', () => {
    const options = buildProxyCascaderOptions(groups, [
      createProxy('p10', 'Proxy-10', 'g1'),
      createProxy('p2', 'Proxy-2', 'g1'),
      createProxy('p3', 'Proxy-3', 'g2')
    ])

    expect(options.map((item) => item.value)).toEqual(['g1', 'g2', 'empty'])
    expect(options[0].children?.map((item) => item.value)).toEqual(['p2', 'p10'])
    expect(options[0].children?.[0].label).toBe('Proxy-2(host-p2:8080)')
  })

  test('keeps empty proxy groups visible but disabled', () => {
    const options = buildProxyCascaderOptions(groups, [])
    expect(options.every((item) => item.disabled)).toBe(true)
    expect(options.find((item) => item.value === 'host')).toBeUndefined()
  })

  test('matches group and proxy labels and emits leaf ids only', () => {
    expect(matchesProxyCascaderKeyword(['Europe', 'Proxy-1(eu.example:8080)'], '', 'europe')).toBe(
      true
    )
    expect(
      matchesProxyCascaderKeyword(['Europe', 'Proxy-1(eu.example:8080)'], '', 'eu.example')
    ).toBe(true)
    expect(normalizeProxyCascaderValue('proxy-id')).toBe('proxy-id')
    expect(normalizeProxyCascaderValue(['group-id', 'proxy-id'])).toBe('')
  })
})
