<template>
  <vmos-dialog v-model="visible" title="场景执行日志" width="1000px" class="scene-log-dialog">
    <div class="log-layout">
      <div class="task-sidebar">
        <button
          v-for="task in tasks"
          :key="task.id"
          :class="['task-option', { active: task.id === selectedTaskId }]"
          @click="selectTask(task.id)"
        >
          <span>{{ task.deviceName }}</span>
          <el-tag size="small" :type="statusType(task.status)">{{
            statusText(task.status)
          }}</el-tag>
        </button>
      </div>
      <div class="log-content">
        <div class="log-toolbar">
          <el-input v-model="keyword" clearable placeholder="搜索日志" style="width: 220px" />
          <el-tooltip
            content="这里只筛选已经产生的日志；任务是否输出 DEBUG 由场景配置 logging.level 决定，修改后需重新运行"
            placement="top"
          >
            <el-select v-model="level" style="width: 150px">
              <el-option label="显示全部" value="" />
              <el-option label="DEBUG 及以上" value="DEBUG" />
              <el-option label="INFO 及以上" value="INFO" />
              <el-option label="WARNING 及以上" value="WARNING" />
              <el-option label="仅 ERROR" value="ERROR" />
              <el-option label="仅 stderr" value="stderr" />
            </el-select>
          </el-tooltip>
          <el-switch v-model="follow" active-text="跟随" />
          <el-switch v-model="autoWrap" active-text="自动换行" />
          <span class="toolbar-spacer" />
          <el-button size="small" @click="openDirectory">打开目录</el-button>
        </div>
        <div
          ref="terminalRef"
          :class="['terminal', { 'auto-wrap': autoWrap }]"
          @scroll="handleScroll"
        >
          <div
            v-for="(line, index) in filteredLines"
            :key="index"
            :class="lineClass(line)"
            class="log-line"
          >
            {{ line.text }}
          </div>
          <div v-if="filteredLines.length === 0" class="empty-log">暂无日志</div>
        </div>
      </div>
    </div>
  </vmos-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref } from 'vue'
import { ipc } from '@renderer/core/ipc'
import {
  CUSTOM_SCENE_EVENTS,
  type SceneLogChunk,
  type SceneRunTaskRecord,
  type SceneTaskStatus
} from '@shared/ipc/customScene.types'

const visible = ref(false)
const tasks = ref<SceneRunTaskRecord[]>([])
const selectedTaskId = ref('')
const rawLog = ref('')
const keyword = ref('')
const level = ref('INFO')
const follow = ref(true)
const autoWrap = ref(true)
const terminalRef = ref<HTMLElement>()
let stopLogListener: (() => void) | null = null

type LogSeverity = 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR'
type LogFilter = LogSeverity | 'stderr' | ''
interface DisplayLogLine {
  text: string
  severity: LogSeverity
  stream: SceneLogChunk['stream']
}

const severityRank: Record<LogSeverity, number> = {
  DEBUG: 10,
  INFO: 20,
  WARNING: 30,
  ERROR: 40
}

const parseLogLine = (line: string): DisplayLogLine => {
  const streamMatch = line.match(/^\[(stdout|stderr)\]\s?/) as RegExpMatchArray | null
  const stream = (streamMatch?.[1] || 'system') as SceneLogChunk['stream']
  const text = streamMatch ? line.slice(streamMatch[0].length) : line
  const levelMatch = text.match(/\b(DEBUG|INFO|WARNING|ERROR)\b/)
  const severity = (stream === 'stderr' ? 'ERROR' : levelMatch?.[1] || 'INFO') as LogSeverity
  return { text, severity, stream }
}

const filteredLines = computed(() => {
  const query = keyword.value.toLowerCase()
  const selected = level.value as LogFilter
  return rawLog.value
    .split(/\r?\n/)
    .map(parseLogLine)
    .filter((line) => {
      const matchesStream = selected !== 'stderr' || line.stream === 'stderr'
      const matchesLevel =
        selected === '' ||
        selected === 'stderr' ||
        severityRank[line.severity] >= severityRank[selected as LogSeverity]
      return matchesStream && matchesLevel && (!query || line.text.toLowerCase().includes(query))
    })
    .slice(-5000)
})

