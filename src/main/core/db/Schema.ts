/**
 * 数据库 Schema 定义
 * 集中管理所有表结构，便于维护和版本控制
 */

export interface ColumnDefinition {
  name: string
  type: 'TEXT' | 'INTEGER' | 'REAL' | 'BLOB'
  primaryKey?: boolean
  notNull?: boolean
  defaultValue?: string | number
  unique?: boolean
  autoIncrement?: boolean
}

export interface TableSchema {
  name: string
  columns: ColumnDefinition[]
  indexes?: string[]
  foreignKeys?: string[]
}

// Groups 表结构
export const GROUPS_SCHEMA: TableSchema = {
  name: 'groups',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'name', type: 'TEXT', notNull: true },
    { name: 'type', type: 'TEXT', defaultValue: 'host' },
    { name: 'sortIndex', type: 'INTEGER', defaultValue: 0 },
    { name: 'createTime', type: 'INTEGER' }
  ],
  indexes: []
}

// Hosts 表结构
export const HOSTS_SCHEMA: TableSchema = {
  name: 'hosts',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'groupId', type: 'TEXT' },
    { name: 'name', type: 'TEXT' },
    { name: 'ip', type: 'TEXT' },
    { name: 'status', type: 'TEXT' },
    // 最后活跃时间
    { name: 'lastActiveTime', type: 'INTEGER' }
  ],
  indexes: ['CREATE INDEX IF NOT EXISTS idx_hosts_groupId ON hosts(groupId)'],
  foreignKeys: ['FOREIGN KEY (groupId) REFERENCES groups(id)']
}

// Devices 表结构
export const DEVICES_SCHEMA: TableSchema = {
  name: 'devices',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'name', type: 'TEXT' },
    { name: 'status', type: 'TEXT' },
    { name: 'type', type: 'TEXT' },
    { name: 'adb', type: 'INTEGER' },
    { name: 'adb_index', type: 'INTEGER' },
    { name: 'adi_name', type: 'TEXT' },
    { name: 'adi_pass', type: 'TEXT' },
    { name: 'aosp_version', type: 'TEXT' },
    { name: 'country', type: 'TEXT' },
    { name: 'cpus', type: 'INTEGER' },
    { name: 'created', type: 'TEXT' },
    { name: 'data', type: 'TEXT' },
    { name: 'data_size', type: 'INTEGER' },
    { name: 'db_id', type: 'TEXT' },
    { name: 'db_version', type: 'INTEGER' },
    { name: 'dns', type: 'TEXT' },
    { name: 'dpi', type: 'TEXT' },
    { name: 'exit_code', type: 'INTEGER' },
    { name: 'fps', type: 'TEXT' },
    { name: 'gateway', type: 'TEXT' },
    { name: 'height', type: 'TEXT' },
    { name: 'image', type: 'TEXT' },
    { name: 'image_id', type: 'TEXT' },
    { name: 'ip', type: 'TEXT' },
    { name: 'is_macvlan', type: 'INTEGER' },
    { name: 'is_symlink', type: 'INTEGER' },
    { name: 'locale', type: 'TEXT' },
    { name: 'mac', type: 'TEXT' },
    { name: 'macvlan_ip', type: 'TEXT' },
    { name: 'macvlan_network', type: 'TEXT' },
    { name: 'memory', type: 'INTEGER' },
    { name: 'network_mode', type: 'TEXT' },
    { name: 'real_data_path', type: 'TEXT' },
    { name: 's5_status', type: 'INTEGER' },
    { name: 's5_text', type: 'TEXT' },
    { name: 'short_id', type: 'TEXT' },
    { name: 'state', type: 'TEXT' },
    { name: 'tcp_audio_port', type: 'INTEGER' },
    { name: 'tcp_control_port', type: 'INTEGER' },
    { name: 'tcp_port', type: 'INTEGER' },
    { name: 'timezone', type: 'TEXT' },
    { name: 'updated_at', type: 'TEXT' },
    { name: 'user_name', type: 'TEXT' },
    { name: 'width', type: 'TEXT' },
    { name: 'host_ip', type: 'TEXT' },
    { name: 'hostId', type: 'TEXT' }, // 关联的主机ID (优先使用)
    { name: 'groupId', type: 'TEXT' }, // 设备独立分组ID
    { name: 'adiID', type: 'INTEGER' },
    { name: 'brand', type: 'TEXT' },
    { name: 'model', type: 'TEXT' },
    { name: 'model_name', type: 'TEXT' },
    { name: 'device_type', type: 'TEXT' },
    { name: 'gms_disabled', type: 'TEXT' },
    { name: 'gms_upgrade_enable', type: 'TEXT' },
    // 最后活跃时间
    { name: 'lastActiveTime', type: 'INTEGER' }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_devices_host_ip ON devices(host_ip)',
    'CREATE INDEX IF NOT EXISTS idx_devices_hostId ON devices(hostId)',
    'CREATE INDEX IF NOT EXISTS idx_devices_groupId ON devices(groupId)'
  ]
}

