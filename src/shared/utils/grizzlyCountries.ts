import type { SceneRunFormCountry } from '@shared/ipc/customScene.types'

/** 解析 Grizzly 国家列表；中文名称优先，接口缺少中文时回退英文。 */
export function parseGrizzlyCountries(raw: string): SceneRunFormCountry[] {
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    throw new Error('Grizzly SMS getCountries 未返回合法 JSON')
  }
  const candidates: Array<[string | null, unknown]> = Array.isArray(parsed)
    ? parsed.map((item) => [null, item])
    : isPlainRecord(parsed)
      ? Object.entries(parsed)
      : []
  const countries = candidates.flatMap(([fallbackCode, item]) => {
    if (!isPlainRecord(item)) return []
    const code = firstText(item, ['id', 'code', 'country', 'countryCode']) || fallbackCode || ''
    const name = firstText(item, [
      'chn',
      'zh',
      'cn',
      'nameZh',
      'name_zh',
      'eng',
      'en',
      'name',
      'countryName',
      'title'
    ])
    if (!code.trim() || !name.trim()) return []
    return [{ code: code.trim(), name: name.trim() }]
  })
  const unique = new Map(countries.map((country) => [country.code, country]))
  const result = [...unique.values()].sort((left, right) =>
    left.name.localeCompare(right.name, 'zh-CN')
  )
  if (!result.length) throw new Error('Grizzly SMS getCountries 没有返回可用国家')
  return result
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function firstText(record: Record<string, unknown>, keys: string[]): string {
  for (const key of keys) {
    const value = record[key]
    if (typeof value === 'string' || typeof value === 'number') {
      const text = String(value).trim()
      if (text) return text
    }
  }
  return ''
}
