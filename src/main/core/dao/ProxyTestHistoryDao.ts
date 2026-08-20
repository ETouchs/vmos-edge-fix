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
}
