import type { SQLiteDB } from '../db/SQLiteDB'
import type { ProxyDeviceBinding, ProxyUsageSummary } from '@shared/ipc/data.types'
import { BaseDao } from './BaseDao'

export class ProxyDeviceBindingDao extends BaseDao<ProxyDeviceBinding> {
  constructor(dbInstance: SQLiteDB) {
    super(dbInstance, 'proxy_device_bindings')
  }

  public getByProxyId(proxyId: string): ProxyDeviceBinding[] {
    return this.dbInstance.db
      .prepare(
        `SELECT * FROM proxy_device_bindings
         WHERE proxyId = ?
         ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'deleted' THEN 1 ELSE 2 END, firstBoundAt DESC`
      )
      .all(proxyId) as ProxyDeviceBinding[]
  }

  public getActiveByDeviceKey(deviceKey: string): ProxyDeviceBinding[] {
    return this.dbInstance.db
      .prepare(
        `SELECT * FROM proxy_device_bindings
         WHERE deviceKey = ? AND status = 'active'
         ORDER BY lastBoundAt DESC`
      )
      .all(deviceKey) as ProxyDeviceBinding[]
  }

  public getSummaries(): Map<string, ProxyUsageSummary> {
    const rows = this.dbInstance.db
      .prepare(
        `SELECT proxyId,
          SUM(CASE WHEN status != 'active' THEN 1 ELSE 0 END) AS historicalBindingCount,
          SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS currentBindingCount
         FROM proxy_device_bindings GROUP BY proxyId`
      )
      .all() as Array<{
      proxyId: string
      historicalBindingCount: number | null
      currentBindingCount: number | null
    }>
    return new Map(
      rows.map((row) => [
        row.proxyId,
        {
          historicalBindingCount: Number(row.historicalBindingCount) || 0,
          currentBindingCount: Number(row.currentBindingCount) || 0
        }
      ])
    )
  }

  public markActiveBindingsExcept(deviceKey: string, proxyIds: string[], time: number): void {
    if (!proxyIds.length) {
      this.closeActiveBindings(deviceKey, 'replaced', time)
      return
    }
    const placeholders = proxyIds.map(() => '?').join(',')
    this.dbInstance.db
      .prepare(
        `UPDATE proxy_device_bindings SET status = 'replaced', endedAt = ?
         WHERE deviceKey = ? AND proxyId NOT IN (${placeholders}) AND status = 'active'`
      )
      .run(time, deviceKey, ...proxyIds)
  }

  public closeActiveBindings(deviceKey: string, status: 'closed' | 'replaced', time: number): void {
    this.dbInstance.db
      .prepare(
        `UPDATE proxy_device_bindings SET status = ?, endedAt = ?
         WHERE deviceKey = ? AND status = 'active'`
      )
      .run(status, time, deviceKey)
  }

  public markDeleted(deviceKeys: string[], time: number): void {
    if (!deviceKeys.length) return
    const placeholders = deviceKeys.map(() => '?').join(',')
    this.dbInstance.db
      .prepare(
        `UPDATE proxy_device_bindings SET status = 'deleted', endedAt = ?
         WHERE deviceKey IN (${placeholders})`
      )
      .run(time, ...deviceKeys)
  }
}
