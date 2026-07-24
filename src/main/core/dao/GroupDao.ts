import type { SQLiteDB } from '../db/SQLiteDB'
import type { Group } from '@shared/ipc/data.types'
import { BaseDao } from './BaseDao'

export class GroupDao extends BaseDao<Group> {
  constructor(dbInstance: SQLiteDB) {
    super(dbInstance, 'groups')
  }

  public getNextSortIndex(type: NonNullable<Group['type']>): number {
    const result = this.dbInstance.db
      .prepare('SELECT COALESCE(MAX(sortIndex), -1) + 1 as sortIndex FROM groups WHERE type = ?')
      .get(type) as { sortIndex: number }
    return result.sortIndex
  }

  public findByNameAndType(
    name: string,
    type: NonNullable<Group['type']>,
    excludeId?: string
  ): Group | undefined {
    const sql = excludeId
      ? 'SELECT * FROM groups WHERE type = ? AND lower(name) = lower(?) AND id != ? LIMIT 1'
      : 'SELECT * FROM groups WHERE type = ? AND lower(name) = lower(?) LIMIT 1'
    const row = excludeId
      ? this.dbInstance.db.prepare(sql).get(type, name, excludeId)
      : this.dbInstance.db.prepare(sql).get(type, name)
    return row ? this.deserialize(row) : undefined
  }
}
