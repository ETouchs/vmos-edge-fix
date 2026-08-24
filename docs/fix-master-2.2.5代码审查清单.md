# fix-master-2.2.5 代码审查清单

> - 状态：待审查
> - 目标分支：`fix-master-2.2.5`
> - 审查基线：官方 `master/2.2.5`（`08f27842`）
> - 待审提交：`46e8f273`（双亲合并提交，第二父节点为旧 `fix-master`）
> - 相关材料：[`docs/逻辑/fix-master-2.2.5分支基线与代理二开审查.md`](./逻辑/fix-master-2.2.5分支基线与代理二开审查.md)

## 1. 审查目标

本次审查不是逐文件确认“能编译”，而是确认以下事项：

- 官方 2.2.5 的结构、行为和资源没有被旧二开代码错误覆盖。
- 需要保留的二开功能完整迁移，并且没有因合并产生重复实现、双重状态或调用顺序错误。
- 数据库升级、代理切换、批量操作、场景进程等高风险链路可恢复、可观测且不会污染用户数据。
- 新增功能在失败、取消、重试、应用退出、云机离线和网络异常时有明确行为。
- 桌面端与 `vmos_scripts` 的集成契约稳定；`vmos_scripts` 业务代码可视为受信模块，但打包、参数、资源 Hook、进程和安全边界仍需审查。
- 审查结论能够明确区分：已通过、需修改、接受风险、需要产品确认、缺少真机验证。

## 2. 审查前准备

- [ ] 确认 `master`、`origin/master`、`upstream/master` 都指向官方 `08f27842`。
- [ ] 确认审查对象是提交 `46e8f273`，避免把审查期间的未提交文件混入结论。
- [ ] 记录并隔离当前工作区已有的未提交改动，特别是 `package.json`、`scripts/rebuild-native.cjs` 和审查文档。
- [ ] 使用 `git diff master...fix-master-2.2.5` 查看最终产品差异。
- [ ] 使用 `git diff 89423eb...fix-master-2.2.5` 检查旧二开功能是否被遗漏或改变语义。
- [ ] 确认 `resources/` 相对官方 `master` 零差异，二进制以官方版本为准。
- [ ] 对每项问题记录文件、函数、复现条件、风险等级和建议，不只记录现象。

建议命令：

```bash
git diff --stat master...fix-master-2.2.5
git diff master...fix-master-2.2.5 -- <待审模块>
git diff --name-status master...fix-master-2.2.5 -- resources
git log --first-parent --oneline master..fix-master-2.2.5
```

## 3. 已知风险线索（必须先关闭）

### P0：自定义代理重启后的最终请求仍可能携带 `isRestart=true`

涉及位置：

- `src/renderer/src/views/cloudPhone/modules/setProxy.vue`
- `src/renderer/src/views/cloudPhone/modules/batchProxy.vue`
- `src/renderer/src/views/cloudPhone/services/proxyRuntimeService.ts`
- `src/renderer/src/views/cloudPhone/utils/proxyDeviceApi.ts`

审查要求：

- [ ] 跟踪自定义代理从 UI 参数构造到最终 `proxy_set` 的完整 payload。
- [ ] 确认客户端已经主动重启云机后，最终重下发固定使用 `extraData.isRestart=false`。
- [ ] 确认标准/增强模式切换不会由 CBS 再触发第二次重启。
- [ ] 增加单台和批量自定义代理组合测试，覆盖 IP 仿真、增强模式和重启恢复。

验收标准：一次用户操作最多出现一次预期重启，恢复后的完整代理配置仍被正确下发。

### P0：自定义代理可能在远端设置成功前写入本地数据库

涉及位置：

- `src/main/core/store/modules/ProxyManager.ts`
- `src/main/core/ipc/handlers/proxy.handler.ts`
- `src/renderer/src/views/cloudPhone/modules/setProxy.vue`
- `src/renderer/src/views/cloudPhone/modules/batchProxy.vue`

审查要求：

