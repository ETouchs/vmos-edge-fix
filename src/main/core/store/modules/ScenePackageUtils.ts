import path from 'path'

/** 将资源包内的 POSIX 相对路径安全解析到指定目录中。 */
export function safeSceneJoin(root: string, relativePath: string): string {
  if (
    !relativePath ||
    relativePath.includes('\\') ||
    relativePath.includes('\0') ||
    path.posix.isAbsolute(relativePath)
  ) {
    throw new Error(`不安全的场景包路径：${relativePath}`)
  }
  const parts = relativePath.split('/')
  if (parts.some((part) => !part || part === '.' || part === '..')) {
    throw new Error(`不安全的场景包路径：${relativePath}`)
  }
  const resolved = path.resolve(root, ...parts)
  const relative = path.relative(root, resolved)
  if (relative.startsWith('..') || path.isAbsolute(relative)) {
    throw new Error(`场景包路径越界：${relativePath}`)
  }
  return resolved
}

/** 按 SemVer 优先级比较两个已经过格式校验的场景版本。 */
export function compareSceneSemver(left: string, right: string): number {
  const parse = (value: string) => {
    const withoutBuild = value.split('+')[0]
    const separator = withoutBuild.indexOf('-')
    const core = separator < 0 ? withoutBuild : withoutBuild.slice(0, separator)
    const prerelease = separator < 0 ? '' : withoutBuild.slice(separator + 1)
    return {
      core: core.split('.').map(Number),
      prerelease: prerelease.split('.').filter(Boolean)
    }
  }
  const leftVersion = parse(left)
  const rightVersion = parse(right)
  for (let index = 0; index < 3; index += 1) {
    if (leftVersion.core[index] !== rightVersion.core[index]) {
      return leftVersion.core[index] > rightVersion.core[index] ? 1 : -1
    }
  }
  if (leftVersion.prerelease.length === 0 && rightVersion.prerelease.length > 0) return 1
  if (rightVersion.prerelease.length === 0 && leftVersion.prerelease.length > 0) return -1
  const length = Math.max(leftVersion.prerelease.length, rightVersion.prerelease.length)
  for (let index = 0; index < length; index += 1) {
    const leftPart = leftVersion.prerelease[index]
    const rightPart = rightVersion.prerelease[index]
    if (leftPart === undefined) return -1
    if (rightPart === undefined) return 1
    if (leftPart === rightPart) continue
    const leftNumeric = /^\d+$/.test(leftPart)
    const rightNumeric = /^\d+$/.test(rightPart)
    if (leftNumeric && rightNumeric) return Number(leftPart) > Number(rightPart) ? 1 : -1
    if (leftNumeric !== rightNumeric) return leftNumeric ? -1 : 1
    return leftPart > rightPart ? 1 : -1
  }
  return 0
}
