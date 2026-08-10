const MAX_RUNTIME_PARAMETERS_BYTES = 16 * 1024

/**
 * 校验并序列化一次场景运行的临时参数。
 *
 * 参数只允许 JSON 基础类型，不允许携带密钥、函数或特殊原型对象；登录场景再执行
 * 精确字段校验，避免渲染进程绕过表单传入任意国家值。
 */
export function serializeSceneRuntimeParameters(
  sceneId: string,
  value: Record<string, unknown> | undefined
): string | null {
  if (value === undefined) {
    if (sceneId === 'bilibili.login') throw new Error('BI站接码登录缺少运行参数')
    return null
  }
  validateJsonValue(value, 'runtimeParameters')
  if (sceneId === 'bilibili.login') validateBilibiliLoginParameters(value)
  const serialized = JSON.stringify(value)
  if (new TextEncoder().encode(serialized).byteLength > MAX_RUNTIME_PARAMETERS_BYTES) {
    throw new Error('场景运行参数不能超过 16 KB')
  }
  return serialized
}

function validateBilibiliLoginParameters(value: Record<string, unknown>): void {
  const keys = Object.keys(value).sort()
  if (keys.length !== 2 || keys[0] !== 'countryCode' || keys[1] !== 'schemaVersion') {
    throw new Error('BI站接码登录运行参数字段无效')
  }
  if (value.schemaVersion !== 1) throw new Error('BI站接码登录运行参数版本无效')
  if (typeof value.countryCode !== 'string' || !/^[0-9A-Za-z_-]{1,32}$/.test(value.countryCode)) {
    throw new Error('请选择有效的接码国家')
  }
}

function validateJsonValue(value: unknown, path: string): void {
  if (
    value === null ||
    typeof value === 'string' ||
    typeof value === 'boolean' ||
    (typeof value === 'number' && Number.isFinite(value))
  ) {
    return
  }
  if (Array.isArray(value)) {
    value.forEach((item, index) => validateJsonValue(item, `${path}[${index}]`))
    return
  }
  if (!value || typeof value !== 'object') throw new Error(`${path} 包含非 JSON 值`)
  const prototype = Object.getPrototypeOf(value)
  if (prototype !== Object.prototype && prototype !== null) {
    throw new Error(`${path} 必须是普通 JSON 对象`)
  }
  for (const [key, item] of Object.entries(value)) {
    if (!key || key === '__proto__' || key === 'constructor' || key === 'prototype') {
      throw new Error(`${path} 包含不安全字段`)
    }
    validateJsonValue(item, `${path}.${key}`)
  }
}
