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
    // 所属代理分组；不可为空时使用内置分组 proxy_default。
    { name: 'groupId', type: 'TEXT', defaultValue: 'proxy_default' },
    { name: 'name', type: 'TEXT', notNull: true },
    { name: 'protocol', type: 'TEXT', notNull: true },
    { name: 'host', type: 'TEXT', notNull: true },
    { name: 'port', type: 'INTEGER', notNull: true },
    { name: 'lastCheckStatus', type: 'TEXT' },
    // 最近一次检测失败原因；成功或未检测时可为空。
    { name: 'lastCheckError', type: 'TEXT' },
    // 最近一次检测时间，Unix 毫秒时间戳；未检测时可为空。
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
  ]
  // 有意不声明 FOREIGN KEY (groupId) REFERENCES groups(id)：
  // SQLiteDB.syncAllTableSchemas 只能用 ALTER TABLE ADD COLUMN 给旧库补字段，无法给已存在的
  // 表补外键，会导致新装库和升级库的约束不一致。groupId 的合法性已经在应用层
  // ProxyManager.resolveProxyGroupId 里校验（addProxy/updateProxy/batchMoveProxies/
  // moveAllProxiesToGroup 四个写入口都会校验目标分组存在且 type === 'proxy'），
  // 因此不需要数据库层外键。
}

// 代理检测历史；每次批量检测为每个代理保存一条不可变结果。
export const PROXY_TEST_HISTORY_SCHEMA: TableSchema = {
  name: 'proxy_test_history',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'taskId', type: 'TEXT', notNull: true },
    { name: 'proxyId', type: 'TEXT', notNull: true },
    { name: 'proxyName', type: 'TEXT', notNull: true },
    // 检测状态：success 或 failed。
    { name: 'status', type: 'TEXT', notNull: true },
    { name: 'error', type: 'TEXT' },
    { name: 'ip', type: 'TEXT' },
    { name: 'country', type: 'TEXT' },
    { name: 'city', type: 'TEXT' },
    { name: 'timezone', type: 'TEXT' },
    { name: 'loc', type: 'TEXT' },
    // 实际尝试次数，最小值为 1。
    { name: 'attempts', type: 'INTEGER', defaultValue: 1 },
    // 检测耗时，单位毫秒。
    { name: 'duration', type: 'INTEGER', defaultValue: 0 },
    // 检测完成时间，Unix 毫秒时间戳。
    { name: 'checkTime', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_proxy_test_history_proxy_id ON proxy_test_history(proxyId)',
    'CREATE INDEX IF NOT EXISTS idx_proxy_test_history_check_time ON proxy_test_history(checkTime)'
  ]
}

// 代理与云机的历史绑定；云机或代理删除后仍保留审计记录。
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
    // active、closed、replaced 或 deleted。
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
  indexes: ['CREATE INDEX IF NOT EXISTS idx_automation_scripts_name ON automation_scripts(name)']
}

// 用户导入的 Python 场景元数据。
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
    // ready、migration_required 或 invalid。
    { name: 'configState', type: 'TEXT', defaultValue: 'ready' },
    { name: 'createTime', type: 'INTEGER', defaultValue: 0 },
    { name: 'updateTime', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: ['CREATE INDEX IF NOT EXISTS idx_custom_scenes_update ON custom_scenes(updateTime)']
}

// 一次批量场景运行的汇总记录。
export const SCENE_RUNS_SCHEMA: TableSchema = {
  name: 'scene_runs',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'sceneId', type: 'TEXT', notNull: true },
    { name: 'sceneName', type: 'TEXT', notNull: true },
    // queued、running、success、failed 或 stopped。
    { name: 'status', type: 'TEXT', notNull: true },
    // 同时运行的设备任务数，最小值为 1。
    { name: 'concurrency', type: 'INTEGER', defaultValue: 5 },
    // 单次设备请求超时，单位秒。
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

// 场景批次中每台云机对应的 Python 子进程记录。
export const SCENE_RUN_TASKS_SCHEMA: TableSchema = {
  name: 'scene_run_tasks',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'runId', type: 'TEXT', notNull: true },
    { name: 'sceneId', type: 'TEXT', notNull: true },
    { name: 'deviceId', type: 'TEXT', notNull: true },
    { name: 'deviceName', type: 'TEXT', notNull: true },
    { name: 'deviceHost', type: 'TEXT', notNull: true },
    // queued、running、success、failed 或 stopped。
    { name: 'status', type: 'TEXT', notNull: true },
    // 操作系统进程号；尚未启动时为 0。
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

