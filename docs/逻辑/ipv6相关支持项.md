# IPv6 相关支持项

## 1. 结论

客户端已补充已知 IPv6 主机的原生直连支持，不使用 Node 中转。手动添加、已添加主机的周期扫描、Container API、Control API、实时投屏/音频/触控和群控均在 URL/WebSocket 边界处理 IPv6 方括号。IPv6 自动发现仍不支持，原因是现有 CBS 发现协议只有 IPv4 单播扫描模型，不能通过遍历 IPv6 `/64` 实现。

| 功能 | 当前结论 | 主要原因 |
| --- | --- | --- |
| 手动添加 IPv6 主机 | 已支持 | 支持标准压缩/完整 IPv6，入库前统一去方括号并规范化，主机检查 URL 自动添加 `[]` |
| 通过域名添加 IPv6 主机 | 已支持 | 域名原样入库，请求时由系统 DNS 解析；动态 A/AAAA 变化后无需重新登记主机 |
| 自动扫描发现 IPv6 主机 | 不支持 | 只枚举 IPv4 网卡/网段，使用 `udp4` 逐个扫描 IPv4 地址 |
| 周期扫描 IPv6 主机下的云机 | 已支持 | `GET_DB` 经过统一 URL 构造器生成 `http://[IPv6]:18182/...` |
| 单机投屏、音频、触控 | 已支持 | 调用 Web SDK 前将 IPv6 格式化为 `[IPv6]`，SDK 最终生成合法 WebSocket URL |
| 群控 | 已支持 | 加入/离开群控的目标地址都经过相同 IPv6 格式化 |
| Control API / 其他 HTTP 操作 | 已支持 | 公共构造器及 AI、自动化私有入口均使用统一 IPv6 URL authority 格式 |
| 自定义场景脚本 | 已支持 | Electron 将裸 `host_ip` 作为独立进程参数传入，Python `vmos_helper` 仅在构造 VMOS URL 时添加 `[]` |

服务端能力仍以实际部署为准。本次联调已确认一台真实主机的 18182、video、audio、touch TCP 端口可通过 IPv6 建连，其中 18182 Container API 返回成功，video WebSocket 返回 101；其他型号、版本和 macvlan 云机仍需按验证矩阵回归。

## 2. 应用启动后的两类扫描

应用创建主窗口后依次启动两套任务：

1. `UDPScanner.startAutoScan(30)`：每 30 秒发现局域网内尚未记录的主机。
2. `HostScannerQueue.start()`：每 3 秒遍历已经入库的主机，同步各主机下的云机列表和在线状态。

入口位于 `src/main/index.ts` 的 `createWindow()`。窗口聚焦、系统恢复和解锁会触发已入库主机的 `forceScan()`，不会额外触发一次 UDP 自动发现。

## 3. 添加主机链路

### 3.1 调用链

```text
云手机页“添加主机”
  -> AddHost.init() 打开弹窗并读取主机分组
  -> validateIPs() 校验逗号/换行分隔的地址
  -> IPv4/IPv6 规范化；域名保持原文
  -> GET http://{URL地址}:18182/v1/get_hardware_cfg
  -> 从响应 data.device_id 取得主机 ID
  -> DATA_EVENTS.ADD_HOST
  -> HostManager.addHosts()
  -> hosts 表新增/更新，并发送 HOST_ADDED/HOST_UPDATED
```

关键代码：

- 表单、校验、主机检查：`src/renderer/src/views/cloudPhone/modules/addHost.vue`
- 域名解析、添加主机 IPC：`src/main/core/ipc/handlers/host.handler.ts`
- 去重和入库：`src/main/core/store/modules/HostManager.ts`
- 主机数据结构：`src/shared/ipc/data.types.ts` 中的 `Host.ip`

### 3.2 IPv6 处理

