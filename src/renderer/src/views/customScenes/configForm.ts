import yaml from 'js-yaml'
import type { SceneConfigFormField, SceneConfigFormManifest } from '@shared/ipc/customScene.types'

export interface NumberRangeValue {
  minimum: number | null
  maximum: number | null
}

export type ConfigFormValue = string | number | boolean | null | NumberRangeValue
export type ConfigFormValues = Record<string, ConfigFormValue>

export interface PreparedConfigForm {
  values: ConfigFormValues
  issues: string[]
  requiresNormalization: boolean
  editingBlocked: boolean
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)

const parseRoot = (content: string, source: string): Record<string, unknown> => {
  let parsed: unknown
  try {
    parsed = yaml.load(content)
  } catch (error) {
    const mark = isRecord(error) && isRecord(error.mark) ? error.mark : null
    const line = mark && typeof mark.line === 'number' ? mark.line + 1 : null
    const column = mark && typeof mark.column === 'number' ? mark.column + 1 : null
    const position = line && column ? `，请检查第 ${line} 行第 ${column} 列` : ''
    // js-yaml 的原始错误可能附带配置片段，不能把 API Key 等用户值放进错误摘要。
    throw new Error(`${source}不是合法 YAML${position}`)
  }
  if (!isRecord(parsed)) throw new Error(`${source}根节点必须是 YAML 对象`)
  return parsed
}

const getPath = (
  root: Record<string, unknown>,
  dottedPath: string
): { found: boolean; value: unknown } => {
  const parts = dottedPath.split('.')
  let cursor: unknown = root
  for (const part of parts) {
    if (!isRecord(cursor) || !Object.prototype.hasOwnProperty.call(cursor, part)) {
      return { found: false, value: undefined }
    }
    cursor = cursor[part]
  }
  return { found: true, value: cursor }
}

const setPath = (root: Record<string, unknown>, dottedPath: string, value: unknown): void => {
  const parts = dottedPath.split('.')
  let cursor = root
  parts.forEach((part, index) => {
    if (index === parts.length - 1) {
      cursor[part] = value
      return
    }
    if (!isRecord(cursor[part])) cursor[part] = {}
    cursor = cursor[part] as Record<string, unknown>
  })
}

const collectLeafPaths = (value: Record<string, unknown>, prefix = ''): string[] => {
  const result: string[] = []
  for (const [key, item] of Object.entries(value)) {
    const path = prefix ? `${prefix}.${key}` : key
    if (isRecord(item)) result.push(...collectLeafPaths(item, path))
    else result.push(path)
  }
  return result
}

const parseRange = (value: unknown): NumberRangeValue | null => {
  if (typeof value !== 'string') return null
  const parts = value.split(',').map((part) => part.trim())
  if (parts.length !== 2 || parts.some((part) => !part)) return null
  const minimum = Number(parts[0])
  const maximum = Number(parts[1])
  if (!Number.isFinite(minimum) || !Number.isFinite(maximum)) return null
  return { minimum, maximum }
}

export const valueMatchesField = (value: unknown, field: SceneConfigFormField): boolean => {
  if (value === null) return field.nullable
  if (field.type === 'boolean') return typeof value === 'boolean'
  if (field.type === 'integer') return typeof value === 'number' && Number.isInteger(value)
  if (field.type === 'number') return typeof value === 'number' && Number.isFinite(value)
  if (field.type === 'string') return typeof value === 'string'
  return parseRange(value) !== null
}

const toFormValue = (value: unknown, field: SceneConfigFormField): ConfigFormValue => {
  if (field.type === 'number_range') return parseRange(value) || { minimum: null, maximum: null }
  return value as ConfigFormValue
}

const rawValue = (value: ConfigFormValue, field: SceneConfigFormField): unknown => {
  if (field.type !== 'number_range') return value
  const range = value as NumberRangeValue
  return `${range.minimum},${range.maximum}`
}

const allFields = (form: SceneConfigFormManifest): SceneConfigFormField[] =>
  form.groups.flatMap((group) => group.fields)

/**
 * 将当前配置投影到新版固定表单结构中。
 * 模板负责提供默认值，旧配置只覆盖路径存在且类型兼容的字段，避免升级时静默带入坏值。
 */