// Workflows 工作流表结构
export const WORKFLOWS_SCHEMA: TableSchema = {
  name: 'workflows',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'name', type: 'TEXT', notNull: true },
    { name: 'app_id', type: 'TEXT', notNull: true },
    { name: 'app_name', type: 'TEXT', notNull: true },
    { name: 'app_icon', type: 'TEXT' },
    { name: 'app_version', type: 'TEXT' },
    { name: 'default_device_id', type: 'TEXT' },
    { name: 'steps_json', type: 'TEXT', notNull: true }, // JSON 序列化的 Step[]
    { name: 'env_json', type: 'TEXT' },
    { name: 'tags_json', type: 'TEXT' },
    // 原始 YAML 文本(字节级)。steps_json 是语义等价的结构化数据,而 yaml_text
    // 保留用户编辑时的引号 / flow 风格 / 键顺序 / 注释。加载时前端优先用 yaml_text,
    // 避免从 steps 反向重建 YAML 时丢失格式。老数据 yaml_text 为 null,走兼容路径。
    { name: 'yaml_text', type: 'TEXT' },
    { name: 'createdAt', type: 'INTEGER', notNull: true },
    { name: 'updatedAt', type: 'INTEGER', notNull: true }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_workflows_updatedAt ON workflows(updatedAt DESC)',
    'CREATE INDEX IF NOT EXISTS idx_workflows_app_id ON workflows(app_id)'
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
  indexes: ['CREATE INDEX IF NOT EXISTS idx_custom_adis_name ON custom_adis(name)']
}

export const BATCH_TASKS_SCHEMA: TableSchema = {
  name: 'batch_tasks',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'name', type: 'TEXT', notNull: true },
    { name: 'workflow_id', type: 'TEXT', notNull: true },
    { name: 'workflow_name', type: 'TEXT', notNull: true },
    { name: 'app_id', type: 'TEXT', notNull: true },
    { name: 'app_name', type: 'TEXT', notNull: true },
    { name: 'yaml_text', type: 'TEXT', notNull: true },
    { name: 'total_devices', type: 'INTEGER', notNull: true },
    { name: 'status', type: 'TEXT', notNull: true, defaultValue: 'RUNNING' },
    { name: 'created_at', type: 'INTEGER', notNull: true },
    { name: 'completed_at', type: 'INTEGER' }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_batch_tasks_status ON batch_tasks(status)',
    'CREATE INDEX IF NOT EXISTS idx_batch_tasks_created ON batch_tasks(created_at DESC)'
  ]
}

export const BATCH_TASK_ITEMS_SCHEMA: TableSchema = {
  name: 'batch_task_items',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'batch_task_id', type: 'TEXT', notNull: true },
    { name: 'device_id', type: 'TEXT', notNull: true },
    { name: 'device_name', type: 'TEXT', notNull: true },
    { name: 'host_ip', type: 'TEXT', notNull: true },
    { name: 'base_url', type: 'TEXT', notNull: true },
    { name: 'env_json', type: 'TEXT', notNull: true, defaultValue: '{}' },
    { name: 'remote_task_id', type: 'TEXT' },
    { name: 'status', type: 'TEXT', notNull: true, defaultValue: 'PENDING' },
    { name: 'progress_total', type: 'INTEGER', notNull: true, defaultValue: 0 },
    { name: 'progress_completed', type: 'INTEGER', notNull: true, defaultValue: 0 },
    { name: 'error', type: 'TEXT' },
    { name: 'duration_ms', type: 'INTEGER' },
    { name: 'created_at', type: 'INTEGER', notNull: true }
  ],
  foreignKeys: ['FOREIGN KEY (batch_task_id) REFERENCES batch_tasks(id) ON DELETE CASCADE'],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_bti_batch_task_id ON batch_task_items(batch_task_id)',
    'CREATE INDEX IF NOT EXISTS idx_bti_status ON batch_task_items(status)'
  ]
}

