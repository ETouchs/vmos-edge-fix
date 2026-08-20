import { describe, expect, test } from 'vitest'
import { buildMediaScanPlan, buildMediaScanPath, resolveMediaMime } from '../batchMediaScan'

describe('resolveMediaMime', () => {
  test('uses declared media MIME types first', () => {
    expect(resolveMediaMime({ name: 'photo.bin', type: 'image/jpeg' })).toBe('image/jpeg')
    expect(resolveMediaMime({ name: 'video.data', type: 'video/mp4' })).toBe('video/mp4')
  })

  test('falls back to common media extensions', () => {
    expect(resolveMediaMime({ name: 'PHOTO.JPG' })).toBe('image/jpeg')
    expect(resolveMediaMime({ name: 'clip.mkv' })).toBe('video/x-matroska')
    expect(resolveMediaMime({ name: 'voice.m4a' })).toBe('audio/mp4')
  })

  test('returns null for non-media and unknown files', () => {
    expect(resolveMediaMime({ name: 'report.pdf', type: 'application/pdf' })).toBeNull()
    expect(resolveMediaMime({ name: 'photo.jpg', type: 'application/octet-stream' })).toBeNull()
    expect(resolveMediaMime({ name: 'archive.unknown' })).toBeNull()
  })
})

describe('buildMediaScanPlan', () => {
  const devices = [
    { deviceId: 'A1', hostIp: 'host-a' },
    { deviceId: 'A2', hostIp: 'host-a' },
    { deviceId: 'B1', hostIp: 'host-b' }
  ]

  test('groups multiple successful media files into one request per device', () => {
    const plan = buildMediaScanPlan(
      [
        {
          taskId: 1,
          hostIp: 'host-a',
          file: { name: 'photo.jpg', type: 'image/jpeg' },
          results: [
            { db_id: 'A1', code: 200 },
            { db_id: 'A2', code: 200 }
          ]
        },
        {
          taskId: 2,
          hostIp: 'host-a',
          file: { name: 'clip.mp4', type: 'video/mp4' },
          results: [
            { db_id: 'A1', code: 200 },
            { db_id: 'A2', code: 500 }
          ]
        },
        {
          taskId: 3,
          hostIp: 'host-a',
          file: { name: 'report.pdf', type: 'application/pdf' },
          results: [
            { db_id: 'A1', code: 200 },
            { db_id: 'A2', code: 200 }
          ]
        }
      ],
      devices
    )

    expect(plan.batches).toEqual([
      {
        deviceId: 'A1',
        hostIp: 'host-a',
        items: [
          { taskId: 1, path: '/sdcard/Download/photo.jpg', mimeType: 'image/jpeg' },
          { taskId: 2, path: '/sdcard/Download/clip.mp4', mimeType: 'video/mp4' }
        ]
      },
      {
        deviceId: 'A2',
        hostIp: 'host-a',
        items: [{ taskId: 1, path: '/sdcard/Download/photo.jpg', mimeType: 'image/jpeg' }]
      }
    ])
    expect(plan.taskTotals).toEqual({ 1: 2, 2: 1 })
    expect(plan.warnings).toEqual([])
  })

  test('excludes failed uploads and warns about missing per-device results', () => {
    const plan = buildMediaScanPlan(
      [
        {
          taskId: 4,
          hostIp: 'host-a',
          file: { name: 'photo.png' },
          results: [{ db_id: 'A1', code: 500 }]
        }
      ],
      devices
    )

    expect(plan.batches).toEqual([])
    expect(plan.taskTotals).toEqual({})
    expect(plan.warnings).toEqual([{ taskId: 4, deviceId: 'A2', reason: 'missing-upload-result' }])
  })
})

test('buildMediaScanPath keeps the original file name in Download', () => {
  expect(buildMediaScanPath('测试 图片.jpg')).toBe('/sdcard/Download/测试 图片.jpg')
})
