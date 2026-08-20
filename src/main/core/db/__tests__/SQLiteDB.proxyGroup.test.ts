import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import Database from 'better-sqlite3'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { DB_VERSION } from '../Schema'

const mocks = vi.hoisted(() => ({
  getPath: vi.fn(),
  getLocale: vi.fn(() => 'zh-CN')
}))

vi.mock('electron', () => ({
  app: {
    getPath: mocks.getPath,
    getLocale: mocks.getLocale,
    isPackaged: false
  }
}))

vi.mock('../../logger', () => ({
  logger: {
    debug: vi.fn(),
    info: vi.fn(),
    warn: vi.fn(),
    error: vi.fn()
  }
}))

const { SQLiteDB } = await import('../SQLiteDB')
const { ProxyDao } = await import('../../dao/ProxyDao')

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

describeWithSQLite('SQLiteDB proxy group migration', () => {
  let tempRoot: string

  beforeEach(() => {
    tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'vmos-proxy-group-db-'))
    mocks.getPath.mockReturnValue(tempRoot)
    ;(SQLiteDB as any).instance = undefined
  })

  afterEach(() => {
    const instance = (SQLiteDB as any).instance as { close(): void } | undefined
    instance?.close()
    ;(SQLiteDB as any).instance = undefined
    fs.rmSync(tempRoot, { recursive: true, force: true })
  })

  test('creates the default proxy group and schema for a new database', () => {
    const database = SQLiteDB.getInstance().db
    const columns = database.pragma('table_info(proxies)') as Array<{ name: string }>
    const defaultGroup = database
      .prepare("SELECT id, type FROM groups WHERE id = 'proxy_default'")
      .get() as { id: string; type: string }

    expect(columns.some((column) => column.name === 'groupId')).toBe(true)
    expect(defaultGroup).toEqual({ id: 'proxy_default', type: 'proxy' })
    expect(database.pragma('user_version', { simple: true })).toBe(DB_VERSION)
  })

  test.each([8, 11, 13])(
    'backfills existing proxies exactly once when upgrading from v%i',
    (legacyVersion) => {
      const dbPath = path.join(tempRoot, 'database.sqlite')
      const legacy = new Database(dbPath)
      legacy.exec(`
      CREATE TABLE groups (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        type TEXT DEFAULT 'host',
        sortIndex INTEGER DEFAULT 0,
        createTime INTEGER
      );
      CREATE TABLE proxies (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        protocol TEXT NOT NULL,
        host TEXT NOT NULL,
        port INTEGER NOT NULL,
        createTime INTEGER DEFAULT 0
      );
      INSERT INTO proxies (id, name, protocol, host, port, createTime)
      VALUES ('legacy-proxy', 'Legacy', 'http', '127.0.0.1', 8080, 1);
      PRAGMA user_version = ${legacyVersion};
    `)
      legacy.close()

      const first = SQLiteDB.getInstance()
      expect(
        first.db.prepare("SELECT groupId FROM proxies WHERE id = 'legacy-proxy'").get()
      ).toEqual({ groupId: 'proxy_default' })
      expect(
        first.db.prepare("SELECT count(*) as count FROM groups WHERE id = 'proxy_default'").get()
      ).toEqual({ count: 1 })

      first.close()
      ;(SQLiteDB as any).instance = undefined

      const second = SQLiteDB.getInstance()
      expect(
        second.db.prepare("SELECT count(*) as count FROM groups WHERE id = 'proxy_default'").get()
      ).toEqual({ count: 1 })
      expect(second.db.prepare('SELECT count(*) as count FROM proxies').get()).toEqual({ count: 1 })
    }
  )

  test('queries proxies by group together with name and host filters', () => {
    const instance = SQLiteDB.getInstance()
    instance.db
      .prepare('INSERT INTO groups (id, name, type, sortIndex, createTime) VALUES (?, ?, ?, ?, ?)')
      .run('europe', 'Europe', 'proxy', 1, 1)
    instance.db
      .prepare(
        'INSERT INTO proxies (id, groupId, name, protocol, host, port, createTime) VALUES (?, ?, ?, ?, ?, ?, ?)'
      )
      .run('p1', 'europe', 'Proxy-1', 'http', 'eu.example.com', 8080, 1)
    instance.db
      .prepare(
        'INSERT INTO proxies (id, groupId, name, protocol, host, port, createTime) VALUES (?, ?, ?, ?, ?, ?, ?)'
      )
      .run('p2', 'proxy_default', 'Proxy-2', 'http', 'us.example.com', 8080, 1)

    const dao = new ProxyDao(instance)
    expect(
      dao.queryProxies({ groupId: 'europe', name: 'Proxy', host: 'eu.example' }).map((p) => p.id)
    ).toEqual(['p1'])
    expect(dao.queryProxies({ groupId: 'proxy_default' }).map((p) => p.id)).toEqual(['p2'])
  })
})
