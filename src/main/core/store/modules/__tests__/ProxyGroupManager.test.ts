import { beforeEach, describe, expect, test, vi } from 'vitest'
import type { Group, Proxy } from '@shared/ipc/data.types'

vi.mock('../BaseManager', () => ({
  BaseManager: class BaseManager {
    protected dbInstance = {
      transaction<T>(callback: () => T): T {
        return callback()
      }
    }

    protected notifyFrontend(): void {
      return
    }
  }
}))

vi.mock('../../managers', () => ({
  configManager: {}
}))

vi.mock('../../../logger', () => ({
  logger: {
    debug: vi.fn(),
    info: vi.fn(),
    warn: vi.fn(),
    error: vi.fn()
  }
}))

const { ProxyManager } = await import('../ProxyManager')
const { GroupManager } = await import('../GroupManager')

const createProxy = (id: string, groupId = 'proxy_default'): Proxy => ({
  id,
  groupId,
  name: id,
  protocol: 'http',
  host: '127.0.0.1',
  port: 8080,
  lastCheckStatus: '',
  createTime: 1
})

class FakeProxyDao {
  readonly records = new Map<string, Proxy>()

  getProxyById(id: string): Proxy | undefined {
    return this.records.get(id)
  }

  moveProxies(ids: string[], groupId: string): number {
    let moved = 0
    ids.forEach((id) => {
      const proxy = this.records.get(id)
      if (proxy && proxy.groupId !== groupId) {
        proxy.groupId = groupId
        moved += 1
      }
    })
    return moved
  }

  deleteProxy(id: string): boolean {
    return this.records.delete(id)
  }
}

class FakeHistoryDao {
  readonly deletedProxyIds: string[] = []

  deleteByProxyId(proxyId: string): number {
    this.deletedProxyIds.push(proxyId)
    return 0
  }
}

class FakeGroupDao {
  readonly records = new Map<string, Group>()

  getById(id: string): Group | undefined {
    return this.records.get(id)
  }

  delete(id: string): boolean {
    return this.records.delete(id)
  }

  insert(group: Group): void {
    this.records.set(group.id, group)
  }

  update(id: string, updates: Partial<Group>): boolean {
    const group = this.records.get(id)
    if (!group) return false
    Object.assign(group, updates)
    return true
  }

  getNextSortIndex(type: NonNullable<Group['type']>): number {
    const indexes = Array.from(this.records.values())
      .filter((group) => group.type === type)
      .map((group) => group.sortIndex)
    return indexes.length ? Math.max(...indexes) + 1 : 0
  }

  findByNameAndType(
    name: string,
    type: NonNullable<Group['type']>,
    excludeId?: string
  ): Group | undefined {
    return Array.from(this.records.values()).find(
      (group) =>
        group.id !== excludeId &&
        group.type === type &&
        group.name.toLocaleLowerCase() === name.toLocaleLowerCase()
    )
  }
}

describe('ProxyManager.batchMoveProxies', () => {
  let manager: InstanceType<typeof ProxyManager>
  let proxyDao: FakeProxyDao
  let groupDao: FakeGroupDao

  beforeEach(() => {
    manager = Object.create(ProxyManager.prototype) as InstanceType<typeof ProxyManager>
    proxyDao = new FakeProxyDao()
    groupDao = new FakeGroupDao()
    groupDao.records.set('target', {
      id: 'target',
      name: 'Target',
      type: 'proxy',
      sortIndex: 1,
      createTime: 1
    })
    ;(manager as unknown as { proxyDao: FakeProxyDao }).proxyDao = proxyDao
    ;(manager as unknown as { groupDao: FakeGroupDao }).groupDao = groupDao
    ;(manager as unknown as { dbInstance: { transaction<T>(callback: () => T): T } }).dbInstance = {
      transaction<T>(callback: () => T): T {
        return callback()
      }
    }
  })

  test('deduplicates ids and moves all selected proxies', () => {
    proxyDao.records.set('p1', createProxy('p1'))
    proxyDao.records.set('p2', createProxy('p2'))

    expect(manager.batchMoveProxies(['p1', 'p1', 'p2'], 'target')).toEqual({ moved: 2 })
    expect(proxyDao.records.get('p1')?.groupId).toBe('target')
    expect(proxyDao.records.get('p2')?.groupId).toBe('target')
  })

  test('reports only proxies whose group changed', () => {
    proxyDao.records.set('p1', createProxy('p1'))
    proxyDao.records.set('p2', createProxy('p2', 'target'))

    expect(manager.batchMoveProxies(['p1', 'p2'], 'target')).toEqual({ moved: 1 })
  })

  test('rejects empty selections and non-proxy target groups', () => {
    expect(() => manager.batchMoveProxies([], 'target')).toThrow('请选择要移动的代理')

    groupDao.records.set('host-group', {
      id: 'host-group',
      name: 'Host',
      type: 'host',
      sortIndex: 1,
      createTime: 1
    })
    expect(() => manager.batchMoveProxies(['p1'], 'host-group')).toThrow('代理分组不存在')
  })

  test('validates every id before applying updates', () => {
    proxyDao.records.set('p1', createProxy('p1'))

    expect(() => manager.batchMoveProxies(['p1', 'missing'], 'target')).toThrow(
      'Proxy not found: id=missing'
    )
    expect(proxyDao.records.get('p1')?.groupId).toBe('proxy_default')
  })
})