// Configs 配置字典表结构
export const CONFIGS_SCHEMA: TableSchema = {
  name: 'configs',
  columns: [
    { name: 'key', type: 'TEXT', primaryKey: true, notNull: true },
    { name: 'value', type: 'TEXT' }
  ],
  indexes: []
}

// Images 镜像表结构
export const IMAGES_SCHEMA: TableSchema = {
  name: 'images',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'name', type: 'TEXT', notNull: true },
    { name: 'version', type: 'TEXT', notNull: true },
    { name: 'androidVersion', type: 'TEXT', notNull: true },
    { name: 'size', type: 'INTEGER', defaultValue: 0 },
    { name: 'storagePath', type: 'TEXT' },
    { name: 'importTime', type: 'INTEGER', defaultValue: 0 },
    { name: 'connectionMode', type: 'TEXT' }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_images_name ON images(name)',
    'CREATE INDEX IF NOT EXISTS idx_images_version ON images(version)'
  ]
}

// Proxies 代理表结构
export const PROXIES_SCHEMA: TableSchema = {
  name: 'proxies',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'groupId', type: 'TEXT', defaultValue: 'proxy_default' },
    { name: 'name', type: 'TEXT', notNull: true },
    { name: 'protocol', type: 'TEXT', notNull: true },
    { name: 'host', type: 'TEXT', notNull: true },
    { name: 'port', type: 'INTEGER', notNull: true },
    { name: 'lastCheckStatus', type: 'TEXT' },
    { name: 'lastCheckError', type: 'TEXT' },
    { name: 'lastCheckTime', type: 'INTEGER' },
    { name: 'username', type: 'TEXT' },
    { name: 'password', type: 'TEXT' },
    { name: 'rawLink', type: 'TEXT' },
    { name: 'ip', type: 'TEXT' },
    { name: 'country', type: 'TEXT' },
    { name: 'city', type: 'TEXT' },
    { name: 'timezone', type: 'TEXT' },
    { name: 'loc', type: 'TEXT' },
    { name: 'createTime', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_proxies_groupId ON proxies(groupId)',
    'CREATE INDEX IF NOT EXISTS idx_proxies_name ON proxies(name)',
    'CREATE INDEX IF NOT EXISTS idx_proxies_host ON proxies(host)'
  ],
  foreignKeys: ['FOREIGN KEY (groupId) REFERENCES groups(id)']
}

// Proxy test history 代理检测历史表结构
export const PROXY_TEST_HISTORY_SCHEMA: TableSchema = {
  name: 'proxy_test_history',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'taskId', type: 'TEXT', notNull: true },
    { name: 'proxyId', type: 'TEXT', notNull: true },
    { name: 'proxyName', type: 'TEXT', notNull: true },
    { name: 'status', type: 'TEXT', notNull: true },
    { name: 'error', type: 'TEXT' },
    { name: 'ip', type: 'TEXT' },
    { name: 'country', type: 'TEXT' },
    { name: 'city', type: 'TEXT' },
    { name: 'timezone', type: 'TEXT' },
    { name: 'loc', type: 'TEXT' },
    { name: 'attempts', type: 'INTEGER', defaultValue: 1 },
    { name: 'duration', type: 'INTEGER', defaultValue: 0 },
    { name: 'checkTime', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_proxy_test_history_proxy_id ON proxy_test_history(proxyId)',
    'CREATE INDEX IF NOT EXISTS idx_proxy_test_history_check_time ON proxy_test_history(checkTime)'
  ]
}

