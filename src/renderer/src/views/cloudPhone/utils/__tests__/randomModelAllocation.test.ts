import { describe, expect, test } from 'vitest'
import { addIpv4Offset, buildShuffledCycle } from '../randomModelAllocation'

describe('buildShuffledCycle', () => {
  test('shuffles without changing the source and cycles after all items are used', () => {
    const source = ['a', 'b', 'c', 'd']

    const result = buildShuffledCycle(source, 6, () => 0)

    expect(source).toEqual(['a', 'b', 'c', 'd'])
    expect(result).toEqual(['b', 'c', 'd', 'a', 'b', 'c'])
    expect(new Set(result.slice(0, source.length))).toEqual(new Set(source))
  })

  test('returns an empty sequence when there are no candidates', () => {
    expect(buildShuffledCycle([], 3)).toEqual([])
  })
})

describe('addIpv4Offset', () => {
  test('increments across octet boundaries', () => {
    expect(addIpv4Offset('192.168.1.254', 2)).toBe('192.168.2.0')
  })

  test('rejects invalid addresses and overflow', () => {
    expect(() => addIpv4Offset('192.168.1.999', 1)).toThrow()
    expect(() => addIpv4Offset('255.255.255.255', 1)).toThrow()
  })
})
