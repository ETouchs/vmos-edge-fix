import { describe, expect, it } from 'vitest'
import Database from 'better-sqlite3'
import { ProxyTestHistoryDao } from '../ProxyTestHistoryDao'
import { PROXY_TEST_HISTORY_SCHEMA, generateCreateTableSQL } from '../../db/Schema'

const sqliteRuntimeAvailable = (() => {
  try {
    const database = new Database(':memory:')
    database.close()
    return true
  } catch {
    return false
  }
})()

const describeWithSQLite = sqliteRuntimeAvailable ? describe : describe.skip

describeWithSQLite('ProxyTestHistoryDao (CR-007)', () => {
  const createDao = () => {
    const db = new Database(':memory:')
    db.exec(generateCreateTableSQL(PROXY_TEST_HISTORY_SCHEMA))
    const dao = new ProxyTestHistoryDao({ db } as any)
    return { db, dao }
  }

  const insertHistory = (
    db: Database.Database,
    row: { id: string; proxyId: string; checkTime: number }
  ) => {
    db.prepare(
      `INSERT INTO proxy_test_history
        (id, taskId, proxyId, proxyName, status, checkTime)
       VALUES (@id, 'task', @proxyId, 'proxy', 'success', @checkTime)`
    ).run(row)
  }

  it('deleteByProxyId only removes history for the given proxy', () => {
    const { db, dao } = createDao()
    insertHistory(db, { id: 'a1', proxyId: 'proxy-a', checkTime: 1 })
    insertHistory(db, { id: 'a2', proxyId: 'proxy-a', checkTime: 2 })
    insertHistory(db, { id: 'b1', proxyId: 'proxy-b', checkTime: 1 })

    expect(dao.deleteByProxyId('proxy-a')).toBe(2)
    expect(dao.getByProxyId('proxy-a')).toEqual([])
    expect(dao.getByProxyId('proxy-b')).toHaveLength(1)
  })

  it('pruneHistory keeps only the most recent N rows per proxy, independently across proxies', () => {
    const { db, dao } = createDao()
    for (let i = 1; i <= 5; i++) {
      insertHistory(db, { id: `a${i}`, proxyId: 'proxy-a', checkTime: i })
    }
    for (let i = 1; i <= 2; i++) {
      insertHistory(db, { id: `b${i}`, proxyId: 'proxy-b', checkTime: i })
    }

    const deleted = dao.pruneHistory(3)

    expect(deleted).toBe(2)
    // Keeps the 3 most recent (highest checkTime) rows for proxy-a.
    expect(dao.getByProxyId('proxy-a').map((row) => row.id)).toEqual(['a5', 'a4', 'a3'])
    // proxy-b has fewer rows than the cap, so nothing is removed.
    expect(dao.getByProxyId('proxy-b')).toHaveLength(2)
  })
})