1. `src/shared/api/address.ts` 提供统一地址能力。`normalizeHostAddress()` 去除输入方括号并将同一 IPv6 规范为稳定的压缩形式；`formatHostForUrl()` 只在进入 URL/WebSocket authority 时添加方括号；`formatHostPort()` 用于 ADB 等带端口地址展示。
2. `addHost.vue` 使用标准 URL 解析能力校验 IPv6，不再使用仅接受完整 8 段的正则，因此 `2001:db8::1` 和完整写法都能识别并规范化。
3. 主机检查复用 `buildApiUrl()`，IPv6 会生成 `http://[2001:db8::1]:18182/v1/get_hardware_cfg`。
4. 域名不再在添加时固化为某个 IP。心跳检查和后续业务请求都保留域名，由系统 DNS 在每次建立连接时解析，适配动态 A/AAAA 记录。`DATA_EVENTS.RESOLVE_DOMAIN` 仍保留给其他调用方，并维持 A 记录优先、无 A 时回退 AAAA 的兼容行为。
5. `Host.ip` 和 SQLite `TEXT` 保存不带 `[]` 的规范化裸地址，方括号不会进入业务比较和数据关联。
6. 暂不支持带 zone ID 的链路本地地址，例如 `fe80::1%en0`；URL 解析器、作用域接口选择和跨平台名称均需单独设计。

## 4. 自动发现主机（UDP 扫描）

### 4.1 调用链

```text
UDPScanner.startAutoScan(30)
  -> discoverUdpDevices()
  -> getLocalNetwork() 选择首个非内部 IPv4 网卡
  -> ip.cidrSubnet() 计算 IPv4 首尾地址
  -> 对尚未入库的 IPv4 地址并发调用 scanSingleIP()
  -> dgram.createSocket('udp4')
  -> 向 {IPv4}:7678 发送 "lgcloud"
  -> 解析 "CBS:{id}:{name}" 响应
  -> HostManager.handleHostDiscovery()
  -> 新增或更新 hosts 表并通知前端
```

### 4.2 IPv6 阻断点

- `getLocalNetwork()` 明确只选择 `conf.family === 'IPv4'`。
- 网段计算和地址遍历依赖 `ip.cidrSubnet`、`ip.toLong`、`ip.fromLong`，是 IPv4 地址模型。
- UDP socket 固定为 `udp4`。
- IPv6 常用 `/64` 网段无法像 IPv4 小网段一样逐地址穷举；IPv6 自动发现不能只把 `udp4` 替换为 `udp6`，需要服务端支持的 IPv6 组播/发现协议，或改为明确候选地址扫描。

因此，当前自动发现只能发现 IPv4 主机，不能发现 IPv6-only 主机。

## 5. 已添加主机的周期扫描

### 5.1 调用链

```text
HostScannerQueue 每 3 秒 loop()
  -> hostManager.getHosts()
  -> 按 host.ip 去重并加入并发队列
  -> scanHost(host)
  -> DeviceManager.syncHostDevices(host.ip, host.id)
  -> POST http://{host.ip}:18182/container_api/v1/get_db
  -> 按接口 list 新增、更新、删除 devices 表记录
  -> 成功时主机标记 online；网络失败时主机标记 offline
```

### 5.2 IPv6 处理

`DeviceManager.syncHostDevices()` 通过 `buildApiUrl()` 构建请求。公共构造器现在先调用 `formatHostForUrl()`：

```text
http://${formatHostForUrl(ip)}:${port}${path}
```

因此 IPv4 和域名保持原格式，IPv6 生成 `http://[IPv6]:18182/container_api/v1/get_db`。同步设备时 `DeviceManager` 仍以发起扫描使用的 `ip` 覆盖接口自报的 IPv4 `host_ip`，保证 `hosts.ip` 和 `devices.host_ip` 都关联到用户添加的 IPv6 地址。

`buildApiUrl()` 还是绝大多数 Container API 的公共入口，所以主机详情、重启/重置主机、镜像、创建/启停/重启/重置云机、文件、备份、代理、定位等操作同时获得 IPv6 支持。打开 API 文档的入口也改为复用该构造器。

### 5.3 主机添加成功后变离线的排查记录

2026-07-22 实际界面曾出现 IPv6 主机能添加、主机 ID 正常，但随后状态变红的情况。主进程日志确认当时运行中的扫描器仍在使用修改前的内存代码：

