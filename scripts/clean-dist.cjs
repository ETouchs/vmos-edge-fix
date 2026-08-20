/* eslint-disable @typescript-eslint/no-require-imports */

const fs = require('fs')
const path = require('path')

const projectDir = path.resolve(__dirname, '..')
const outputDir = path.join(projectDir, 'dist')

fs.rmSync(outputDir, { recursive: true, force: true })
console.log(`已清理构建产物目录：${outputDir}`)
