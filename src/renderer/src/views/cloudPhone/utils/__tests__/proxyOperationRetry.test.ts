import { describe, expect, test, vi } from 'vitest'
import { isRequestTimeoutError, retryProxyDeviceOperation } from '../proxyOperationRetry'

describe('proxyOperationRetry', () => {
  test('recognizes Axios request timeouts', () => {
    expect(isRequestTimeoutError(new Error('timeout of 20000ms exceeded'))).toBe(true)
    expect(isRequestTimeoutError({ code: 'ECONNABORTED' })).toBe(true)
    expect(isRequestTimeoutError(new Error('connection refused'))).toBe(false)
  })

  test('retries a timed-out proxy request when enabled', async () => {
    const operation = vi
      .fn<() => Promise<string>>()
      .mockRejectedValueOnce(new Error('timeout of 20000ms exceeded'))
      .mockResolvedValue('ready')

    await expect(
      retryProxyDeviceOperation(operation, undefined, {
        timeoutMs: 100,
        intervalMs: 0,
        retryOnTimeout: true
      })
    ).resolves.toBe('ready')
    expect(operation).toHaveBeenCalledTimes(2)
  })
})