```text
calling API http://2409:...:ff8:18182/container_api/v1/get_db
TypeError: Invalid URL (ERR_INVALID_URL)
```

错误 URL 缺少 IPv6 authority 必需的方括号，后台扫描因此将主机标记为 `offline`。当时磁盘上新的 `out/main/index.js` 已包含 `formatHostForUrl()`，但 Electron 主进程不会因为构建文件被覆盖而自动替换已加载到内存的代码。

修改公共 URL 构造逻辑后，需要完全退出并重新启动开发中的 Electron 应用，不能只刷新渲染页面。重启后日志中的周期扫描 URL 应为：

```text
http://[2409:...:ff8]:18182/container_api/v1/get_db
```

如果重启后仍显示离线，先查看 `DeviceManager.syncHostDevices: calling API` 记录是否带方括号，再根据后续错误区分 URL 构造问题与 IPv6 路由、防火墙或 CBS 监听问题。

## 6. 机器操控链路

机器操控包含两类连接：实时画面/声音/输入使用 WebSocket，设备管理和模拟能力使用 HTTP Control API。

### 6.1 实时投屏、音频和触控

```text
打开云机窗口
  -> phone/index.vue 的 startClient()
  -> 选择连接地址
       macvlan：device.ip + 固定 video/audio/touch 端口
       非 macvlan：device.host_ip + get_db 返回的 tcp_* 端口
  -> new VmosEdgeClient({ config: { ip, deviceId, ports } })
  -> SDK 分别建立 video/audio/touch WebSocket
  -> 画面解码、声音播放、键鼠/触控指令发送
```

主云机窗口位于 `src/renderer/src/views/phone/index.vue`。自动化页和 AI Agent 页也各自创建 `VmosEdgeClient`，分别位于 `src/renderer/src/views/automation/index.vue`、`src/renderer/src/views/aiAgent/index.vue`。群控通过 `joinGroupControl()` 为其他设备建立触控连接，复用相同地址模型。

项目当前安装 `@vmosedge/web-sdk@1.2.7`。该版本内部 `getUrl()` 按以下形式直接拼接：

```text
ws(s)://${ip}:${port}
```

SDK 本身不会识别并包裹 IPv6 字面量。本次不修改或中转 SDK，而是在所有 `VmosEdgeClient` 调用边界将 IPv6 转成 `[IPv6]`。SDK 最终生成 `ws(s)://[IPv6]:端口`，覆盖主云机窗口、自动化、AI Agent 以及群控的加入/离开触控连接。传给 SDK 的 IPv4 和域名保持不变。

### 6.2 HTTP Control API 和辅助操作

调用链主要有两种：

- `buildDeviceApiUrl(host_ip, deviceId, path)` -> `http://{host_ip}:18182/android_api/v2/{deviceId}/{path}`；短信、联系人、通话记录、电池、传感器等使用该入口。
- `src/renderer/src/utils/deviceApi.ts` 根据网络模式选择 `http://{device.ip}:18185/api/...` 或 `http://{host_ip}:18182/android_api/v2/...`；AI、AI Agent、无障碍接口和 SSE 使用该入口。

`buildDeviceApiUrl()` 已接入 `formatHostForUrl()`；`deviceApi.ts` 的 macvlan 直连和主机代理分支也使用相同方法。自动化服务和 AI Agent 私有 Control API 构造器改为复用 `buildDeviceApiUrl()`，避免再次产生未带方括号的 URL。

此外还有两类相关边界：

- `HostManager.openApiDetail()` 使用 `buildApiUrl()` 生成 IPv6 API 文档地址。
- 云机列表、网格、详情和云机窗口统一通过 `formatHostPort()` 展示/复制 ADB 地址，IPv6 输出 `[IPv6]:端口`。

官方 2.2.5 新增的 Workflow、批量工作流、Flow Engine 健康检查/部署检查也已在
URL authority 边界调用 `formatHostForUrl()`；FRP 服务端/客户端仪表盘链接与 WebDAV
共享目录访问地址采用同一规则。因此这些新版模块不会再把裸 IPv6 与端口直接拼接成
无效 URL。

