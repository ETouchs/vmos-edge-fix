import { v4 as uuidv4 } from 'uuid'
import { CONFIG_KEYS } from '@shared/constant'
import type { Proxy, ProxyTestHistory } from '@shared/ipc/data.types'
import {
  PROXY_EVENTS,
  type ProxyBatchCheckProgress,
  type ProxyBatchCheckResult
} from '@shared/ipc/proxy.types'
import type { SQLiteDB } from '../../db/SQLiteDB'
import { ProxyTestHistoryDao } from '../../dao/ProxyTestHistoryDao'
import { sendToMain } from '../../ipc/IpcBus'
import { logger } from '../../logger'
import {
  ProxyCheckWorkerManager,
  type ProxyCheckProgress,
  type ProxyCheckResult
} from '../../workers/ProxyCheckWorkerManager'
import type { ConfigManager } from './ConfigManager'
import type { ProxyManager } from './ProxyManager'

const MAX_CONCURRENCY = 4

export class ProxyBatchTestService {
  private readonly historyDao: ProxyTestHistoryDao
  private running = false

  constructor(
    private readonly proxyManager: ProxyManager,
    private readonly configManager: ConfigManager,
    dbInstance: SQLiteDB
  ) {
    this.historyDao = new ProxyTestHistoryDao(dbInstance)
  }

  public getHistory(proxyId: string, limit = 100): ProxyTestHistory[] {
    return this.historyDao.getByProxyId(proxyId, limit)
  }

  public async run(taskId: string, proxyIds: string[]): Promise<ProxyBatchCheckResult> {
    if (this.running) {
      throw new Error('已有代理检测任务正在执行，请等待完成后重试')
    }

    const idSet = new Set(proxyIds)
    const proxies = this.proxyManager.getProxies().filter((proxy) => idSet.has(proxy.id))
    if (!proxies.length) {
      throw new Error('没有可检测的代理')
    }

    this.running = true
    const timeout = Number(this.configManager.getValue(CONFIG_KEYS.PROXY_CHECK_TIMEOUT) || '5000')
    const providerType =
      this.configManager.getValue(CONFIG_KEYS.PROXY_CHECK_PROVIDER_TYPE) || 'default'
    const apiKey = this.configManager.getValue(CONFIG_KEYS.PROXY_CHECK_API_KEY) || ''
    const workerCount = Math.min(MAX_CONCURRENCY, proxies.length)
    const workers = Array.from({ length: workerCount }, () => new ProxyCheckWorkerManager())

    let nextIndex = 0
    let completed = 0
    let success = 0
    let failed = 0
    const activeChecks = new Map<
      string,
      {
        proxyName: string
        phase: 'testing' | 'retrying'
        attempt: number
        maxAttempts: number
      }
    >()

    const notify = (current?: {
      proxyName: string
      status?: 'success' | 'failed'
      error?: string
      phase?: 'testing' | 'retrying'
      attempt?: number
      maxAttempts?: number
    }) => {
      const progress: ProxyBatchCheckProgress = {
        taskId,
        total: proxies.length,
        completed,
        success,
        failed,
        currentProxyName: current?.proxyName,
        currentStatus: current?.status,
        currentError: current?.error,
        currentPhase: current?.phase,
        currentAttempt: current?.attempt,
        maxAttempts: current?.maxAttempts,
        finished: completed === proxies.length
      }
      sendToMain(PROXY_EVENTS.BATCH_CHECK_PROGRESS, progress)
    }

    notify()

    const runWorker = async (worker: ProxyCheckWorkerManager) => {
      while (nextIndex < proxies.length) {
        const proxy = proxies[nextIndex++]
        const startedAt = Date.now()
        let result: ProxyCheckResult

        const updateActiveProgress = (progress: ProxyCheckProgress) => {
          const activeProgress = {
            proxyName: proxy.name,
            phase: progress.phase,
            attempt: progress.attempt,
            maxAttempts: progress.maxAttempts
          }
          activeChecks.set(proxy.id, activeProgress)
          notify(activeProgress)
        }

        updateActiveProgress({
          phase: 'testing',
          attempt: 1,
          maxAttempts: 6
        })

        try {
          result = await worker.check(
            proxy,
            timeout,
            providerType,
            apiKey,
            true,
            updateActiveProgress
          )
        } catch (error) {
          result = {
            success: false,
            error: error instanceof Error ? error.message : String(error),
            duration: Date.now() - startedAt
          }
        }

        const checkTime = Date.now()
        const status = result.success ? 'success' : 'failed'
        const error = result.success ? '' : result.error || '代理检测失败'
        const attempts = result.attempts || (error.toLowerCase().includes('timeout') ? 6 : 1)
        const duration = result.duration ?? checkTime - startedAt
        const data = result.data || {
          ip: '',
          country: '',
          providerType
        }

        const updates: Partial<Proxy> = {
          lastCheckStatus: status,
          lastCheckError: error,
          lastCheckTime: checkTime
        }
        if (result.success) {
          if (data.ip) updates.ip = data.ip
          if (data.country) updates.country = data.country
          if (data.city) updates.city = data.city
          if (data.timezone) updates.timezone = data.timezone
          if (data.loc) updates.loc = data.loc
        }

        await this.proxyManager.updateProxy(proxy.id, false, updates)
        this.historyDao.addHistory({
          id: uuidv4(),
          taskId,
          proxyId: proxy.id,
          proxyName: proxy.name,
          status,
          error,
          ip: data.ip || '',
          country: data.country || '',
          city: data.city || '',
          timezone: data.timezone || '',
          loc: data.loc || '',
          attempts,
          duration,
          checkTime
        })

        completed++
        if (result.success) {
          success++
        } else {
          failed++
        }
        activeChecks.delete(proxy.id)
        const activeProgress = Array.from(activeChecks.values()).at(-1)
        notify(activeProgress || { proxyName: proxy.name, status, error })
      }
    }

    try {
      await Promise.all(workers.map((worker) => runWorker(worker)))
      return { taskId, total: proxies.length, success, failed }
    } catch (error) {
      logger.error('[ProxyBatchTestService] Batch check failed:', error)
      throw error
    } finally {
      workers.forEach((worker) => worker.destroy())
      this.running = false
    }
  }
}