export const prepareConfigForm = (options: {
  currentContent: string
  templateContent: string
  pendingContent?: string
  form: SceneConfigFormManifest
}): PreparedConfigForm => {
  const { currentContent, templateContent, pendingContent, form } = options
  const issues: string[] = []
  const template = parseRoot(templateContent, '场景配置模板')
  let base = template
  if (pendingContent) {
    try {
      base = parseRoot(pendingContent, '新版本配置模板')
    } catch (error) {
      issues.push(`${error instanceof Error ? error.message : error}，已回退到场景配置模板。`)
    }
  }

  let current: Record<string, unknown> | null = null
  let editingBlocked = false
  try {
    current = parseRoot(currentContent, '当前配置')
  } catch (error) {
    editingBlocked = true
    issues.push(`${error instanceof Error ? error.message : error}。请确认重置为场景模板后再编辑。`)
  }

  const fields = allFields(form)
  const fieldPaths = new Set(fields.map((field) => field.path))
  const values: ConfigFormValues = {}
  let requiresNormalization = editingBlocked
  for (const field of fields) {
    const baseItem = getPath(base, field.path)
    if (!baseItem.found || !valueMatchesField(baseItem.value, field)) {
      throw new Error(`场景配置模板字段 ${field.path} 与表单声明不一致`)
    }
    let selected = baseItem.value
    if (current) {
      const currentItem = getPath(current, field.path)
      if (!currentItem.found) {
        requiresNormalization = true
        issues.push(`缺少字段 ${field.path}，将使用新版模板默认值。`)
      } else if (!valueMatchesField(currentItem.value, field)) {
        requiresNormalization = true
        issues.push(`字段 ${field.path} 类型不兼容，将使用新版模板默认值。`)
      } else {
        selected = currentItem.value
      }
    }
    values[field.path] = toFormValue(selected, field)
  }

  if (current) {
    const unknownPaths = collectLeafPaths(current).filter((path) => !fieldPaths.has(path))
    if (unknownPaths.length > 0) {
      requiresNormalization = true
      issues.push(`存在未声明字段，保存时将移除：${unknownPaths.join('、')}。`)
    }
  }
  return { values, issues, requiresNormalization, editingBlocked }
}

export const validateFormValue = (value: ConfigFormValue, field: SceneConfigFormField): string => {
  if (value === null) return field.nullable ? '' : '此项不能为空'
  if (field.type === 'number_range') {
    const range = value as NumberRangeValue
    if (!Number.isFinite(range.minimum) || !Number.isFinite(range.maximum)) return '请填写完整区间'
    if ((range.maximum as number) < (range.minimum as number)) return '最大值不能小于最小值'
    if (field.minimum !== null && (range.minimum as number) < field.minimum) {
      return `不能小于 ${field.minimum}`
    }
    if (field.maximum !== null && (range.maximum as number) > field.maximum) {
      return `不能大于 ${field.maximum}`
    }
    return ''
  }
  if (field.type === 'boolean' && typeof value !== 'boolean') return '请选择开启或关闭'
  if (field.type === 'integer' && (typeof value !== 'number' || !Number.isInteger(value))) {
    return '请输入整数'
  }
  if (field.type === 'number' && (typeof value !== 'number' || !Number.isFinite(value))) {
    return '请输入数字'
  }
  if (field.type === 'string' && typeof value !== 'string') return '请输入文本'
  if (field.widget === 'url' && typeof value === 'string' && !/^https?:\/\//i.test(value)) {
    return '请输入 HTTP 或 HTTPS 地址'
  }
  if (typeof value === 'number') {
    if (field.minimum !== null && value < field.minimum) return `不能小于 ${field.minimum}`
    if (field.maximum !== null && value > field.maximum) return `不能大于 ${field.maximum}`
  }
  if (field.widget === 'select' && !field.options.some((option) => option.value === value)) {
    return '请选择有效选项'
  }
  return ''
}

export const validateConfigForm = (
  values: ConfigFormValues,
  form: SceneConfigFormManifest
): string[] =>
  allFields(form).flatMap((field) => {
    const message = validateFormValue(values[field.path], field)
    return message ? [`${field.label}：${message}`] : []
  })

/** 按表单分组和字段顺序生成稳定 YAML；不携带未声明字段。 */
export const serializeConfigForm = (
  values: ConfigFormValues,
  form: SceneConfigFormManifest
): string => {
  const root: Record<string, unknown> = {}
  for (const field of allFields(form))
    setPath(root, field.path, rawValue(values[field.path], field))
  return yaml.dump(root, { noRefs: true, lineWidth: 120, sortKeys: false })
}
