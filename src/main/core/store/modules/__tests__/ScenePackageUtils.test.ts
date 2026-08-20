import path from 'path'
import { describe, expect, it } from 'vitest'
import { compareSceneSemver, safeSceneJoin } from '../ScenePackageUtils'

describe('ScenePackageUtils', () => {
  it('拒绝 ZIP 路径穿越、绝对路径和 Windows 反斜杠', () => {
    const root = path.resolve('/tmp/custom-scene-test')
    for (const unsafePath of ['../evil.py', '/evil.py', 'payload/../evil.py', 'payload\\evil.py']) {
      expect(() => safeSceneJoin(root, unsafePath)).toThrow()
    }
    expect(safeSceneJoin(root, 'payload/bilibili/quiz/main.py')).toBe(
      path.join(root, 'payload', 'bilibili', 'quiz', 'main.py')
    )
  })

  it('按 SemVer 规则处理升级、降级、预发布和构建元数据', () => {
    expect(compareSceneSemver('1.1.0', '1.0.9')).toBeGreaterThan(0)
    expect(compareSceneSemver('1.0.0', '1.0.0-beta.9')).toBeGreaterThan(0)
    expect(compareSceneSemver('1.0.0-beta.10', '1.0.0-beta.2')).toBeGreaterThan(0)
    expect(compareSceneSemver('1.0.0+build.2', '1.0.0+build.1')).toBe(0)
    expect(compareSceneSemver('0.9.9', '1.0.0')).toBeLessThan(0)
  })
})
