export const PROXY_EVENTS = {
  // 获取所有代理
  GET_PROXIES: 'PROXY:GET_PROXIES',
  // 查询代理
  QUERY_PROXIES: 'PROXY:QUERY_PROXIES',
  // 根据ID获取代理
  GET_PROXY_BY_ID: 'PROXY:GET_PROXY_BY_ID',
  // 添加代理
  ADD_PROXY: 'PROXY:ADD_PROXY',
  // 批量添加代理
  BATCH_ADD_PROXY: 'PROXY:BATCH_ADD_PROXY',
  // 批量移动代理到分组
  BATCH_MOVE_PROXIES: 'PROXY:BATCH_MOVE_PROXIES',
  // 更新代理
  UPDATE_PROXY: 'PROXY:UPDATE_PROXY',
  // 删除代理
  DELETE_PROXY: 'PROXY:DELETE_PROXY',
  // 检查代理有效性
  CHECK_PROXY: 'PROXY:CHECK_PROXY',
  // 批量检测、进度、取消与历史
  BATCH_CHECK_PROXY: 'PROXY:BATCH_CHECK_PROXY',
  BATCH_CHECK_PROGRESS: 'PROXY:BATCH_CHECK_PROGRESS',
  BATCH_CHECK_CANCEL: 'PROXY:BATCH_CHECK_CANCEL',
  GET_CHECK_HISTORY: 'PROXY:GET_CHECK_HISTORY',
  // 代理与云机绑定审计
  GET_USAGE_DETAIL: 'PROXY:GET_USAGE_DETAIL',
  GET_ACTIVE_PROXIES_FOR_DEVICE: 'PROXY:GET_ACTIVE_PROXIES_FOR_DEVICE',
  BIND_DEVICE: 'PROXY:BIND_DEVICE',
  UNBIND_DEVICE: 'PROXY:UNBIND_DEVICE',
  RECONCILE_BINDINGS: 'PROXY:RECONCILE_BINDINGS',
  // 导出代理为 JSON 文件
  EXPORT_PROXIES: 'PROXY:EXPORT_PROXIES'
}

export interface ProxyBindingReconcileResult {
  total: number
  matched: number
  unmatched: number
  failed: number
}

export interface ProxyBatchCheckProgress {
  taskId: string
  total: number
  completed: number
  success: number
  failed: number
  currentProxyName?: string
  currentStatus?: 'success' | 'failed'
  currentError?: string
  currentPhase?: 'testing' | 'retrying'
  /** 当前检测尝试次数，从 1 开始。 */
  currentAttempt?: number
  /** 单个代理允许的最大尝试次数。 */
  maxAttempts?: number
  finished: boolean
}

export interface ProxyBatchCheckResult {
  taskId: string
  total: number
  success: number
  failed: number
  /** 任务是否被主动取消（此时 success + failed 可能小于 total）。 */
  cancelled?: boolean
}

/** 导出/导入的代理数据格式，不含自动生成字段 */
export interface ProxyExportItem {
  name: string
  protocol: 'http' | 'https' | 'socks5' | 'vmess' | 'ss' | 'ssr' | 'vless'
  host: string
  port: number
  username?: string
  password?: string
  rawLink?: string
  ip?: string
  country?: string
  timezone?: string
  loc?: string
}