// FRP Config 表结构（单行记录）
export const FRP_CONFIG_SCHEMA: TableSchema = {
  name: 'frp_config',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'deploy_mode', type: 'TEXT', defaultValue: 'public' },
    { name: 'server_host', type: 'TEXT' },
    { name: 'ssh_port', type: 'INTEGER', defaultValue: 22 },
    { name: 'ssh_user', type: 'TEXT' },
    { name: 'ssh_password', type: 'TEXT' },
    { name: 'frps_port', type: 'INTEGER', defaultValue: 7000 },
    { name: 'frps_token', type: 'TEXT' },
    { name: 'public_host', type: 'TEXT' },
    { name: 'public_frps_port', type: 'INTEGER', defaultValue: 0 },
    { name: 'frps_dashboard_port', type: 'INTEGER', defaultValue: 7500 },
    { name: 'public_frps_dashboard_port', type: 'INTEGER', defaultValue: 0 },
    { name: 'frps_dashboard_user', type: 'TEXT', defaultValue: 'admin' },
    { name: 'frps_dashboard_password', type: 'TEXT' },
    { name: 'port_range_start', type: 'INTEGER', defaultValue: 30000 },
    { name: 'port_range_end', type: 'INTEGER', defaultValue: 40000 },
    { name: 'frpc_admin_port', type: 'INTEGER', defaultValue: 7400 },
    { name: 'map_host_port', type: 'INTEGER', defaultValue: 1 },
    { name: 'map_adb', type: 'INTEGER', defaultValue: 1 },
    { name: 'map_video', type: 'INTEGER', defaultValue: 1 },
    { name: 'map_control', type: 'INTEGER', defaultValue: 1 },
    { name: 'map_audio', type: 'INTEGER', defaultValue: 1 },
    { name: 'status', type: 'TEXT', defaultValue: 'idle' },
    { name: 'deploy_step', type: 'TEXT' },
    { name: 'frps_version', type: 'TEXT' },
    { name: 'proxy_bind_local', type: 'INTEGER', defaultValue: 0 },
    { name: 'screen_enabled', type: 'INTEGER', defaultValue: 0 },
    { name: 'screen_port', type: 'INTEGER', defaultValue: 80 },
    { name: 'screen_public_port', type: 'INTEGER', defaultValue: 0 },
    { name: 'screen_ssl_cert', type: 'TEXT', defaultValue: '' },
    { name: 'screen_ssl_key', type: 'TEXT', defaultValue: '' },
    { name: 'created_at', type: 'INTEGER' },
    { name: 'updated_at', type: 'INTEGER' }
  ]
}

// FRP Hosts 表结构（主机映射开关）
export const FRP_HOSTS_SCHEMA: TableSchema = {
  name: 'frp_hosts',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'enabled', type: 'INTEGER', defaultValue: 0 },
    { name: 'updated_at', type: 'INTEGER' }
  ]
}

// FRP Devices 表结构（设备映射开关）
export const FRP_DEVICES_SCHEMA: TableSchema = {
  name: 'frp_devices',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'host_ip', type: 'TEXT', notNull: true },
    { name: 'enabled', type: 'INTEGER', defaultValue: 0 }
  ],
  indexes: ['CREATE INDEX IF NOT EXISTS idx_frp_devices_host_ip ON frp_devices(host_ip)']
}

// FRP Mappings 表结构（端口映射记录）
export const FRP_MAPPINGS_SCHEMA: TableSchema = {
  name: 'frp_mappings',
  columns: [
    { name: 'id', type: 'TEXT', primaryKey: true },
    { name: 'host_id', type: 'TEXT' },
    { name: 'host_ip', type: 'TEXT' },
    { name: 'device_id', type: 'TEXT' },
    { name: 'port_type', type: 'TEXT' },
    { name: 'local_ip', type: 'TEXT' },
    { name: 'local_port', type: 'INTEGER' },
    { name: 'remote_port', type: 'INTEGER', defaultValue: 0 },
    { name: 'status', type: 'TEXT', defaultValue: 'active' },
    { name: 'created_at', type: 'INTEGER' }
  ],
  indexes: [
    'CREATE INDEX IF NOT EXISTS idx_frp_mappings_host_ip ON frp_mappings(host_ip)',
    'CREATE INDEX IF NOT EXISTS idx_frp_mappings_device_id ON frp_mappings(device_id)'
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
  WORKFLOWS_SCHEMA,
  CUSTOM_SCENES_SCHEMA,
  SCENE_RUNS_SCHEMA,
  SCENE_RUN_TASKS_SCHEMA,
  CUSTOM_ADIS_SCHEMA,
  BATCH_TASKS_SCHEMA,
  BATCH_TASK_ITEMS_SCHEMA,
  FRP_CONFIG_SCHEMA,
  FRP_HOSTS_SCHEMA,
  FRP_DEVICES_SCHEMA,
  FRP_MAPPINGS_SCHEMA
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
export const DB_VERSION = 14 // 合并 Fix 代理分组、检测历史、绑定与场景表
export const DB_VERSION_KEY = 'user_version'