- [ ] 确认 `proxy_stop`、重启、`proxy_set` 任一步失败后是否留下未实际使用的代理记录。
- [ ] 确认批量任务全部失败或用户取消时是否产生孤立记录。
- [ ] 评估改为“远端成功后事务落库”，或失败时回滚本次新建记录。
- [ ] 确认回滚不会误删用户之前已经存在的相同代理。

验收标准：本地代理库、绑定记录和云机真实运行态最终一致。

### P1：中转代理没有完整计入绑定审计

涉及位置：

- `src/main/core/dao/ProxyDeviceBindingDao.ts`
- `src/main/core/store/modules/ProxyUsageManager.ts`
- `src/renderer/src/views/cloudPhone/services/proxyRuntimeService.ts`
- `src/renderer/src/views/cloudPhone/utils/proxyDeviceApi.ts`
- `src/renderer/src/views/proxy/components/ProxyUsageDialog.vue`

审查要求：

- [ ] 出口代理和 `transferAgentId` 是否都建立当前绑定和历史绑定。
- [ ] `proxy_get` 校准是否可以重建完整代理链，而不只识别出口节点。
- [ ] 关闭、换绑、删除云机和删除代理时是否同时清理代理链绑定。
- [ ] 管理页“当前绑定数/历史绑定数”的文案是否准确，不夸大统计完整性。

验收标准：任何作为出口或中转使用的库代理都能被正确追踪。

### P1：代理引擎默认值是产品策略，不应被当成技术修复

涉及位置：

- `src/shared/constant/index.ts`
- `src/renderer/src/components/proxy/ProxyFormFields.vue`
- `src/renderer/src/views/cloudPhone/components/createProxy/CreateProxySection.vue`
- `src/renderer/src/views/general/index.vue`

审查要求：

- [ ] 产品确认是否需要默认增强模式 `engineType=1`。
- [ ] 产品确认是否需要默认隐藏代理引擎选择器。
- [ ] 旧配置、首次安装和配置缺失时的默认行为一致。
- [ ] 不同 CBS/镜像版本不支持增强模式时有明确提示或降级。

验收标准：默认值来自明确产品决策，并有兼容旧用户的策略。

## 4. 代理功能专项审查

这是本分支最高优先级审查区域。

### 4.1 请求模型与协议兼容

- [ ] HTTP、HTTPS、SOCKS5、VMess、VLESS、SS、SSR 的字段转换无丢失。
- [ ] SS `plugin-opts` 的字符串旧数据和对象新数据都能被表单、Worker、运行请求处理。
- [ ] 用户名、密码、域名、IPv4、IPv6、端口和空值校验一致。
- [ ] IPv6 authority 输出带方括号，但数据库中不重复存储方括号。
- [ ] 代理 DNS、UDP、IP 仿真、中转代理和引擎配置在单台、批量、创建云机三条链路语义一致。
- [ ] 日志不输出完整代理密码、Token 或不必要的代理源原文。

重点文件：

- `src/renderer/src/views/cloudPhone/services/proxyService.ts`
- `src/renderer/src/views/cloudPhone/utils/proxyDeviceApi.ts`
- `src/main/core/workers/proxyCheckWorker.ts`
- `src/renderer/src/views/proxy/components/ProxyDialog.vue`
- `src/renderer/src/views/proxy/components/SsProtocolForm.vue`

### 4.2 运行态设置、关闭和恢复

- [ ] 普通设置遵循必要的 `proxy_stop -> proxy_set` 顺序。
- [ ] `proxy_stop` 失败时的重试次数、间隔和最终错误可见。
- [ ] 需要重启时依次等待实例 running、ROM ready，再重下发完整配置。
- [ ] 等待有明确超时，不会无限轮询或阻塞退出。
- [ ] 重下发失败时不会错误显示“代理已设置成功”。
- [ ] 关闭代理会解除当前绑定；关闭失败不会提前清除真实绑定。
- [ ] 应用重启后代理恢复不会与用户新操作并发覆盖。
- [ ] Google 连通性测试只作为检测结果，不错误代表所有目标站点可用。

重点文件：

