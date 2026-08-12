export interface MediaFileDescriptor {
  name: string
  type?: string
}

export interface MediaScanDevice {
  deviceId: string
  hostIp: string
}

export interface MediaUploadTaskResult {
  db_id?: string
  code?: string | number
}

export interface MediaUploadTask {
  taskId: number
  hostIp: string
  file: MediaFileDescriptor
  results?: unknown
}

export interface MediaScanPlanItem {
  taskId: number
  path: string
  mimeType: string
}

export interface MediaScanBatch {
  deviceId: string
  hostIp: string
  items: MediaScanPlanItem[]
}

export interface MediaScanPlanWarning {
  taskId: number
  deviceId: string
  reason: 'missing-upload-result'
}

export interface MediaScanPlan {
  batches: MediaScanBatch[]
  taskTotals: Record<number, number>
  warnings: MediaScanPlanWarning[]
}

const MEDIA_MIME_BY_EXTENSION: Record<string, string> = {
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  gif: 'image/gif',
  webp: 'image/webp',
  bmp: 'image/bmp',
  heic: 'image/heic',
  heif: 'image/heif',
  avif: 'image/avif',
  mp4: 'video/mp4',
  m4v: 'video/mp4',
  mov: 'video/quicktime',
  webm: 'video/webm',
  mkv: 'video/x-matroska',
  avi: 'video/x-msvideo',
  '3gp': 'video/3gpp',
  mp3: 'audio/mpeg',
  wav: 'audio/wav',
  m4a: 'audio/mp4',
  aac: 'audio/aac',
  flac: 'audio/flac',
  ogg: 'audio/ogg',
  opus: 'audio/opus',
  amr: 'audio/amr'
}

const isMediaMime = (mimeType: string): boolean => /^(image|video|audio)\//i.test(mimeType.trim())

export function resolveMediaMime(file: MediaFileDescriptor): string | null {
  const declaredMime = file.type?.trim().toLowerCase() || ''
  if (isMediaMime(declaredMime)) return declaredMime
  if (declaredMime) return null

  const extension = file.name.split('.').pop()?.toLowerCase() || ''
  return MEDIA_MIME_BY_EXTENSION[extension] || null
}

export function buildMediaScanPath(fileName: string): string {
  return `/sdcard/Download/${fileName}`
}

export function buildMediaScanPlan(
  tasks: MediaUploadTask[],
  devices: MediaScanDevice[]
): MediaScanPlan {
  const batchesByDevice = new Map<string, MediaScanBatch>()
  const taskTotals: Record<number, number> = {}
  const warnings: MediaScanPlanWarning[] = []

  for (const task of tasks) {
    const mimeType = resolveMediaMime(task.file)
    if (!mimeType) continue

    const hostDevices = devices.filter((device) => device.hostIp === task.hostIp)
    const results = Array.isArray(task.results) ? (task.results as MediaUploadTaskResult[]) : []

    for (const device of hostDevices) {
      const result = results.find((item) => item.db_id === device.deviceId)
      if (!result) {
        warnings.push({
          taskId: task.taskId,
          deviceId: device.deviceId,
          reason: 'missing-upload-result'
        })
        continue
      }
      if (result.code != 200) continue

      const batchKey = `${device.hostIp}:${device.deviceId}`
      const batch = batchesByDevice.get(batchKey) || {
        deviceId: device.deviceId,
        hostIp: device.hostIp,
        items: []
      }
      batch.items.push({
        taskId: task.taskId,
        path: buildMediaScanPath(task.file.name),
        mimeType
      })
      batchesByDevice.set(batchKey, batch)
      taskTotals[task.taskId] = (taskTotals[task.taskId] || 0) + 1
    }
  }

  return {
    batches: [...batchesByDevice.values()],
    taskTotals,
    warnings
  }
}
