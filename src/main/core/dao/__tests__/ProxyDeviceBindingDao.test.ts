import { describe, expect, it } from 'vitest'
import Database from 'better-sqlite3'

describe('proxy device binding schema', () => {
  it('keeps one historical row per proxy and machine while current status changes', () => {
    const db = new Database(':memory:')
    db.exec(`CREATE TABLE proxy_device_bindings (
      id TEXT PRIMARY KEY, proxyId TEXT NOT NULL, deviceKey TEXT NOT NULL, deviceId TEXT NOT NULL,
      hostId TEXT, hostIp TEXT, deviceName TEXT NOT NULL, hostName TEXT, status TEXT NOT NULL,
      firstBoundAt INTEGER NOT NULL, lastBoundAt INTEGER NOT NULL, lastVerifiedAt INTEGER, endedAt INTEGER
    )`)
    db.exec(
      'CREATE UNIQUE INDEX idx_proxy_device_bindings_proxy_device ON proxy_device_bindings(proxyId, deviceKey)'
    )
    const insert = db.prepare(`INSERT INTO proxy_device_bindings
      (id, proxyId, deviceKey, deviceId, deviceName, status, firstBoundAt, lastBoundAt)
      VALUES (@id, @proxyId, @deviceKey, @deviceId, @deviceName, 'active', @time, @time)
      ON CONFLICT(proxyId, deviceKey) DO UPDATE SET status = 'active', lastBoundAt = excluded.lastBoundAt, endedAt = NULL`)

    insert.run({
      id: 'first',
      proxyId: 'proxy-a',
      deviceKey: 'host:device',
      deviceId: 'device',
      deviceName: '设备A',
      time: 1
    })
    insert.run({
      id: 'second',
      proxyId: 'proxy-a',
      deviceKey: 'host:device',
      deviceId: 'device',
      deviceName: '设备A',
      time: 2
    })
    db.prepare(
      "UPDATE proxy_device_bindings SET status = 'deleted', endedAt = 3 WHERE proxyId = 'proxy-a'"
    ).run()

    const row = db.prepare('SELECT * FROM proxy_device_bindings').get() as any
    expect(db.prepare('SELECT COUNT(*) AS count FROM proxy_device_bindings').get()).toEqual({
      count: 1
    })
    expect(row).toMatchObject({
      proxyId: 'proxy-a',
      deviceName: '设备A',
      status: 'deleted',
      firstBoundAt: 1,
      lastBoundAt: 2
    })
  })
})