- `src/renderer/src/views/cloudPhone/services/proxyRuntimeService.ts`
- `src/renderer/src/views/cloudPhone/utils/proxyOperationRetry.ts`
- `src/renderer/src/views/cloudPhone/utils/startProxyRecovery.ts`
- `src/renderer/src/views/cloudPhone/modules/startProgress.vue`
- `src/renderer/src/views/cloudPhone/modules/setProxy.vue`
- `src/renderer/src/views/cloudPhone/modules/batchProxy.vue`

### 4.3 代理分组

- [ ] 新数据库必定创建唯一的 `proxy_default` 默认分组。
- [ ] v8、v11、v13 等旧数据库升级后代理只回填一次，不重复建组。
- [ ] 代理分组和主机/云机分组通过 `type` 严格隔离。
- [ ] 删除非空分组前迁移代理，迁移与删除位于同一事务。
- [ ] 批量移动去重、校验目标分组，并正确返回实际移动数量。
- [ ] 分组名称的空值、长度和重复校验在前后端一致。
- [ ] 导入代理时正确进入当前目标分组；分组不存在时安全回退或明确失败。
- [ ] 级联选择器在分组删除、代理删除和筛选变化后不保留悬空选项。

重点文件：

- `src/main/core/db/Schema.ts`
- `src/main/core/db/SQLiteDB.ts`
- `src/main/core/dao/GroupDao.ts`
- `src/main/core/dao/ProxyDao.ts`
- `src/main/core/store/modules/GroupManager.ts`
- `src/main/core/store/modules/ProxyManager.ts`
- `src/renderer/src/components/proxyCascader/index.vue`
- `src/renderer/src/views/proxy/index.vue`

### 4.4 批量检测、历史和绑定

- [ ] 批量检测任务 ID 唯一，重复启动和取消不会串任务。
- [ ] 并发数、最多尝试次数和超时有上限。
- [ ] Worker 异常、应用退出和窗口关闭后可以释放线程与监听器。
- [ ] 进度按代理维度统计，不把一次重试当成一条新代理。
- [ ] 历史记录有保留/清理策略，避免数据库无限增长。
- [ ] 检测结果写入失败时有错误日志，不静默吞掉。
- [ ] 管理页筛选、全选、批测和批删使用的是同一可见数据集。

重点文件：

- `src/main/core/store/modules/ProxyBatchTestService.ts`
- `src/main/core/workers/ProxyCheckWorkerManager.ts`
- `src/main/core/dao/ProxyTestHistoryDao.ts`
- `src/main/core/store/modules/ProxyUsageManager.ts`
- `src/renderer/src/views/proxy/components/ProxyBatchTestDialog.vue`
- `src/renderer/src/views/proxy/components/ProxyTestHistoryDialog.vue`

## 5. 云机管理与批量操作审查

### 5.1 主机/云机双分组与筛选

- [ ] 官方主机分组和云机分组模式都可切换，持久化值不会被强制覆盖。
- [ ] “仅显示运行中”只影响展示，不误删缓存、选择或数据库记录。
- [ ] 筛选后选择集只包含当前有效设备，隐藏设备不会被误操作。
- [ ] 分组展开/收起、全选、局部选择和设备状态刷新互不冲突。
- [ ] 批量操作分组菜单与官方 Batch Execute 能力同时存在。

重点文件：

- `src/renderer/src/views/cloudPhone/hooks/useCloudTree.ts`
- `src/renderer/src/views/cloudPhone/hooks/useCloudSelection.ts`
- `src/renderer/src/views/cloudPhone/hooks/useCloudOperations.ts`
- `src/renderer/src/views/cloudPhone/index.vue`

### 5.2 创建云机与随机分配

- [ ] 官方创建表单字段、创建时代理和错误处理没有被旧实现回退。
- [ ] 宽屏开关只筛选兼容机型，不产生空候选列表或越界。
- [ ] 随机机型使用洗牌轮转，在候选耗尽前不重复偏置。
- [ ] 每台云机的名称、分辨率、机型和 ADI 对应正确。
- [ ] 缺失 ADI 的上传去重；部分上传失败时明确指出受影响实例。
- [ ] Macvlan IP 批量偏移处理网段边界、重复 IP 和非法地址。
- [ ] 创建中途失败后的成功/失败数量、已创建实例和重试策略准确。