// Proxy-device bindings keep the historical relationship after a device row is removed.
export const PROXY_DEVICE_BINDINGS_SCHEMA: TableSchema = {
  name: 'proxy_device_bindings',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'proxyId', type: 'TEXT', notNull: true },
    { name: 'deviceKey', type: 'TEXT', notNull: true },
    { name: 'deviceId', type: 'TEXT', notNull: true },
    { name: 'hostId', type: 'TEXT' },
    { name: 'hostIp', type: 'TEXT' },
    { name: 'deviceName', type: 'TEXT', notNull: true },
    { name: 'hostName', type: 'TEXT' },
    { name: 'status', type: 'TEXT', notNull: true },
    { name: 'firstBoundAt', type: 'INTEGER', notNull: true },
    { name: 'lastBoundAt', type: 'INTEGER', notNull: true },
    { name: 'lastVerifiedAt', type: 'INTEGER' },
    { name: 'endedAt', type: 'INTEGER' }
  ],
  indexes: [
    'CREATE UNIQUE INDEX IF NOT EXISTS idx_proxy_device_bindings_proxy_device ON proxy_device_bindings(proxyId, deviceKey)',
    'CREATE INDEX IF NOT EXISTS idx_proxy_device_bindings_proxy_status ON proxy_device_bindings(proxyId, status)',
    'CREATE INDEX IF NOT EXISTS idx_proxy_device_bindings_device_status ON proxy_device_bindings(deviceKey, status)'
  ]
}

// AutomationScripts 自动化脚本表结构
export const AUTOMATION_SCRIPTS_SCHEMA: TableSchema = {
  name: 'automation_scripts',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'name', type: 'TEXT', notNull: true },
    { name: 'description', type: 'TEXT' },
    { name: 'content', type: 'TEXT', notNull: true }, // JSON 字符串化的 WorkflowScript
    { name: 'createTime', type: 'INTEGER', defaultValue: 0 },
    { name: 'updateTime', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_automation_scripts_name ON automation_scripts(name)'
  ]
}

// CustomScenes 用户导入的 Python 自定义场景
export const CUSTOM_SCENES_SCHEMA: TableSchema = {
  name: 'custom_scenes',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'displayName', type: 'TEXT', notNull: true },
    { name: 'description', type: 'TEXT' },
    { name: 'version', type: 'TEXT', notNull: true },
    { name: 'sdkVersion', type: 'TEXT', notNull: true },
    { name: 'configVersion', type: 'INTEGER', defaultValue: 1 },
    { name: 'manifest', type: 'TEXT', notNull: true },
    { name: 'installPath', type: 'TEXT', notNull: true },
    { name: 'configPath', type: 'TEXT', notNull: true },
    { name: 'configState', type: 'TEXT', defaultValue: 'ready' },
    { name: 'createTime', type: 'INTEGER', defaultValue: 0 },
    { name: 'updateTime', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: ['CREATE INDEX IF NOT EXISTS idx_custom_scenes_update ON custom_scenes(updateTime)']
}

// SceneRuns 场景批次执行记录
export const SCENE_RUNS_SCHEMA: TableSchema = {
  name: 'scene_runs',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'sceneId', type: 'TEXT', notNull: true },
    { name: 'sceneName', type: 'TEXT', notNull: true },
    { name: 'status', type: 'TEXT', notNull: true },
    { name: 'concurrency', type: 'INTEGER', defaultValue: 5 },
    { name: 'requestTimeout', type: 'REAL', defaultValue: 30 },
    { name: 'total', type: 'INTEGER', defaultValue: 0 },
    { name: 'success', type: 'INTEGER', defaultValue: 0 },
    { name: 'failed', type: 'INTEGER', defaultValue: 0 },
    { name: 'stopped', type: 'INTEGER', defaultValue: 0 },
    { name: 'startTime', type: 'INTEGER', defaultValue: 0 },
    { name: 'endTime', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_scene_runs_scene ON scene_runs(sceneId)',
    'CREATE INDEX IF NOT EXISTS idx_scene_runs_start ON scene_runs(startTime)'
  ]
}

