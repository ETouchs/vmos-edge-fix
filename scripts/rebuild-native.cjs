/* eslint-disable @typescript-eslint/no-require-imports, @typescript-eslint/explicit-function-return-type */

const { spawnSync } = require('child_process')
const fs = require('fs')
const path = require('path')

const projectDir = path.resolve(__dirname, '..')
const nativeModuleDir = path.dirname(
  require.resolve('better-sqlite3/package.json', { paths: [projectDir] })
)
const releaseDir = path.join(nativeModuleDir, 'build', 'Release')
// 备份必须放在 <module>/build 目录之外：node-gyp 编译前会整个删掉 build 目录，
// 备份如果放在里面会跟着被清掉，起不到回滚作用。
const backupDir = path.join(nativeModuleDir, '.native-rebuild-backup')

// node-gyp 在编译前会先执行一次 clean，即使随后编译失败也不会恢复被清掉的产物。
// 备份/回滚这一层是为了避免"目标环境缺工具链导致编译失败"时，把原本能用的那份原生模块
// （不管是 Electron ABI 还是 Node ABI）也一并丢掉，让应用和测试同时跑不起来。
function backupExistingBuild() {
  if (!fs.existsSync(releaseDir)) return false
  fs.rmSync(backupDir, { recursive: true, force: true })
  fs.cpSync(releaseDir, backupDir, { recursive: true })
  return true
}

function restoreBackup() {
  if (!fs.existsSync(backupDir)) return false
  fs.rmSync(releaseDir, { recursive: true, force: true })
  fs.cpSync(backupDir, releaseDir, { recursive: true })
  return true
}

function cleanupBackup() {
  fs.rmSync(backupDir, { recursive: true, force: true })
}

function rebuildForElectron() {
  const electronVersion = require(path.join(projectDir, 'node_modules/electron/package.json')).version
  const electronBuilderCli = require.resolve('electron-builder/cli.js', { paths: [projectDir] })
  const electronRebuildCli = require.resolve('@electron/rebuild/lib/cli.js', {
    paths: [path.dirname(electronBuilderCli)]
  })
  const args = [
    electronRebuildCli,
    '--force',
    '--which-module',
    'better-sqlite3',
    '--arch',
    process.arch,
    '--version',
    electronVersion,
    '--module-dir',
    projectDir
  ]

  console.info(
    `[native-rebuild] 开始重建 better-sqlite3：目标=Electron ${electronVersion}, platform=${process.platform}, arch=${process.arch}`
  )
  return spawnSync(process.execPath, args, {
    cwd: projectDir,
    env: process.env,
    stdio: 'inherit',
    windowsHide: true
  })
}

// 直接复刻 better-sqlite3 自己 package.json 里的 install 脚本
// （"prebuild-install || node-gyp rebuild --release"），而不是转手调用 `npm rebuild`。
// 实测过 `npm rebuild better-sqlite3` 在被 `npm run` 嵌套调用时不可靠：直接跑没问题，
// 但套一层 npm 脚本后 prebuild-install 经常失败并落到 node-gyp 兜底（本机又没有编译工具链），
// 嫌疑是嵌套 npm 调用带进来的 npm_config_* 环境变量影响了内层 npm 的解析。
// 直接解析并调用 prebuild-install / node-gyp 的 CLI，跳过嵌套 npm 这一层不确定性。
function rebuildForNode() {
  console.info(
    `[native-rebuild] 开始重建 better-sqlite3：目标=Node.js ${process.version}（供 vitest 使用），platform=${process.platform}, arch=${process.arch}`
  )

  const prebuildInstallCli = require.resolve('prebuild-install/bin.js', {
    paths: [nativeModuleDir]
  })
  console.info('[native-rebuild] 尝试下载匹配当前 Node.js 版本的预编译产物（prebuild-install）…')
  const prebuildResult = spawnSync(process.execPath, [prebuildInstallCli], {
    cwd: nativeModuleDir,
    env: process.env,
    stdio: 'inherit',
    windowsHide: true
  })
  if (!prebuildResult.error && prebuildResult.status === 0) return prebuildResult

  console.warn(
    '[native-rebuild] 没有找到匹配的预编译产物，回退到本地编译（node-gyp rebuild --release）。' +
      '该步骤需要本机具备完整的原生编译工具链' +
      '（Windows 上是 Visual Studio 的"使用 C++ 的桌面开发"工作负载）；' +
      '没有工具链会编译失败，失败后请重新运行 `npm run rebuild:electron` 切回可运行应用的状态。'
  )
  const nodeGypCli = require.resolve('node-gyp/bin/node-gyp.js', { paths: [nativeModuleDir] })
  return spawnSync(process.execPath, [nodeGypCli, 'rebuild', '--release'], {
    cwd: nativeModuleDir,
    env: process.env,
    stdio: 'inherit',
    windowsHide: true
  })
}

function main() {
  const startedAt = Date.now()
  const target = process.argv.includes('--target=node') ? 'node' : 'electron'
  const hadExistingBuild = backupExistingBuild()

  const result = target === 'node' ? rebuildForNode() : rebuildForElectron()
  const elapsed = Date.now() - startedAt

  const failed = Boolean(result.error) || result.status !== 0
  if (failed) {
    console.error(
      `[native-rebuild] 重建失败（目标=${target}），耗时 ${elapsed}ms：`,
      result.error || `退出码 ${result.status}`
    )
    if (hadExistingBuild && restoreBackup()) {
      console.warn('[native-rebuild] 已回滚到重建前的原生模块，避免应用/测试同时跑不起来。')
    }
    process.exitCode = result.error ? 1 : (result.status ?? 1)
    return
  }

  cleanupBackup()
  console.info(`[native-rebuild] 重建完成（目标=${target}），耗时 ${elapsed}ms`)
}

try {
  main()
} catch (error) {
  console.error('[native-rebuild] 初始化重建流程失败：', error)
  process.exitCode = 1
}