重点文件：

- `src/renderer/src/views/cloudPhone/components/CreateCloud.vue`
- `src/renderer/src/views/cloudPhone/components/createCloudSections/CreateCloudBasicSection.vue`
- `src/renderer/src/views/cloudPhone/components/MachineSettingsSelector.vue`
- `src/renderer/src/views/cloudPhone/utils/randomModelAllocation.ts`

> ADI 资源沿用官方 2.2.5 基线。审查和真机验证前需要手动导入/配置可用 ADI。

### 5.3 主机地址与 IPv6

- [ ] 新增主机支持域名、IPv4 和压缩/完整 IPv6。
- [ ] 保存域名时不提前解析并冻结为某个 IP。
- [ ] 所有 HTTP/WebSocket authority 都复用统一地址格式化函数。
- [ ] ADB、FRP、Flow Engine、WebDAV、Workflow 健康检查的 IPv6 URL 正确。
- [ ] IPv6 zone ID、非法括号、带协议输入和端口冲突有明确处理。

重点文件：

- `src/shared/api/address.ts`
- `src/renderer/src/views/cloudPhone/modules/addHost.vue`
- `src/main/core/store/modules/HostManager.ts`
- `src/main/core/store/modules/DeviceManager.ts`
- `src/main/core/client/FlowEngineClient.ts`
- `src/main/core/store/modules/shared-folder/providers/WebDavProvider.ts`

## 6. 上传、安装与媒体扫描审查

- [ ] 单文件上传和文件传输只在成功写入云机后触发媒体扫描。
- [ ] 批量安装按云机/文件正确映射上传结果，不串设备或串文件。
- [ ] 仅对支持能力的镜像执行扫描，版本阈值 `10400` 的来源和单位明确。
- [ ] 扫描失败是非致命警告时，不把已成功上传/安装误报为失败。
- [ ] 上传失败、扫描失败和安装失败分别展示，便于定位。
- [ ] 取消批量任务后不继续发送扫描请求，监听器和进度状态被清理。
- [ ] 大文件、多文件、重复文件名、中文名和特殊字符路径经过验证。

重点文件：

- `src/renderer/src/views/phone/modules/fileTransfer.vue`
- `src/renderer/src/views/phone/modules/uploadFile.vue`
- `src/renderer/src/views/cloudPhone/modules/batchInstall.vue`
- `src/renderer/src/views/cloudPhone/utils/batchMediaScan.ts`
- `src/shared/api/controlConfig.ts`

## 7. 数据库与数据一致性审查

- [ ] `DB_VERSION=14` 与全部建表、索引和迁移步骤一致。
- [ ] 从官方 v12/v13 和二开旧版本升级都有明确路径。
- [ ] 迁移可重复执行，应用崩溃后再次启动不会重复插入或破坏数据。
- [ ] 新增字段的默认值、可空性和 TypeScript 类型一致。
- [ ] 迁移在事务中执行；失败时版本号不会被错误推进。
- [ ] 代理分组、历史、绑定、自定义场景、运行和任务表的索引符合查询方式。
- [ ] 删除代理、场景、运行记录和设备时的关联数据处理明确。
- [ ] 用户数据目录在业务模块加载前完成隔离，避免误打开官方客户端数据库。

重点文件：

- `src/main/bootstrap.ts`
- `src/main/core/db/Schema.ts`
- `src/main/core/db/SQLiteDB.ts`
- `src/main/core/dao/CustomSceneDao.ts`
- `src/main/core/dao/ProxyDeviceBindingDao.ts`
- `src/main/core/dao/ProxyTestHistoryDao.ts`

## 8. 自定义场景和 vmos_scripts 集成审查

`vmos_scripts` 的业务实现由用户维护，可直接使用；这里重点审查桌面端集成和安全边界。

### 8.1 场景安装与资源安全

- [ ] 场景包解压拒绝绝对路径、`..`、符号链接逃逸和重复覆盖敏感文件。
- [ ] manifest、入口、配置模板、表单和 Hook 路径都限制在场景目录内。
- [ ] 场景 ID、版本和升级/覆盖规则稳定，不会覆盖其他场景。
- [ ] 安装失败采用临时目录和原子替换，不留下半安装状态。
- [ ] YAML 编辑器只展示/编辑配置，不执行任意标签或不安全构造。