自定义场景运行时，渲染进程从已选容器读取 `host_ip`，主进程使用参数数组和
`shell: false` 将其原样传给每个 Python 子进程的 `--device-host`。参数层不预先添加
方括号，避免影响地址展示和业务比较；场景入口最终调用
`vmos_helper.build_control_base_url()`，由 `format_host()` 在 URL authority 边界把裸
IPv6 转换为 `http://[IPv6]:18182/android_api/v2/<device_id>`。不同容器分别持有自己的
参数对象和进程，不会互相覆盖。完整链路见
[自定义场景逻辑](./自定义场景逻辑.md)。

API 参考文档中的现状：

- `docs/api/vmos-control-api.txt` 只描述 `http://{主机IP}:18182/...`、`http://{云机IP}:18185/...`，示例均为 IPv4，没有声明 IPv6 支持。
- `docs/api/vmos-javascript-sdk.txt` 将 SDK 的 `ip` 描述为“IP 地址或域名”，示例为 IPv4/域名，没有说明 IPv6 字面量格式。
- `docs/api/vmos-container-api.txt` 的主机网络配置示例只有 IPv4、IPv4 网关、掩码和子网，没有 IPv6 字段约定。

API 文档未明确承诺 IPv6，因此不同 CBS/镜像版本仍需实际验证监听地址。客户端不会依赖接口响应中的自报 IPv4 作为已添加 IPv6 主机的连接地址。

### 6.3 2.2.4 批量代理的版本边界

2.2.4 安装包中的批量设置和关闭代理会逐台请求：

```text
POST http://{host_ip}:18182/android_api/v1/proxy_set/{db_id}
GET  http://{host_ip}:18182/android_api/v1/proxy_stop/{db_id}
```

该安装包的 `buildApiUrl()` 仍直接拼接 `${ip}`，没有调用 `formatHostForUrl()`。裸 IPv6 会生成缺少方括号的无效 URL，因此官方 2.2.4 构建本身不具备这两条批量代理链路的 IPv6 支持。

当前 `fix-master` 已在公共 `buildApiUrl()` 中统一处理 IPv6。移植 2.2.4 的
`batchProxy` 时继续复用了该公共构造器，没有带入旧版 URL 拼接，因此当前分支的批量
设置和关闭代理会生成合法的 IPv6 URL。

为满足 CBS 的模式切换和运行态清理约束，当前分支的单台、批量设置已统一改为
`proxy_stop -> proxy_set`。需要重启时先通过国家、语言和时区接口应用 IP 模拟环境，再在
重启前后分别关闭代理，最终只设置一次完整代理并重注入 GPS。`proxyDeviceApi.ts` 和
`proxySimulation.ts` 中的代理、地区、时区和 GPS 接口均通过 `buildApiUrl()` 生成地址，
没有引入裸 IPv6 拼接。历史 2.2.4 行为见
[2.2.4批量设置和关闭代理逻辑](./2.2.4批量设置和关闭代理逻辑.md)，当前修复链路见
[代理设置、关闭与模式切换逻辑](./代理设置关闭与模式切换逻辑.md)。

2026-08-11 增加的开机后代理恢复也沿用同一地址边界：主进程启动请求通过
`buildApiUrl()` 调用 `/container_api/v1/run`；渲染进程随后使用
`waitForDeviceRunning()`、`waitForRomReady()`、`getDeviceProxy()` 和
`replaceDeviceProxy()` 等公共 helper 轮询实例并执行 `proxy_get -> proxy_stop ->
proxy_set`。这些 helper 均通过 `buildApiUrl()` 构造 URL，因此裸 IPv6 主机地址会在
authority 中自动添加方括号，没有引入新的 IPv4 专用拼接。

### 6.4 镜像导入和 2.2.4 主机批量上传

2.2.4“主机面板 -> 批量操作 -> 上传镜像”直接复用该版本的公共 `buildApiUrl()`：

```text
http://${ip}:18182/v1/import_image
```

该构造器没有给 IPv6 地址加方括号，所以官方 2.2.4 构建的主机批量上传不支持裸 IPv6。

