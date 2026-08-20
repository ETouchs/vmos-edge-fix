import { BaseDao } from './BaseDao'
import type { SQLiteDB } from '../db/SQLiteDB'
import type {
  CustomSceneRecord,
  SceneRunRecord,
  SceneRunTaskRecord
} from '@shared/ipc/customScene.types'

export class CustomSceneDao extends BaseDao<CustomSceneRecord> {
  constructor(dbInstance: SQLiteDB) {
    super(dbInstance, 'custom_scenes')
  }

  public getAllOrderByUpdateTime(): CustomSceneRecord[] {
    return this.dbInstance.db
      .prepare('SELECT * FROM custom_scenes ORDER BY updateTime DESC')
      .all() as CustomSceneRecord[]
  }
}

export class SceneRunDao extends BaseDao<SceneRunRecord> {
  constructor(dbInstance: SQLiteDB) {
    super(dbInstance, 'scene_runs')
  }

  public getRecent(limit = 50): SceneRunRecord[] {
    return this.dbInstance.db
      .prepare('SELECT * FROM scene_runs ORDER BY startTime DESC LIMIT ?')
      .all(limit) as SceneRunRecord[]
  }
}

export class SceneRunTaskDao extends BaseDao<SceneRunTaskRecord> {
  constructor(dbInstance: SQLiteDB) {
    super(dbInstance, 'scene_run_tasks')
  }

  public getByRunId(runId: string): SceneRunTaskRecord[] {
    return this.dbInstance.db
      .prepare('SELECT * FROM scene_run_tasks WHERE runId = ? ORDER BY queueIndex ASC')
      .all(runId) as SceneRunTaskRecord[]
  }

  public markActiveInterrupted(now: number): void {
    this.dbInstance.db
      .prepare(
        `UPDATE scene_run_tasks
         SET status = 'interrupted', endTime = ?
         WHERE status IN ('queued', 'running')`
      )
      .run(now)
    this.dbInstance.db
      .prepare(
        `UPDATE scene_runs
         SET status = 'interrupted', endTime = ?
         WHERE status IN ('queued', 'running')`
      )
      .run(now)
  }
}