describe('ProxyManager.deleteProxy (CR-007)', () => {
  let manager: InstanceType<typeof ProxyManager>
  let proxyDao: FakeProxyDao
  let historyDao: FakeHistoryDao

  beforeEach(() => {
    manager = Object.create(ProxyManager.prototype) as InstanceType<typeof ProxyManager>
    proxyDao = new FakeProxyDao()
    historyDao = new FakeHistoryDao()
    ;(manager as unknown as { proxyDao: FakeProxyDao }).proxyDao = proxyDao
    ;(manager as unknown as { historyDao: FakeHistoryDao }).historyDao = historyDao
    ;(manager as unknown as { dbInstance: { transaction<T>(callback: () => T): T } }).dbInstance = {
      transaction<T>(callback: () => T): T {
        return callback()
      }
    }
  })

  test('deletes the proxy and its test history together', () => {
    proxyDao.records.set('p1', createProxy('p1'))

    manager.deleteProxy('p1')

    expect(proxyDao.records.has('p1')).toBe(false)
    expect(historyDao.deletedProxyIds).toEqual(['p1'])
  })

  test('does not touch history when the proxy does not exist', () => {
    expect(() => manager.deleteProxy('missing')).toThrow('Proxy not found: id=missing')
    expect(historyDao.deletedProxyIds).toEqual([])
  })
})

describe('GroupManager proxy group deletion', () => {
  test('protects the default proxy group', () => {
    const manager = Object.create(GroupManager.prototype) as InstanceType<typeof GroupManager>
    expect(() => manager.deleteGroup('proxy_default')).toThrow('默认分组不能删除')
  })

  test('moves proxies before deleting a proxy group', () => {
    const manager = Object.create(GroupManager.prototype) as InstanceType<typeof GroupManager>
    const groupDao = new FakeGroupDao()
    groupDao.records.set('source', {
      id: 'source',
      name: 'Source',
      type: 'proxy',
      sortIndex: 1,
      createTime: 1
    })
    const moveAllProxiesToGroup = vi.fn(() => 3)

    ;(manager as unknown as { groupDao: FakeGroupDao }).groupDao = groupDao
    ;(manager as unknown as { hostManager: any }).hostManager = {
      getHostsByGroupId: () => []
    }
    ;(manager as unknown as { deviceManager: any }).deviceManager = {
      getDevicesByGroupId: () => []
    }
    ;(manager as unknown as { proxyManager: any }).proxyManager = {
      moveAllProxiesToGroup
    }
    ;(
      manager as unknown as {
        dbInstance: { transaction<T>(callback: () => T): T }
        notifyFrontend: ReturnType<typeof vi.fn>
      }
    ).dbInstance = {
      transaction<T>(callback: () => T): T {
        return callback()
      }
    }
    ;(manager as unknown as { notifyFrontend: ReturnType<typeof vi.fn> }).notifyFrontend = vi.fn()

    manager.deleteGroup('source')

    expect(moveAllProxiesToGroup).toHaveBeenCalledWith('source', 'proxy_default')
    expect(groupDao.getById('source')).toBeUndefined()
  })
})

describe('GroupManager proxy group names', () => {
  let manager: InstanceType<typeof GroupManager>
  let groupDao: FakeGroupDao

  beforeEach(() => {
    manager = Object.create(GroupManager.prototype) as InstanceType<typeof GroupManager>
    groupDao = new FakeGroupDao()
    ;(manager as unknown as { groupDao: FakeGroupDao }).groupDao = groupDao
    ;(
      manager as unknown as {
        dbInstance: { transaction<T>(callback: () => T): T }
        notifyFrontend: ReturnType<typeof vi.fn>
      }
    ).dbInstance = {
      transaction<T>(callback: () => T): T {
        return callback()
      }
    }
    ;(manager as unknown as { notifyFrontend: ReturnType<typeof vi.fn> }).notifyFrontend = vi.fn()
  })

  test('trims group names and rejects case-insensitive duplicates', () => {
    const group = manager.addGroup('  Europe  ', 'proxy')
    expect(group.name).toBe('Europe')

    expect(() => manager.addGroup('europe', 'proxy')).toThrow('同类型分组名称不能重复')
    expect(() => manager.addGroup('Europe', 'host')).not.toThrow()
  })

  test('validates renames within the same group type', () => {
    const first = manager.addGroup('First', 'proxy')
    const second = manager.addGroup('Second', 'proxy')

    expect(() => manager.updateGroup({ id: second.id, name: ' first ' })).toThrow(
      '同类型分组名称不能重复'
    )
    manager.updateGroup({ id: first.id, name: 'Renamed' })
    expect(groupDao.getById(first.id)?.name).toBe('Renamed')
  })
})
