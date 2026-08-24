import type { ProxyTestHistory } from '@shared/ipc/data.types'
import type { SQLiteDB } from '../db/SQLiteDB'
import { BaseDao } from './BaseDao'

export class ProxyTestHistoryDao extends BaseDao<ProxyTestHistory> {
  constructor(dbInstance: SQLiteDB) {
    super(dbInstance, 'proxy_test_history')
  }

  public addHistory(history: ProxyTestHistory): void {
    this.insert(history)
  }

  public getByProxyId(proxyId: string, limit = 100): ProxyTestHistory[] {
    const safeLimit = Math.max(1, Math.min(limit, 500))
    return this.dbInstance.db
      .prepare(
        `SELECT * FROM proxy_test_history
         WHERE proxyId = ?
         ORDER BY checkTime DESC
         LIMIT ?`
      )
      .all(proxyId, safeLimit) as ProxyTestHistory[]
  }

  /** 代理被删除时清理其检测历史，避免残留永远无法再被查到的记录。 */
  public deleteByProxyId(proxyId: string): number {
    const info = this.dbInstance.db
      .prepare(`DELETE FROM proxy_test_history WHERE proxyId = ?`)
      .run(proxyId)
    return info.changes
  }

  /**
   * 每个代理只保留最近 keepPerProxy 条检测历史，其余删除。
   * 用于避免长期批量检测导致 proxy_test_history 无限增长。
   */
  public pruneHistory(keepPerProxy = 100): number {
    const safeKeep = Math.max(1, Math.min(keepPerProxy, 500))
    const info = this.dbInstance.db
      .prepare(
        `DELETE FROM proxy_test_history
         WHERE id IN (
           SELECT id FROM (
             SELECT id, ROW_NUMBER() OVER (
               PARTITION BY proxyId ORDER BY checkTime DESC, id DESC
             ) AS rn
             FROM proxy_test_history
           )
           WHERE rn > ?
         )`
      )
      .run(safeKeep)
    return info.changes
  }
}