### 8.2 进程、日志与退出

- [ ] Python 解释器发现逻辑覆盖 Windows/macOS/Linux，并给出可操作错误。
- [ ] 进程参数使用参数数组，不通过 shell 拼接用户输入。
- [ ] 设备 ID、主机地址、超时和运行参数与标准协议一致。
- [ ] 并发限制、停止单任务、停止批次和应用退出都能终止子进程。
- [ ] 日志流在成功、失败、强杀和应用退出后都关闭。
- [ ] 日志路径经过安全化，不允许设备名或场景 ID 路径穿越。
- [ ] 日志总量和保留时间清理不会删除场景目录外文件。
- [ ] API Key、Token 和密码不会进入命令行、普通日志或 UI 错误详情。

### 8.3 配置和资源 Hook 契约

- [ ] `config.template.yaml`、`config.form.yaml`、加载器和 `config_version` 同步。
- [ ] Hook stdout 只输出一行标准 JSON，日志进入 stderr。
- [ ] 题库查看只读，导入完整校验后原子替换，导出使用一致性快照。
- [ ] SQLite 连接在 Windows 下显式关闭，不占用题库和临时导出文件。
- [ ] `dry_run` 能阻止点击、输入、资源替换和题库写入等副作用。
- [ ] 场景构建包不包含 `config.yaml`、密钥、缓存、日志、截图或测试样本。

重点文件：

- `src/main/core/store/modules/CustomSceneManager.ts`
- `src/main/core/store/modules/ScenePackageUtils.ts`
- `src/main/core/store/modules/SceneProcessManager.ts`
- `src/main/core/ipc/handlers/customScene.handler.ts`
- `src/renderer/src/views/customScenes/`
- `vmos_scripts/tools/build_scene.py`
- `vmos_scripts/bilibili/quiz/resource_hook.py`
- `vmos_scripts/bilibili/quiz/helper/question_bank.py`

## 9. 官方功能回归审查

- [ ] Workflow、AI Agent、FRP、共享文件夹和 DeviceStateCache 仍使用官方 2.2.5 主体实现。
- [ ] 自定义场景与官方 Workflow 可以共存，菜单、路由、状态和快捷入口不互相覆盖。
- [ ] 没有恢复旧 JSON 自动化菜单或删除官方 Batch Execute。
- [ ] FRP、Flow Engine 和 WebDAV 的新增 IPv6 处理不改变 IPv4 行为。
- [ ] 官方设备生命周期、缓存刷新和应用退出清理没有被二开重复执行。
- [ ] 官方资源二进制、scrcpy、FRP、Flow Engine、aapt 和 mediamtx 未被旧分支替换。
- [ ] 全量测试中的既有官方失败有基线证据，不把新增回归错误归类为“官方问题”。

## 10. 产品、更新与数据隔离审查

- [ ] 产品名为 `VMOS Edge Fix`，版本为合法 SemVer `2.2.5-fix-1`。
- [ ] `appId`、可执行文件名和用户数据目录与官方客户端隔离。
- [ ] userData 隔离发生在导入数据库、日志、配置管理器之前。
- [ ] 桌面端自动更新确实禁用，但 CBS 更新检查仍保留。
- [ ] 固定 `zh-CN` 是明确产品决策；隐藏语言切换不会破坏已有配置。
- [ ] 顶部菜单溢出、窗口缩放、低分辨率和新增菜单数量经过 UI 检查。
- [ ] 安装 Fix 客户端不会覆盖官方客户端快捷方式、数据或安装目录。

重点文件：

- `package.json`
- `electron-builder.yml`
- `src/main/bootstrap.ts`
- `src/main/index.ts`
- `src/renderer/src/App.vue`
- `src/renderer/src/layout/components/Header.vue`
- `src/renderer/src/layout/components/TabBar.vue`

## 11. 构建、依赖和跨平台审查

