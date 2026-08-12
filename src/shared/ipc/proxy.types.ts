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
  // 导出代理源数据
  EXPORT_PROXIES: 'PROXY:EXPORT_PROXIES',
  // 更新代理
  UPDATE_PROXY: 'PROXY:UPDATE_PROXY',
  // 删除代理
  DELETE_PROXY: 'PROXY:DELETE_PROXY',
  // 检查代理有效性
  CHECK_PROXY: 'PROXY:CHECK_PROXY',
  // 批量检查代理有效性
  BATCH_CHECK_PROXY: 'PROXY:BATCH_CHECK_PROXY',
  // 批量检查进度
  BATCH_CHECK_PROGRESS: 'PROXY:BATCH_CHECK_PROGRESS',
  // 获取代理检查历史
  GET_CHECK_HISTORY: 'PROXY:GET_CHECK_HISTORY',
  GET_USAGE_DETAIL: 'PROXY:GET_USAGE_DETAIL',
  GET_ACTIVE_PROXIES_FOR_DEVICE: 'PROXY:GET_ACTIVE_PROXIES_FOR_DEVICE',
  BIND_DEVICE: 'PROXY:BIND_DEVICE',
  UNBIND_DEVICE: 'PROXY:UNBIND_DEVICE',
  RECONCILE_BINDINGS: 'PROXY:RECONCILE_BINDINGS'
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
  currentAttempt?: number
  maxAttempts?: number
  finished: boolean
}

export interface ProxyBatchCheckResult {
  taskId: string
  total: number
  success: number
  failed: number
}