// SceneRunTasks 每个容器对应一个独立 Python 任务
export const SCENE_RUN_TASKS_SCHEMA: TableSchema = {
  name: 'scene_run_tasks',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'runId', type: 'TEXT', notNull: true },
    { name: 'sceneId', type: 'TEXT', notNull: true },
    { name: 'deviceId', type: 'TEXT', notNull: true },
    { name: 'deviceName', type: 'TEXT', notNull: true },
    { name: 'deviceHost', type: 'TEXT', notNull: true },
    { name: 'status', type: 'TEXT', notNull: true },
    { name: 'pid', type: 'INTEGER', defaultValue: 0 },
    { name: 'exitCode', type: 'INTEGER' },
    { name: 'error', type: 'TEXT' },
    { name: 'logPath', type: 'TEXT', notNull: true },
    { name: 'queueIndex', type: 'INTEGER', defaultValue: 0 },
    { name: 'startTime', type: 'INTEGER', defaultValue: 0 },
    { name: 'endTime', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_scene_tasks_run ON scene_run_tasks(runId)',
    'CREATE INDEX IF NOT EXISTS idx_scene_tasks_status ON scene_run_tasks(status)'
  ]
}

// CustomAdis 自定义机型表结构
export const CUSTOM_ADIS_SCHEMA: TableSchema = {
  name: 'custom_adis',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'brand', type: 'TEXT' },
    { name: 'model', type: 'TEXT' },
    { name: 'model_name', type: 'TEXT' },
    { name: 'asopVersion', type: 'TEXT' },
    { name: 'layout', type: 'TEXT' },
    { name: 'name', type: 'TEXT', notNull: true }, // 压缩包文件名
    { name: 'path', type: 'TEXT', notNull: true }, // 压缩包在用户目录的完整路径
    { name: 'updateTime', type: 'TEXT' }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_custom_adis_name ON custom_adis(name)'
  ]
}

// 所有表的 Schema 定义
export const ALL_TABLES: TableSchema[] = [
  GROUPS_SCHEMA,
  HOSTS_SCHEMA,
  DEVICES_SCHEMA,
  CONFIGS_SCHEMA,
  IMAGES_SCHEMA,
  PROXIES_SCHEMA,
  PROXY_TEST_HISTORY_SCHEMA,
  PROXY_DEVICE_BINDINGS_SCHEMA,
  AUTOMATION_SCRIPTS_SCHEMA,
  CUSTOM_SCENES_SCHEMA,
  SCENE_RUNS_SCHEMA,
  SCENE_RUN_TASKS_SCHEMA,
  CUSTOM_ADIS_SCHEMA
]

// 获取表的所有列名（用于字段过滤）
export function getTableColumns(tableName: string): Set<string> {
  const schema = ALL_TABLES.find((t) => t.name === tableName)
  if (!schema) {
    throw new Error(`Table schema not found: ${tableName}`)
  }
  return new Set(schema.columns.map((col) => col.name))
}

// 生成建表 SQL
export function generateCreateTableSQL(schema: TableSchema): string {
  const columnDefs = schema.columns.map((col) => {
    let def = `${col.name} ${col.type}`
    if (col.primaryKey) def += ' PRIMARY KEY'
    if (col.autoIncrement) def += ' AUTOINCREMENT'
    if (col.notNull) def += ' NOT NULL'
    if (col.unique) def += ' UNIQUE'
    if (col.defaultValue !== undefined) {
      def += ` DEFAULT ${typeof col.defaultValue === 'string' ? `'${col.defaultValue}'` : col.defaultValue}`
    }
    return def
  })

  const foreignKeys = schema.foreignKeys || []
  const allConstraints = [...columnDefs, ...foreignKeys]

  return `CREATE TABLE IF NOT EXISTS ${schema.name} (\n  ${allConstraints.join(',\n  ')}\n)`
}

// 数据库版本配置
export const DB_VERSION = 11 // v11: 代理历史与当前机器绑定
export const DB_VERSION_KEY = 'user_version'
