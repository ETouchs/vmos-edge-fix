import { beforeEach, describe, expect, test, vi } from 'vitest'
import type { Proxy } from '@shared/ipc/data.types'
import { logger } from '../../../logger'

const sendToMainMock = vi.fn()
vi.mock('../../../ipc/IpcBus', () => ({
  sendToMain: (...args: unknown[]) => sendToMainMock(...args)
}))

vi.mock('../../../logger', () => ({
  logger: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() }
}))

const addHistoryMock = vi.fn()
vi.mock('../../../dao/ProxyTestHistoryDao', () => ({
  ProxyTestHistoryDao: vi.fn().mockImplementation(function ProxyTestHistoryDao() {
    return {
      addHistory: (...args: unknown[]) => addHistoryMock(...args),
      pruneHistory: vi.fn().mockReturnValue(0),
      getByProxyId: vi.fn().mockReturnValue([])
    }
  })
}))

type CheckProgress = { attempt: number; maxAttempts: number; phase: 'testing' | 'retrying' }
let checkImpl: (
  proxy: Proxy,
  onProgress: (progress: CheckProgress) => void
) => Promise<{
  success: boolean
  data?: Record<string, unknown>
  error?: string
  attempts?: number
  duration?: number
}>

vi.mock('../../../workers/ProxyCheckWorkerManager', () => ({
  ProxyCheckWorkerManager: vi.fn().mockImplementation(function ProxyCheckWorkerManager() {
    return {
      check: (
        proxy: Proxy,
        _timeout: number,
        _providerType: string,
        _apiKey: string,
        _retryAll: boolean,
        onProgress: (progress: CheckProgress) => void
      ) => checkImpl(proxy, onProgress),
      destroy: vi.fn()
    }
  })
}))

const { ProxyBatchTestService } = await import('../ProxyBatchTestService')

const createProxy = (id: string): Proxy => ({
  id,
  groupId: 'proxy_default',
  name: id,
  protocol: 'http',
  host: '127.0.0.1',
  port: 8080,
  lastCheckStatus: '',
  createTime: 1
})

const taskId = 'task-1'
let proxies: Proxy[]
let updateProxy: ReturnType<typeof vi.fn>
let service: InstanceType<typeof ProxyBatchTestService>

beforeEach(() => {
  sendToMainMock.mockReset()
  addHistoryMock.mockReset()
  vi.mocked(logger.error).mockReset()
  proxies = Array.from({ length: 6 }, (_, index) => createProxy(`p${index}`))
  updateProxy = vi.fn().mockResolvedValue(undefined)
  const proxyManager = { getProxies: () => proxies, updateProxy } as any
  const configManager = { getValue: () => undefined } as any
  service = new ProxyBatchTestService(proxyManager, configManager, {} as any)
})

describe('ProxyBatchTestService cancellation (CR-008)', () => {
  test('cancel() stops the run before all proxies are checked, and releases the lock', async () => {
    const checked: string[] = []
    checkImpl = async (proxy) => {
      checked.push(proxy.id)
      // MAX_CONCURRENCY is 4, so 4 workers are started for the first wave, but each worker
      // call runs synchronously up to its own first await. Cancelling synchronously while
      // p2's check() body is still running (the 3rd worker started) means the 4th worker
      // never even enters its loop, so only p0/p1/p2 get checked here — and p3/p4/p5 never do.
      if (proxy.id === 'p2') service.cancel(taskId)
      return { success: true, data: { ip: '1.1.1.1', country: 'US', providerType: 'default' } }
    }

    const result = await service.run(
      taskId,
      proxies.map((proxy) => proxy.id)
    )

    expect(checked).toEqual(['p0', 'p1', 'p2'])
    expect(result).toMatchObject({ taskId, total: 6, success: 3, failed: 0, cancelled: true })

    const lastProgress = sendToMainMock.mock.calls.at(-1)?.[1]
    expect(lastProgress).toMatchObject({ finished: true })

    // The mutex must be released so a new run can start right away.
    checkImpl = async () => ({ success: true, data: { ip: '1.1.1.1', country: 'US', providerType: 'default' } })
    await expect(service.run(taskId, ['p0'])).resolves.toMatchObject({ cancelled: false })
  })

  test('cancel() is a no-op when no task is running or the taskId does not match', async () => {
    expect(service.cancel('unknown-task')).toBe(false)

    checkImpl = async () => ({ success: true, data: { ip: '1.1.1.1', country: 'US', providerType: 'default' } })
    const runPromise = service.run(taskId, ['p0'])
    expect(service.cancel('a-different-task-id')).toBe(false)
    const result = await runPromise
    expect(result).toMatchObject({ cancelled: false, success: 1 })
  })
})