当前 `fix-master` 的“镜像管理 -> 导入镜像”只操作桌面端本地文件，不涉及主机网络。创建或升级云机时向主机按需上传镜像，主机镜像列表查询使用已经修复的 `buildApiUrl()`，主进程上传则把 `host.ip` 作为 Node HTTP 的 `hostname` 传入，保留 IPv6 兼容处理。完整链路见 [镜像导入与2.2.4主机批量上传逻辑](./镜像导入与2.2.4主机批量上传逻辑.md)。

### 6.5 2.2.4 创建云机时设置代理

2.2.4 创建云机时不会先创建实例再调用 `proxy_set`，而是把完整代理对象放入创建请求的 `proxy` 字段：

```text
POST http://{host_ip}:18182/container_api/v1/create
```

该安装包仍使用直接拼接 `${host_ip}` 的旧版 `buildApiUrl()`，裸 IPv6 会生成缺少方括号的无效 URL，所以官方 2.2.4 的创建代理链路不支持裸 IPv6 主机地址。

当前分支的 `buildApiUrl()` 已统一调用 `formatHostForUrl()`。后续移植创建代理功能时只需继续复用公共构造器，不应带入旧版 URL 拼接。完整业务链路见 [2.2.4创建云机时设置代理逻辑](./2.2.4创建云机时设置代理逻辑.md)。

## 7. 本次实现与保留边界

### 7.1 已实现：地址规范化和 URL 构造

- 新增 `src/shared/api/address.ts`：存储和业务比较使用不带 `[]` 的裸主机地址；进入 HTTP/WebSocket URL authority 时，IPv6 字面量统一包为 `[addr]`；域名和 IPv4 保持原样。
- 使用标准 URL IPv6 解析能力代替完整 8 段正则，支持常用压缩 IPv6，并规范化同一地址的文本形式。
- 已修改 `buildApiUrl()`、`buildDeviceApiUrl()`、`deviceApi.ts`、自动化/AI Agent URL 构造器、添加主机检查、API 文档地址和 ADB 展示。
- Web SDK 1.2.7 不做依赖内补丁；主窗口、自动化、AI Agent 和群控统一在传参边界格式化地址。

### 7.2 已实现：DNS 和数据一致性

- IP 字面量在入库前统一规范化；域名原样保存，不把动态 DNS 结果固化到数据库。
- IPv6 在入库前统一大小写和压缩形式，避免同一地址以不同文本形式绕过去重。
- 周期同步将当前主机地址写入 `devices.host_ip`，不会被 CBS 响应中自报的 IPv4 覆盖。
- 双栈主机仍可能被 IPv4 UDP 自动发现；`HostManager.handleHostDiscovery()` 检测到同一主机 ID 已登记 IPv6 时保留原 IPv6，只更新名称、在线状态和活跃时间，避免连接地址被自动改回 IPv4。

### 7.3 保留边界：扫描发现

- 已添加主机的周期扫描通过公共 URL 构造器支持 IPv6，但仍依赖服务端监听 IPv6。
- 自动发现需要确定 CBS 的 IPv6 发现协议，再实现 `udp6`、IPv6 组播地址、网卡 scope/interface 选择和响应地址处理；不能扫描整个 `/64`。
- 双栈环境要避免同一物理主机通过 IPv4/IPv6 被识别成两条记录，应以 CBS 返回的 `device_id` 为主键更新地址。

### 7.4 保留边界：服务端和特殊地址

- 当前 SDK 1.2.7 只在内部 `getUrl()` 使用传入的 `ip`，调用方传入 `[IPv6]` 可以生成合法 WebSocket URL。后续升级 SDK 时要回归其是否自行添加方括号，防止双重格式化。
- 每个部署环境仍需确认 CBS 的 18182、Android 直连的 18185，以及 `get_db` 返回的 video/audio/touch 端口均监听 IPv6。
- 确认防火墙、反向代理、TLS/WSS 和 Electron 网络策略允许 IPv6 连接。
- 链路本地 zone ID 地址和 IPv6 UDP 自动发现不在本次支持范围。
- 本次明确不实现 Node 本地中转；若本机没有 IPv6 路由或服务端只监听 IPv4，本地中转也不能解决，需由网络或服务端处理。

