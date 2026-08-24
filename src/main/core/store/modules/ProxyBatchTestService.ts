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
  private currentTaskId: string | undefined
  private cancelRequested = false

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

  /**
   * 请求取消正在执行的批量检测。只停止领取新代理，已经在检测中的代理会跑完当次尝试。
   * taskId 不匹配（比如取消请求针对的是上一次已经结束的任务）时返回 false，不影响当前任务。
   */
  public cancel(taskId: string): boolean {
    if (!this.running || taskId !== this.currentTaskId) return false
    this.cancelRequested = true
    logger.info(`[ProxyBatchTestService] Cancel requested: taskId=${taskId}`)
    return true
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
    this.currentTaskId = taskId
    this.cancelRequested = false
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
        // 取消后不会再有新代理进入队列，即便 completed 没到 total 也应视为已结束，
        // 否则渲染进程的“运行中”状态会一直卡住，无法关闭弹窗或发起新任务。
        finished: completed === proxies.length || this.cancelRequested
      }
      sendToMain(PROXY_EVENTS.BATCH_CHECK_PROGRESS, progress)
    }

    notify()

    const runWorker = async (worker: ProxyCheckWorkerManager) => {
      while (nextIndex < proxies.length && !this.cancelRequested) {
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
        // worker 在返回 'result' 消息时始终带真实 attempts；只有 worker.check() 本身被拒绝
        // （超时、崩溃）时才会走到这里缺失 attempts。这种情况下用 activeChecks 里最后一次
        // 进度上报记录到的尝试次数（下发失败前的真实值），而不是靠错误文案去猜——错误信息
        // 一旦本地化或改文案，猜测就会失真。两者都拿不到时才写 null，不编造一个默认值。
        const attempts = result.attempts ?? activeChecks.get(proxy.id)?.attempt ?? null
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

        // 写库失败（磁盘满、库锁、约束冲突等）单独兜底：只记日志、把这条计入失败，
        // 不能让异常冒泡到 Promise.all 中断整批任务，导致已完成的进度也不再上报。
        let persisted = true
        try {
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
        } catch (writeError) {
          persisted = false
          logger.error(
            `[ProxyBatchTestService] Failed to persist check result: proxyId=${proxy.id}`,
            writeError
          )
        }

        completed++
        if (result.success && persisted) {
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
      // 保证取消时也会推一次带 finished:true 的进度，即便取消发生在两个设备之间、
      // 没有触发上面循环体里的那次 notify()。
      notify()
      return { taskId, total: proxies.length, success, failed, cancelled: this.cancelRequested }
    } catch (error) {
      logger.error('[ProxyBatchTestService] Batch check failed:', error)
      throw error
    } finally {
      workers.forEach((worker) => worker.destroy())
      this.running = false
      this.currentTaskId = undefined
      this.cancelRequested = false
      try {
        const pruned = this.historyDao.pruneHistory()
        if (pruned > 0) {
          logger.info(`[ProxyBatchTestService] Pruned ${pruned} old proxy_test_history rows`)
        }
      } catch (error) {
        logger.warn('[ProxyBatchTestService] Failed to prune proxy_test_history:', error)
      }
    }
  }
}
