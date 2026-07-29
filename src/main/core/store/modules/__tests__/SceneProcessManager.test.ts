import { describe, expect, test, vi } from 'vitest'
import type { SceneRunRecord } from '@shared/ipc/customScene.types'

vi.mock('../BaseManager', () => ({
  BaseManager: class BaseManager {
    protected dbInstance = {}
  }
}))
vi.mock('../../../ipc/IpcBus', () => ({ broadcast: vi.fn() }))
vi.mock('../../../logger', () => ({ logger: { warn: vi.fn() } }))

const { SceneProcessManager } = await import('../SceneProcessManager')

function createRun(
  overrides: Partial<{
    record: SceneRunRecord
    queuedTaskIds: string[]
    running: Map<string, unknown>
    stopping: boolean
  }> = {}
) {
  return {
    record: {
      id: 'run-1',
      sceneId: 'bilibili.quiz',
      sceneName: 'B站转正答题',
      status: 'stopped',
      concurrency: 1,
      requestTimeout: 30,
      total: 1,
      success: 0,
      failed: 0,
      stopped: 1,
      startTime: 1,
      endTime: 0,
      ...overrides.record
    } satisfies SceneRunRecord,
    queuedTaskIds: overrides.queuedTaskIds ?? [],
    running: overrides.running ?? new Map(),
    stopping: overrides.stopping ?? true
  }
}

describe('SceneProcessManager active run lifecycle', () => {
  test('空的停止批次不再被判定为执行中', () => {
    const manager = Object.create(SceneProcessManager.prototype) as InstanceType<
      typeof SceneProcessManager
    >
    const internal = manager as unknown as {
      activeRuns: Map<string, ReturnType<typeof createRun>>
    }
    internal.activeRuns = new Map([['run-1', createRun()]])

    expect(manager.hasActiveTasks()).toBe(false)
    expect(manager.hasActiveScene('bilibili.quiz')).toBe(false)
  })

  test('有排队或运行任务时仍阻止删除', () => {
    const manager = Object.create(SceneProcessManager.prototype) as InstanceType<
      typeof SceneProcessManager
    >
    const internal = manager as unknown as {
      activeRuns: Map<string, ReturnType<typeof createRun>>
    }
    internal.activeRuns = new Map([
      ['queued', createRun({ queuedTaskIds: ['task-1'], stopping: false })],
      ['running', createRun({ running: new Map([['task-2', {}]]), stopping: false })]
    ])

    expect(manager.hasActiveTasks()).toBe(true)
    expect(manager.hasActiveScene('bilibili.quiz')).toBe(true)
  })

  test('停止批次的最后一个子进程退出后继续完成批次清理', () => {
    const manager = Object.create(SceneProcessManager.prototype) as InstanceType<
      typeof SceneProcessManager
    >
    const internal = manager as unknown as {
      activeRuns: Map<string, ReturnType<typeof createRun>>
      finishRunIfComplete: (runId: string) => void
      pump: (runId: string) => void
    }
    internal.activeRuns = new Map([['run-1', createRun()]])
    const finish = vi.spyOn(internal, 'finishRunIfComplete').mockImplementation(() => undefined)

    internal.pump('run-1')

    expect(finish).toHaveBeenCalledOnce()
    expect(finish).toHaveBeenCalledWith('run-1')
  })
})