const loadLog = async () => {
  if (!selectedTaskId.value) return
  const result = await ipc.invoke<string>(CUSTOM_SCENE_EVENTS.READ_LOG, {
    taskId: selectedTaskId.value,
    tailBytes: 5 * 1024 * 1024
  })
  rawLog.value = result.success ? result.data || '' : ''
  await scrollToBottom()
}

const selectTask = async (taskId: string) => {
  selectedTaskId.value = taskId
  await loadLog()
}

const open = async (taskList: SceneRunTaskRecord[], initialTaskId?: string) => {
  tasks.value = taskList
  selectedTaskId.value = initialTaskId || taskList[0]?.id || ''
  visible.value = true
  stopLogListener?.()
  stopLogListener = ipc.on<SceneLogChunk>(CUSTOM_SCENE_EVENTS.LOG_APPENDED, (chunk) => {
    if (chunk.taskId !== selectedTaskId.value) return
    rawLog.value += `[${chunk.stream}] ${chunk.text}`
    if (follow.value) void scrollToBottom()
  })
  await loadLog()
}

const scrollToBottom = async () => {
  await nextTick()
  if (terminalRef.value && follow.value)
    terminalRef.value.scrollTop = terminalRef.value.scrollHeight
}

const handleScroll = () => {
  const element = terminalRef.value
  if (!element) return
  if (element.scrollHeight - element.scrollTop - element.clientHeight > 32) follow.value = false
}

const openDirectory = async () => {
  if (!selectedTaskId.value) return
  await ipc.invoke(CUSTOM_SCENE_EVENTS.OPEN_LOG_DIRECTORY, selectedTaskId.value)
}

const lineClass = (line: DisplayLogLine) => ({
  error: line.severity === 'ERROR',
  warning: line.severity === 'WARNING',
  info: line.severity === 'INFO',
  debug: line.severity === 'DEBUG',
  system: line.text.startsWith('[system]')
})

const statusText = (status: SceneTaskStatus) =>
  ({
    queued: '排队',
    running: '运行中',
    success: '成功',
    failed: '失败',
    stopped: '已停止',
    interrupted: '意外中断'
  })[status]

const statusType = (status: SceneTaskStatus) => {
  if (status === 'success') return 'success'
  if (status === 'failed' || status === 'interrupted') return 'danger'
  if (status === 'running') return 'primary'
  return 'info'
}

onUnmounted(() => stopLogListener?.())
defineExpose({ open })
</script>

<style scoped>
.log-layout {
  display: flex;
  height: min(620px, 72vh);
  overflow: hidden;
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
}

.task-sidebar {
  width: 210px;
  overflow-y: auto;
  padding: 8px;
  border-right: 1px solid var(--el-border-color);
  background: var(--el-fill-color-extra-light);
}

.task-option {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 6px;
  padding: 9px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  color: var(--el-text-color-primary);
}

.task-option.active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}

.log-content {
  flex: 1;
  display: flex;
  min-width: 0;
  flex-direction: column;
}

.log-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px;
  border-bottom: 1px solid var(--el-border-color);
}

.toolbar-spacer {
  flex: 1;
}

.terminal {
  flex: 1;
  overflow: auto;
  padding: 12px;
  background: #111827;
  color: #d1d5db;
  font:
    12px/1.55 ui-monospace,
    SFMono-Regular,
    Menlo,
    Monaco,
    Consolas,
    monospace;
  white-space: pre;
  overflow-wrap: normal;
}
.terminal.auto-wrap {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.log-line.error {
  color: #ff6464;
}
.log-line.warning {
  color: #9f6b00;
}
.log-line.info {
  color: #32895b;
}
.log-line.debug {
  color: #8a8a00;
}
.log-line.system {
  color: #32895b;
}
.empty-log {
  color: #6b7280;
  text-align: center;
  padding-top: 80px;
}
</style>