## 8. 建议验证矩阵

回归至少覆盖：

| 场景 | 地址示例 | 预期 |
| --- | --- | --- |
| IPv4 回归 | `192.168.1.10` | 添加、扫描、投屏和操控保持正常 |
| 完整 IPv6 | `2001:db8:0:0:0:0:0:10` | 可添加，落库规范化，URL 正确带 `[]` |
| 压缩 IPv6 | `2001:db8::10` | 可添加并与同地址完整写法去重 |
| IPv6-only 域名 | 仅 AAAA 记录 | 按既定 DNS 策略添加并连接 |
| 双栈域名 | A + AAAA | 地址选择和失败回退符合既定策略 |
| 非 macvlan 云机 | IPv6 主机代理 | `get_db`、HTTP Control、video/audio/touch 正常 |
| macvlan 云机 | 云机自身 IPv6 | 18185 直连和固定 WebSocket 端口正常 |
| 群控 | IPv4/IPv6 混合设备 | 所有目标触控连接正常，单个失败不误伤其他目标 |
| 链路本地地址（不支持） | `fe80::...%接口` | 表单提示地址格式无效，不生成错误 URL |

验证时应同时检查主机在线状态、`hosts.ip`/`devices.host_ip` 关联、重复主机合并、窗口投屏、声音、键鼠触控、群控、Control API 和错误重连日志。

## 9. 已完成的真实网络预验证

在一台真实 IPv6 CBS 主机上已取得以下结果，地址在文档中脱敏：

- `curl -g -6 http://[2409:...:ff8]:18182/v1/get_hardware_cfg` 返回 `code: 200`。
- `curl -g -6 -X POST http://[2409:...:ff8]:18182/container_api/v1/get_db` 返回 `code: 200` 和 5 台云机。
- 一台运行中云机的 video、audio、touch TCP 端口均通过 `nc -6` 建连。
- video 端口的 WebSocket Upgrade 返回 `HTTP/1.1 101 Web Socket Protocol Handshake`，并开始输出二进制视频数据。
- 本地无文件原型验证过 `ws://127.0.0.1` 到 IPv6 上游的透明转发，但产品实现按要求采用原生 IPv6 直连，未加入 Node 中转代码。

上述结果证明该测试环境的 CBS 管理端口和实时通道具备 IPv6 网络能力。客户端代码完成后仍需在实际 Electron 界面执行添加主机、周期同步、投屏、音频、触控、群控和 Control API 的完整回归。

## 10. IPv4-only 访问端的公网回退边界

公网 IPv6 直连只解决访问端本身具备 IPv6 路由的情况。访问端只有 IPv4、而部署侧又没有公网
IPv4 时，单纯在同一内网的极空间部署 Nginx、socat 或 `frps` 不会产生公网 IPv4 入口：公网
客户端仍然无法到达极空间。

极空间可以承担常驻内网网关，但需要选择以下一种外部可达机制：

- 受控客户端安装组网软件，通过 NAT 穿透尽量与极空间点对点直连，失败时回退中继；
- FRP XTCP 打洞成功后绕过 `frps` 数据面，并配置 STCP/TCP 可靠回退；
- 极空间主动连接公网边缘隧道；
- 继续使用具备公网 IPv4 的服务器中转。

如果极空间上的 `frpc` 仍连接原 3 Mbps `frps`，所有业务数据仍经过服务器出站，带宽瓶颈不会
因内网多了一跳而消失。推荐保留“IPv6 直连优先”，IPv4-only 受控客户端使用极空间组网网关，
FRP 只做可靠兜底；APK 和普通大文件通过对象存储签名 URL 让盒子主动拉取，避免经过低带宽
FRP。完整设计、当前 FRP 改造边界和验证步骤见
[公网 IPv4 缺失下的远程访问与大文件传输方案](./公网IPv4缺失下的远程访问与大文件传输方案.md)。