describe('ProxyBatchTestService write failures (CR-009)', () => {
  test('a failing proxyManager.updateProxy for one proxy is logged and counted as failed, without aborting the rest', async () => {
    const targetIds = proxies.slice(0, 3).map((proxy) => proxy.id)
    checkImpl = async () => ({
      success: true,
      data: { ip: '1.1.1.1', country: 'US', providerType: 'default' }
    })
    updateProxy.mockImplementation(async (id: string) => {
      if (id === 'p1') throw new Error('disk full')
    })

    const result = await service.run(taskId, targetIds)

    expect(result).toMatchObject({ taskId, total: 3, success: 2, failed: 1, cancelled: false })
    // p1's write throws before reaching addHistory, so only the other two get recorded.
    expect(addHistoryMock).toHaveBeenCalledTimes(2)
    expect(logger.error).toHaveBeenCalledWith(
      expect.stringContaining('proxyId=p1'),
      expect.any(Error)
    )
  })

  test('a failing historyDao.addHistory for one proxy is logged and counted as failed, without aborting the rest', async () => {
    const targetIds = proxies.slice(0, 3).map((proxy) => proxy.id)
    checkImpl = async () => ({
      success: true,
      data: { ip: '1.1.1.1', country: 'US', providerType: 'default' }
    })
    addHistoryMock.mockImplementation((entry: { proxyId: string }) => {
      if (entry.proxyId === 'p1') throw new Error('database is locked')
    })

    const result = await service.run(taskId, targetIds)

    expect(result).toMatchObject({ taskId, total: 3, success: 2, failed: 1, cancelled: false })
    // updateProxy already succeeded for all three before addHistory threw for p1.
    expect(updateProxy).toHaveBeenCalledTimes(3)
    expect(logger.error).toHaveBeenCalledWith(
      expect.stringContaining('proxyId=p1'),
      expect.any(Error)
    )
  })
})

describe('ProxyBatchTestService attempts accounting (CR-013)', () => {
  test('when worker.check() rejects after reporting retries, attempts comes from the last known progress, not a guess', async () => {
    checkImpl = async (_proxy, onProgress) => {
      onProgress({ attempt: 2, maxAttempts: 6, phase: 'retrying' })
      onProgress({ attempt: 3, maxAttempts: 6, phase: 'retrying' })
      throw new Error('Proxy check timeout after 30000ms')
    }

    await service.run(taskId, ['p0'])

    expect(addHistoryMock).toHaveBeenCalledWith(expect.objectContaining({ attempts: 3 }))
  })

  test('when worker.check() rejects before any retry progress, attempts is the real first-attempt count (1), not a hardcoded guess', async () => {
    checkImpl = async () => {
      throw new Error('Proxy check timeout after 30000ms')
    }

    await service.run(taskId, ['p0'])

    // Before this fix, a "timeout" in the error text made the code guess attempts = 6.
    // The real answer here is 1: runWorker reports the initial attempt eagerly before
    // worker.check() is even called, and it never got a chance to retry.
    expect(addHistoryMock).toHaveBeenCalledWith(expect.objectContaining({ attempts: 1 }))
  })
})