- [ ] `pnpm@9.7.1` 锁定值、lockfile 和 CI/开发文档一致。
- [ ] `better-sqlite3` 在 Node 测试 ABI 与 Electron 运行 ABI 之间有清晰、可重复的重建流程。
- [ ] 当前未提交的 `scripts/rebuild-native.cjs` 和 `postinstall` 修改需单独审查，不能默认归入 `46e8f273`。
- [ ] `postinstall` 失败时日志、退出码和恢复方式清楚，不会静默留下错误 ABI。
- [ ] `build:scenes`、`build:pack`、`build:unpack` 和正式 Windows 打包顺序正确。
- [ ] 无签名构建与正式签名构建行为区分清楚。
- [ ] Windows 创建符号链接权限不足时有文档化解决方式，不通过修改正式签名配置规避。
- [ ] macOS/Linux 构建脚本不会携带无效签名、错误架构原生模块或 Windows 专用路径。
- [ ] 场景 Python 依赖保持在 `vmos_scripts/requirements.txt`，不进入桌面端 `package.json`。

## 12. 测试与验证矩阵

### 12.1 自动化检查

- [ ] `corepack pnpm@9.7.1 typecheck:node`
- [ ] `corepack pnpm@9.7.1 typecheck:web`
- [ ] 本次新增的 TS/Vue/CJS 文件通过 ESLint。
- [ ] 代理、分组、绑定、场景、媒体扫描、随机机型和 IPv6 定向测试通过。
- [ ] 全量 Vitest 的失败逐项与官方 `master` 对照，新增失败必须阻断合入。
- [ ] `vmos_scripts` 语法、配置加载、156 个单元测试和场景构建通过。
- [ ] Electron 生产构建通过。
- [ ] Windows 解包后存在主程序、原生模块和两个 `.vmos-scene` 包。

### 12.2 数据库升级测试

- [ ] 全新安装。
- [ ] 官方 2.2.5 数据库升级。
- [ ] 旧 `fix-master` 数据库升级。
- [ ] 有代理但没有代理分组的数据升级。
- [ ] 有中转代理、历史绑定和自定义场景的数据升级。
- [ ] 升级中断后再次启动。
- [ ] 降级回旧版本的风险和备份策略明确。

### 12.3 真实设备矩阵

- [ ] IPv4 主机、IPv6 主机和域名主机。
- [ ] 单台设置/关闭库代理。
- [ ] 单台设置/关闭自定义代理。
- [ ] 标准模式切增强模式、增强切标准。
- [ ] 带中转代理、IP 仿真、DNS 和 UDP 的配置。
- [ ] 批量统一代理、一对一代理、部分失败、取消和重试。
- [ ] 设置后重启云机、重启主机、重启客户端和异常退出恢复。
- [ ] Google 检测成功/失败/超时。
- [ ] 单文件上传、批量安装、媒体扫描支持/不支持镜像。
- [ ] 随机机型与手动导入 ADI 的批量创建。
- [ ] 自定义场景安装、配置、运行、停止、资源查看/导入/导出。

## 13. 审查结果记录模板

每条问题使用以下格式，避免只有口头结论：

```text
编号：CR-001
等级：P0 / P1 / P2 / P3
状态：待处理 / 已修复 / 接受风险 / 产品确认 / 无法验证
模块：
文件与函数：
触发条件：
实际行为：
期望行为：
数据或安全影响：
修复建议：
测试证据：
负责人：
```

## 14. 合入判定

只有满足以下条件才建议合入或发布：

- [ ] 所有 P0 已修复并有回归测试。
- [ ] P1 已修复，或由产品/技术负责人明确接受风险。
- [ ] 数据库升级至少覆盖官方库和旧二开库的真实备份样本。
- [ ] 代理重启、中转绑定、失败回滚三个已知风险已有明确结论。
- [ ] 真实设备验证覆盖至少一种库代理、一种自定义代理和一次批量部分失败。
- [ ] 没有新增全量测试失败。
- [ ] 构建产物、场景包和原生依赖 ABI 已检查。
- [ ] 未提交工作区改动与目标提交严格分离。
- [ ] 发布说明明确列出保留的二开能力、未验证项和已接受风险。
