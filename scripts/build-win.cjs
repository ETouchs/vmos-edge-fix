/* eslint-disable @typescript-eslint/no-require-imports, @typescript-eslint/explicit-function-return-type -- 该脚本由 Node 直接以 CommonJS 执行。 */
const { spawn } = require('child_process')
const fs = require('fs')
const os = require('os')
const path = require('path')

const projectDir = path.resolve(__dirname, '..')
const electronVersion = require(path.join(projectDir, 'node_modules/electron/package.json')).version
const betterSqlitePackage = require.resolve('better-sqlite3/package.json', {
  paths: [projectDir]
})
const betterSqliteDir = path.dirname(betterSqlitePackage)
const nativeModule = path.join(betterSqliteDir, 'build/Release/better_sqlite3.node')
const prebuildInstall = require.resolve('prebuild-install/bin.js', {
  paths: [betterSqliteDir]
})
const electronBuilder = require.resolve('electron-builder/cli.js', {
  paths: [projectDir]
})
const electronRebuild = require.resolve('@electron/rebuild/lib/cli.js', {
  paths: [path.dirname(electronBuilder)]
})

let activeChild
let nativeBackup
let tempDir
let cleanupDone = false

function run(command, args, cwd = projectDir) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd,
      env: process.env,
      stdio: 'inherit'
    })
    activeChild = child

    child.once('error', reject)
    child.once('exit', (code, signal) => {
      activeChild = undefined
      if (code === 0) {
        resolve()
      } else {
        reject(
          new Error(`${command} 执行失败${signal ? `，信号：${signal}` : `，退出码：${code}`}`)
        )
      }
    })
  })
}

function restoreHostNativeModule() {
  if (nativeBackup && fs.existsSync(nativeBackup)) {
    fs.copyFileSync(nativeBackup, nativeModule)
  }
}

function assertWindowsX64Module() {
  const data = fs.readFileSync(nativeModule)
  if (data.length < 64 || data.toString('ascii', 0, 2) !== 'MZ') {
    throw new Error('better-sqlite3 Windows 预编译模块格式无效')
  }

  const peOffset = data.readUInt32LE(0x3c)
  const isPe = data.toString('ascii', peOffset, peOffset + 4) === 'PE\u0000\u0000'
  const machine = isPe ? data.readUInt16LE(peOffset + 4) : 0
  if (!isPe || machine !== 0x8664) {
    throw new Error('better-sqlite3 预编译模块不是 Windows x64 架构')
  }
}

function cleanup() {
  if (cleanupDone) return
  cleanupDone = true
  try {
    restoreHostNativeModule()
  } catch (error) {
    console.error('恢复当前平台 better-sqlite3 原生模块失败：', error)
    process.exitCode = 1
  } finally {
    if (tempDir) {
      fs.rmSync(tempDir, { recursive: true, force: true })
    }
  }
}

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.once(signal, () => {
    if (activeChild) {
      activeChild.kill(signal)
    }
    cleanup()
    process.exit(signal === 'SIGINT' ? 130 : 143)
  })
}
process.once('exit', cleanup)

async function main() {
  const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm'

  // 先强制恢复当前 Mac 的 Electron 原生模块，避免上一次跨平台打包留下 Windows 二进制。
  await run(process.execPath, [
    electronRebuild,
    '--force',
    '--which-module',
    'better-sqlite3',
    '--arch',
    process.arch,
    '--version',
    electronVersion,
    '--module-dir',
    projectDir
  ])

  // 先构建 TypeScript/Vite 和随安装包分发的 Python 场景资源。
  await run(npm, ['run', 'build:pack'])

  tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vmos-win-build-'))
  nativeBackup = path.join(tempDir, 'better_sqlite3.node')
  fs.copyFileSync(nativeModule, nativeBackup)

  try {
    // 下载 Windows x64 预编译模块，避免 node-gyp 在 Mac 上交叉编译。
    await run(
      process.execPath,
      [
        prebuildInstall,
        '--runtime=electron',
        `--target=${electronVersion}`,
        '--platform=win32',
        '--arch=x64'
      ],
      betterSqliteDir
    )
    assertWindowsX64Module()

    // 原生模块已准备好，禁止 electron-builder 再次重建并污染本机依赖。
    await run(process.execPath, [electronBuilder, '--win', '--x64', '--config.npmRebuild=false'])
  } finally {
    cleanup()
  }
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
