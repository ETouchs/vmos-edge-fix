/* eslint-disable @typescript-eslint/no-require-imports, @typescript-eslint/explicit-function-return-type */

const fs = require('fs')
const path = require('path')
const { spawnSync } = require('child_process')

const projectDir = path.resolve(__dirname, '..')
const scriptsDir = path.join(projectDir, 'vmos_scripts')
const buildScript = path.join(scriptsDir, 'tools', 'build_scene.py')
const outputDir = path.join(scriptsDir, 'dist')

/** 删除本次打包前可能残留的旧场景包，避免过期版本一并进入安装包。 */
function clearSceneArchives() {
  if (!fs.existsSync(outputDir)) return
  for (const name of fs.readdirSync(outputDir)) {
    if (name.endsWith('.vmos-scene')) {
      fs.unlinkSync(path.join(outputDir, name))
    }
  }
}

function main() {
  if (!fs.existsSync(buildScript)) {
    throw new Error(`场景构建脚本不存在：${buildScript}`)
  }

  clearSceneArchives()

  const candidates =
    process.platform === 'win32'
      ? [
          { command: 'py', args: ['-3'] },
          { command: 'python', args: [] }
        ]
      : [
          { command: 'python3', args: [] },
          { command: 'python', args: [] }
        ]

  for (const candidate of candidates) {
    const result = spawnSync(candidate.command, [...candidate.args, buildScript, '--all'], {
      cwd: scriptsDir,
      env: process.env,
      stdio: 'inherit',
      windowsHide: true
    })

    // 解释器不存在时继续尝试下一个候选；构建脚本自身失败则立即终止。
    if (result.error?.code === 'ENOENT') continue
    if (result.error) throw result.error
    process.exitCode = result.status ?? 1
    return
  }

  throw new Error('未找到 Python 3 解释器，请安装 Python 3.10+ 并确保 python3/python 可执行')
}

try {
  main()
} catch (error) {
  console.error(error instanceof Error ? error.message : error)
  process.exitCode = 1
}
