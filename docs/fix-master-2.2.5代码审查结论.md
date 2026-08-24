# fix-master-2.2.5 代码审查结论

> - 审查日期：2026-08-20
> - 审查对象：合并提交 `46e8f273`（双亲：官方 `08f27842` + 旧二开 `89423eb5`）
> - 审查基线：官方 `master` / `upstream/master` / tag `2.2.5` = `08f27842`
> - 审查方式：静态代码审查 + Git 差异分析（**未执行编译、typecheck、单元测试和真机验证**）
> - 依据文档：`docs/fix-master-2.2.5代码审查清单.md`

---

## 一、结论摘要

合并质量整体良好：无删除官方文件、无重命名、`resources/` 与官方零差异、没有重复实现、
官方 2.2.5 的 Workflow / AI Agent / Batch Execute / 代理源导入等能力全部保留。
数据库迁移、场景包解压安全边界、进程参数处理都达到了可接受水平。

**清单第 3 节列出的两个 P0 风险（CR-001 / CR-002）、全部 3 个 P1（CR-003~CR-005）、
全部 6 个 P2（CR-006~CR-011）、全部 2 个 P3（CR-012、CR-013）经代码确认后已全部修复或处理**。
其中 CR-002（先落库后下发）曾是二开相对官方 2.2.5 的**顺序回归**，现已恢复为
"远端下发成功后再落库"的顺序；CR-004 / CR-005 属于需要产品决策的项，已分别与用户确认
（默认值保留现状、单台设置改为默认关闭的显式重启开关）；CR-012 做了完整的真实端到端验证
（反复切换 Node/Electron ABI 并实际跑测试），顺带把 CR-006 / CR-007 之前"未在真实 SQLite
上验证"的遗留问题也一并解决了。修复细节见下方问题清单。
**结论为暂不建议直接合入**，原因不是还有已知代码缺陷，而是"合入前还需补"一节列出的验证工作
（数据库升级实测、真机验证、发布说明）本次仍未执行。

| 等级 | 数量 | 编号 |
| --- | --- | --- |
| P0 | 2 | CR-001, CR-002 |
| P1 | 3 | CR-003, CR-004, CR-005 |
| P2 | 6 | CR-006 ~ CR-011 |
| P3 | 2 | CR-012, CR-013 |

---

## 二、问题一：分支基线核对

**结论：基线正确，且上游确为最新。**

| 引用 | 提交 |
| --- | --- |
| `refs/heads/master` | `08f27842` |
| `refs/remotes/origin/master` | `08f27842` |
| `refs/remotes/upstream/master` | `08f27842` |
| `refs/tags/2.2.5` | `08f27842` |
| `refs/heads/fix-master-2.2.5` | `46e8f273` |
| `refs/heads/fix-master`（旧二开） | `89423eb5` |

- 已重新 `fetch` 上游 `vmos-dev/vmos-edge-desktop`，其 `master` 最新提交即 `08f27842`
  （`chore: remove bundled nginx resources`），仓库最新 tag 为 `2.2.5`。**没有落后于上游。**
- `46e8f273` 是唯一的 first-parent 提交，第一父节点严格是官方 `08f27842`，
  第二父节点是旧 `fix-master`。基线关系符合预期。
- `git diff origin/master..origin/fix-master-2.2.5`：259 个文件、+50045 / -814，
  其中 `--diff-filter=D` 和 `--diff-filter=R` 均为**空**，`resources/` 差异条数为 **0**。
  清单第 2 节"官方结构与资源没有被旧二开覆盖"这一项**通过**。

> 注意：`packed-refs` 里 `refs/heads/master` 仍是旧值 `6d218bf5`，被松散 ref 覆盖，
> 不影响实际结果，但 `git gc` 后容易造成误读，建议清理。

### 旧二开功能迁移情况

对比 `origin/fix-master` 与合并结果，只有下列文件消失，且全部合理：

- `moveGroup.vue`、`uri-parser.ts`、`analytics*.ts`、`aiAssistant` 语言包、`dev-app-update.yml`
  —— 官方 2.2.5 自己删除/替换的文件，属正常跟随。
- `utils/proxyPayload.ts` —— 逻辑已并入官方的 `services/proxyService.ts`，
  对应测试 `__tests__/proxyPayload.test.ts` 也已改为从 `proxyService` 导入。**没有产生双份实现。**
- `ImportProxySourceDialog.vue` 旧二开自己写过一份（246 行），官方 2.2.5 也做了一份（429 行）。
  合并保留了**官方版本**，只叠加了 9 行分组适配。这是本次合并处理得最好的一处。

---

## 三、问题二：代理二开的必要性判定

把代理相关改动按"官方有没有解决"分成三类：

### A. 官方 2.2.5 确实没解决，二开必要（建议保留）

| 改动 | 官方现状 | 判定 |
| --- | --- | --- |
| `proxy_stop -> proxy_set` 顺序（`replaceDeviceProxy`） | 官方 `applyProxyToDevice` **只 POST `proxy_set`，不先关闭**。标准/增强模式互切依赖清理旧运行态 | 必要 |
| 重启后等待实例 `running` + ROM ready 再重下发完整配置（`restartAndReapplyDeviceProxy`） | 官方重启后**不重下发**，依赖 CBS 自恢复裁剪配置 | 必要 |
| 容器未就绪重试（`proxyOperationRetry`，120s 上限 + 1.5s 间隔） | 官方无重试 | 必要 |
| SS `plugin-opts` 字符串 → 对象归一化（`normalizeProxyRuntimeConfig`） | 官方 `mergeConfig` 直接 `parseUri` / `JSON.parse`，旧数据是字符串时原样下发 | 必要 |
| 关闭 IP 仿真时显式下发 `extraData.enabled=false` | 官方只在开启时下发 `extraData`，关闭时**什么都不发**，设备侧仿真关不掉 | 必要 |
| 代理日志脱敏（`logProxyOperation` 只记 metadata，有单测断言不含密码） | 官方无结构化日志 | 必要，质量高 |
| 统一地址格式化 `shared/api/address.ts`（IPv6 authority 加方括号） | 官方 2.2.5 无此抽象 | 必要 |

### B. 官方没有，属于新增功能（不是"修复"，是产品扩展）

代理分组（`proxy_default` + 级联选择器）、代理绑定审计（`proxy_device_bindings`）、
批量检测与检测历史（`ProxyBatchTestService` + `proxy_test_history`）、
代理使用情况弹窗、Google 连通性检测。

这些都是新表 + 新文件叠加，**没有改写官方原有实现**，后续合并上游冲突面可控。

### C. 产品偏好，不是技术必需（建议重新确认，这些会持续增加合并成本）

| 改动 | 官方行为 | 二开行为 |
| --- | --- | --- |
| `engineType` 默认值 | 默认 `0`（标准），选择器可见 | 默认 `1`（增强），选择器默认隐藏 |
| 换国家后重启 | `setProxy.vue` 弹框问用户"是否重启"，用户确认后才重启 | `autoRestartOnCountryChange: true`，**直接重启，取消了确认环节** |
| 语言 | 系统语言 / localStorage 优先，fallback 英文 | 硬编码 `zh-CN`，且模块加载时**无条件写入 localStorage 覆盖用户旧选择** |

第二项（自动重启）是我认为最值得回退的一条：它改的是官方交互契约，不是在修 bug，
而且和 CR-001 的双重重启风险叠加在同一条链路上。

### D. 二开相对官方的**回归**（必须修）

自定义代理的落库时机。官方 2.2.5 是：

```
proxy_set 成功  ->  saveCustomProxyWithToast()   // 后置、不阻塞
```

二开改成：

```
await saveCustomProxy()   // 先落库，拿 savedProxyId
->  applyCustomProxyToDeviceRobust()   // 再下发
```

动机是需要 `proxyId` 去建绑定记录，但代价是**远端一次都没成功也会在本地代理库留下记录**。
详见 CR-002。

---

## 四、问题清单

### CR-001

```
编号：CR-001
等级：P0
状态：已修复
模块：代理运行态设置
文件与函数：
  src/renderer/src/views/cloudPhone/utils/proxyDeviceApi.ts :: restartAndReapplyDeviceProxy
  src/renderer/src/views/cloudPhone/services/proxyService.ts :: buildProxyPayload / buildCustomProxyPayload
  src/renderer/src/views/cloudPhone/modules/setProxy.vue :: handleSave
  src/renderer/src/views/cloudPhone/modules/batchProxy.vue :: handleSubmit
触发条件：开启 IP 仿真设置代理（单台或批量），此时 restartRequired=true 且 extraData.isRestart=true
实际行为：
  buildProxyPayload 在 ipSimulatorDisabled=true 时把 options.isRestart 写进 params.extraData.isRestart。
  restartAndReapplyDeviceProxy 关闭代理 -> 客户端主动重启 -> 等 running/ROM ready ->
  replaceDeviceProxy(device, params) 使用的是**同一个 params 引用**，其 extraData.isRestart 仍为 true。
  也就是说客户端已经重启过一次，最终这次 proxy_set 仍在告诉 CBS "需要重启"。
期望行为：客户端自行完成重启后，最终重下发固定使用 extraData.isRestart=false。
数据或安全影响：一次用户操作可能触发两次重启；第二次重启发生在完整配置刚下发之后，
  可能让设备回到 CBS 持久化的裁剪配置，等于把二开的可靠性修复抵消掉。
修复建议：
  在 restartAndReapplyDeviceProxy 里对最终下发的 params 做一次浅拷贝并强制 isRestart=false，
  例如：
    const finalParams = params.extraData && typeof params.extraData === 'object'
      ? { ...params, extraData: { ...params.extraData, isRestart: false } }
      : params
  参考实现已经存在：proxyDeviceApi.ts :: buildProxySetParamsFromSnapshot 第 501 行
  在恢复链路里正是这样写的（params.extraData = { ...currentConfig.extraData, isRestart: false }），
  设置链路只是漏了同样的处理。
修复记录：
  restartAndReapplyDeviceProxy 在调用 replaceDeviceProxy 前对 params 做浅拷贝，
  强制 finalParams.extraData.isRestart = false，不再复用调用方传入的原始引用。
  已在 proxyDeviceApi.test.ts 新增用例
  "forces isRestart to false on the final proxy_set after the client already restarted"，
  断言最终 proxy_set 请求体的 extraData.isRestart === false，且不修改调用方原始 params 对象。
测试证据：proxyDeviceApi.test.ts 全部 20 条用例通过（含新增用例）。
```

### CR-002

```
编号：CR-002
等级：P0
状态：已修复
模块：自定义代理落库
文件与函数：
  src/renderer/src/views/cloudPhone/modules/setProxy.vue :: handleSave（custom 分支）
  src/renderer/src/views/cloudPhone/modules/batchProxy.vue :: handleSubmit（custom 分支）
触发条件：使用"自定义代理"设置，且 proxy_stop / 重启 / proxy_set 任一步失败，或用户中途取消批量任务
实际行为：
  两处都先 await saveCustomProxy() 把代理写入本地代理库，再执行下发。
  下发失败只弹一条 ElMessage.error，**不做任何回滚**，本地留下一条从未真正生效的代理记录，
  并且它已经进入了默认分组、参与后续的批量检测和统计。
  批量场景更严重：一次保存 + N 台设备任务，即使 N 台**全部失败**，记录依然留下。
期望行为：远端设置成功后再落库；或失败时回滚本次新建的记录。
数据或安全影响：本地代理库、绑定记录与云机真实运行态不一致；用户代理库被无效数据污染。
修复建议：
  方案一（推荐，改动最小）：恢复官方顺序，proxy_set 成功后再 saveCustomProxy。
    绑定记录改为在 save 之后补一次 bindProxy，或让 saveCustomProxy 返回后再调用 PROXY_EVENTS.BIND_DEVICE。
  方案二：保留当前顺序，但记录本次是否为"新建"（saveCustomProxy 返回值需区分新建/命中已有），
    全部任务失败时删除该新建记录。**必须区分新建与命中**，否则会误删用户已有的同参数代理。
  批量场景需明确：部分成功时保留记录，全失败或用户取消时回滚。
修复记录：
  采用方案一。applyCustomProxyToDeviceRobust 的 proxyId 参数改为
  onApplied?: () => Promise<string | undefined> 回调，在 applyDeviceProxy（proxy_set）成功后才调用，
  其返回值作为 bindProxy 使用的 proxyId。
  单台场景（setProxy.vue handleSave）：onApplied 内部才调用 saveCustomProxy，
  proxy_set 失败会抛出异常，onApplied 不会执行，不再有落库。
  批量场景（batchProxy.vue enqueueCustomProxyTasks）：save 逻辑改为 saveOnce()，
  用一个惰性 Promise 保证一批任务里只真正落库一次，且只在**第一台设备 proxy_set 成功**之后才触发；
  如果这一批设备全部失败或任务被取消，saveOnce 永远不会被调用，天然不落库，无需额外回滚逻辑；
  只要有至少一台成功，记录按预期保留。
测试证据：已跑 typecheck:web 通过；proxyDeviceApi.test.ts 与 cloudPhone 目录下现有 65 条单测全部通过。
  setProxy.vue / batchProxy.vue 目前没有针对该分支的专门单测，落库时机改动依赖代码走查，
  仍建议在合入前补充针对 saveCustomProxy 调用时机的组件级测试，并完成一次真机验证。
```

### CR-003

```
编号：CR-003
等级：P1
状态：已修复
模块：代理绑定审计
文件与函数：
  src/renderer/src/views/cloudPhone/services/proxyRuntimeService.ts :: bindProxy / applyProxyToDeviceRobust
  src/main/core/ipc/handlers/proxy.handler.ts :: PROXY_EVENTS.BIND_DEVICE
  src/main/core/store/modules/ProxyUsageManager.ts :: bindDevices
  src/main/core/dao/ProxyDeviceBindingDao.ts :: markActiveBindingsExcept
触发条件：设置一个启用了中转代理（isTransferAgent=true）的代理链
实际行为：
  applyProxyToDeviceRobust 结束时只调 bindProxy(proxy.id, device)，proxy 是**出口代理**，
  transferAgentId 对应的库代理没有建立任何绑定。
  更进一步，bindDevices 内部会执行 markActiveBindingsExcept(deviceKey, [出口id])，
  把该设备上其他 active 绑定一律置为 'replaced' —— 包括之前由 reconcileBindings 正确建立的
  中转代理绑定。结果是"用了中转代理，反而把中转的绑定关掉了"。
期望行为：出口和中转都建立当前绑定与历史绑定。
数据或安全影响：管理页"当前绑定数"少算中转代理，用户据此删除一个"没人用"的代理，
  实际会打断正在运行的代理链。
备注：主进程侧能力其实已经具备——ProxyUsageManager.bindDevices 支持代理数组，
  reconcileBindings 也已能通过 getProxiesFromConfig 还原完整链。
  缺的只是设置链路把中转 id 一起传下去，以及 BIND_DEVICE 的 IPC 契约从 proxyId 改为 proxyIds。
修复建议：
  1) PROXY_EVENTS.BIND_DEVICE 负载改为 { proxyIds: string[]; device }（保留旧 proxyId 兼容）。
  2) applyProxyToDeviceRobust / applyCustomProxyToDeviceRobust 把 transferAgentId 一并传入。
  3) 顺带确认 restoreProxyAfterDeviceStart（startProxyRecovery.ts）恢复成功后也补一次绑定，
     目前它完全不更新绑定表，只能等下一次 reconcile 校准。
  4) ProxyUsageDialog.vue 的"当前绑定数 / 历史绑定数"文案在修好之前不要暗示统计是完整的。
修复记录：
  1) PROXY_EVENTS.BIND_DEVICE 的负载改为 { proxyId?: string; proxyIds?: string[]; device }，
     proxy.handler.ts 里优先取 proxyIds，为空时回退到 proxyId，两者都空则不建立绑定；
     ProxyUsageManager 只保留 bindDevices(proxyIds[], ...)，删掉了现在没有调用方的单数
     bindDevice 包装方法。
  2) proxyRuntimeService.ts 新增导出 bindProxiesToDevice(proxyIds, device)，取代原来私有的
     bindProxy(proxyId, device)：内部去重、过滤掉 undefined，一次 IPC 调用同时传出口 + 中转
     两个 id，从根源上避免 markActiveBindingsExcept 只保留一个 id 从而把另一个已建立的绑定
     标记为 'replaced'。
     - applyProxyToDeviceRobust：buildProxyPayload 的返回值增加 transferAgent 字段，
       调用处改为 bindProxiesToDevice([proxy.id, transferAgent?.id], device)。
     - applyCustomProxyToDeviceRobust：新增 transferAgentId 参数（中转代理来自代理库，下发前
       就已知，不需要等落库），绑定时与 onApplied 返回的出口 id 合并成一次调用；
       setProxy.vue / batchProxy.vue 的自定义代理分支据此传入
       form.isTransferAgent ? form.transferAgentId : undefined。
  3) startProxyRecovery.ts 的 restoreProxyAfterDeviceStart 在 status: 'restored' 时把解析出的
     完整链（chain: LocalProxyChain）一并返回；startProgress.vue 收到 'restored' 后调用
     bindProxiesToDevice([chain.exitProxy.id, chain.transferProxy?.id], device)，
     不再需要等下一次 reconcileBindings 才校准绑定表。
  4) 绑定统计的根因已经修复，ProxyUsageDialog.vue 未做改动（无需再加不完整的免责声明）。
测试证据：
  - typecheck:web / typecheck:node 均通过。
  - 新增 services/__tests__/proxyRuntimeService.test.ts（4 条用例），覆盖
    bindProxiesToDevice 去重/为空跳过、自定义代理出口+中转一次性绑定、出口落库失败时仍绑定中转、
    库代理出口+中转一次性绑定。
  - utils/__tests__/startProxyRecovery.test.ts 同步更新为断言 'restored' 结果携带 chain。
  - cloudPhone 目录下现有单测（72 条）与主进程 ProxyUsageManager 单测全部通过；
    main/core/dao 下依赖真实 better-sqlite3 的用例受 CR-012 提到的 Node/Electron ABI
    不匹配影响，在 master 上同样失败，与本次改动无关，未受影响也未修复。
```

### CR-004

```
编号：CR-004
等级：P1
状态：已处理（默认值经产品确认保留现状；降级策略已实现）
模块：代理引擎默认值
文件与函数：
  src/shared/constant/index.ts :: DEFAULT_PROXY_ENGINE_TYPE = 1 / DEFAULT_PROXY_ENGINE_VISIBLE = false
  src/renderer/src/views/cloudPhone/services/proxyService.ts :: createDefaultProxyForm / resolveProxyEngineType
  src/renderer/src/views/general/index.vue
触发条件：首次安装、旧配置缺失、或设置页未显式配置过代理引擎
实际行为：默认 engineType=1（增强模式）且代理引擎选择器默认隐藏；
  官方 2.2.5 的默认是 engineType=0 且选择器可见。
  好的一面是二开已经把它做成了可配置项（proxy.engine.visible / proxy.engine.defaultType），
  parseProxyEngineType 对空值和非法值都回落到 DEFAULT_PROXY_ENGINE_TYPE，行为一致。
期望行为：默认值来自明确的产品决策。
数据或安全影响：若某些 CBS / 镜像版本不支持增强模式，用户在选择器被隐藏的情况下无法降级，
  且当前**没有看到任何"当前镜像不支持增强模式"的提示或自动降级路径**。
修复建议：产品确认默认值；同时补一条降级策略——proxy_set 因引擎不支持失败时，
  提示用户或临时显示引擎选择器。
处理记录：
  1) 默认值决策：产品/用户已确认**保留现状**（engineType=1 增强模式、选择器默认隐藏），
     不改回官方 2.2.5 的 engineType=0 + 选择器可见。DEFAULT_PROXY_ENGINE_TYPE /
     DEFAULT_PROXY_ENGINE_VISIBLE 未做代码改动。
  2) 降级策略：代码库里没有找到 CBS 对"引擎不支持"返回的真实错误格式（没有任何现成的错误
     字符串样本），凭空写正则去匹配大概率匹配不上真实失败、等于没修，因此没有做"精确识别引擎
     不支持"的检测。改为采用用户确认过的**通用兜底**方案：不区分具体失败原因，只要代理引擎
     选择器当前是隐藏状态、且这次 proxy_set 相关操作失败了，就临时显示选择器并提示用户可以
     尝试切换引擎重试。
     - setProxy.vue：新增 revealEngineSelectorOnFailure()，在库代理分支和自定义代理分支的
       catch 里各调用一次。
     - batchProxy.vue：在 queue 的 'finish' 事件里，设置模式下只要 fail > 0 且选择器隐藏，
       就统一触发一次（不按每个失败设备重复提示）。
     - 三个语言包（zh-CN / zh-TW / en-US）新增 proxyEngineFallbackHint 提示文案。
测试证据：typecheck:web 通过；cloudPhone 目录下现有单测（69 条）全部通过。
  setProxy.vue / batchProxy.vue 没有 Vue 组件级测试基础设施（未引入 @vue/test-utils），
  该分支的行为依赖代码走查确认，未做自动化覆盖，仍建议合入前做一次真机验证
  （人为制造一次 proxy_set 失败，确认选择器会显示且只提示一次）。
```

### CR-005

```
编号：CR-005
等级：P1
状态：已处理
模块：代理设置交互
文件与函数：src/renderer/src/views/cloudPhone/modules/setProxy.vue :: handleSave（库代理分支）
触发条件：单台设置代理，且新代理的国家与设备当前区域不同
实际行为：二开把 autoRestartOnCountryChange 从 false 改为 true，
  并删除了官方的 ElMessageBox.confirm('countryChangedRestartConfirm') 确认弹窗，
  改为静默重启云机。
期望行为：属于官方既有交互契约，改动前应有产品决策。
数据或安全影响：用户在不知情的情况下云机被重启，若设备上有正在运行的任务会被打断。
  与 CR-001 叠加时，一次"换个代理"的操作最坏情况会重启两次。
修复建议：要么恢复确认弹窗，要么在设置页明确提示"切换国家将自动重启云机"。
  批量场景已有独立的 isRestart 开关，单台场景反而没有开关，两处语义不一致。
处理记录：
  与用户确认后选择"加一个显式开关"的方案（既不是恢复弹窗，也不是保持静默），让单台设置和
  批量设置的交互语义一致：
  - setProxy.vue 新增 autoRestartOnCountryChange 状态（默认 false，关闭），仅在库代理分支
    （proxyMode === 'select'）、且 IP 仿真已开启、且选中的代理有出口信息时显示，UI 复用
    ProxyFormFields 的 #ip-simulator-extra 插槽，样式和文案（batchProxyIsStart /
    batchProxyIsStartTip）都直接对齐 batchProxy.vue 里已有的"是否重启"开关，不再新造一套文案。
  - handleSave 调用 applyProxyToDeviceRobust 时把硬编码的 autoRestartOnCountryChange: true
    改成传这个开关的当前值；默认关闭意味着国家变化后不会再静默重启，用户需要提前主动打开开关
    才会自动重启，不再需要每次弹确认框。
  - 对话框关闭（handleClose）和切到自定义代理模式（mode-change）时都会把开关重置为 false，
    避免残留状态影响下一次设置。
  - 自定义代理分支（proxyMode === 'custom'）的重启行为本次未改动：它仍然是"IP 仿真开启就无
    条件重启"，这是既有设计，不在 CR-005 的范围内（CR-005 明确只提到库代理分支）。
测试证据：typecheck:web 通过；cloudPhone 目录下现有单测（69 条）全部通过。这是纯 UI 交互改动，
  项目未引入 @vue/test-utils，无法做组件级自动化测试，依赖代码走查确认，建议合入前做一次真机
  验证（选一个和当前区域不同国家的库代理，分别在开关关闭/打开两种状态下设置，确认关闭时不重启、
  打开时重启）。
```

### CR-006

```
编号：CR-006
等级：P2
状态：已修复
模块：数据库迁移
文件与函数：
  src/main/core/db/Schema.ts :: PROXIES_SCHEMA.foreignKeys
  src/main/core/db/SQLiteDB.ts :: syncAllTableSchemas / addColumn / migration 14
触发条件：从官方 v12/v13 或旧 Fix 数据库升级到 v14
实际行为：
  PROXIES_SCHEMA 新增了 FOREIGN KEY (groupId) REFERENCES groups(id)，
  且 SQLiteDB 第 117 行执行了 PRAGMA foreign_keys = ON。
  但 syncAllTableSchemas 只会 ALTER TABLE ... ADD COLUMN，**无法为已存在的表补外键**。
  结果：全新安装的库 proxies 有外键约束，升级上来的库没有。
期望行为：新装与升级两条路径的约束一致。
数据或安全影响：删除分组、写入非法 groupId 等场景在两类库上表现不同，
  线上问题难以复现，也让"迁移可重复执行"的验证失去意义。
修复建议：
  A) 在 migration 14 中对 proxies 做一次 table rebuild（新表 + INSERT SELECT + DROP + RENAME），
     统一补上外键；或
  B) 从 Schema 中去掉这条外键，完全依赖 ProxyManager.resolveProxyGroupId 的应用层校验
     （它已经在 addProxy / updateProxy / batchMove / moveAllToGroup 四个入口都做了 type='proxy' 校验）。
  个人倾向 B，改动小、不碰用户数据，且现有应用层校验已经够严。
其他（迁移本身做得不错，仅记录）：
  migration 14 由 ensureTablesExist + syncAllTableSchemas + ensureDefaultProxyGroup 组成，
  全部是 IF NOT EXISTS / count 检查，幂等性成立；
  GroupManager.deleteGroup 把"迁移代理"和"删除分组"放在同一个 dbInstance.transaction 中，
  符合清单 4.3 的要求。
修复记录：
  采用方案 B。确认了应用层校验的完整性：ProxyManager 里所有会写 proxies.groupId 的入口——
  addProxy、batchAddProxies（导入场景）、updateProxy（groupId 变化时）、batchMoveProxies、
  moveAllProxiesToGroup——全部会经过 resolveProxyGroupId，该方法会查 groups 表确认目标分组
  存在且 type === 'proxy'，不存在就抛错，因此去掉数据库外键不会让非法 groupId 有机可乘。
  从 Schema.ts 的 PROXIES_SCHEMA 里删掉了
  foreignKeys: ['FOREIGN KEY (groupId) REFERENCES groups(id)']，
  generateCreateTableSQL 对 schema.foreignKeys 本来就有 `|| []` 兜底，删掉这一行后
  CREATE TABLE 语句不再包含该外键，全新安装的库与升级库自此在这一点上行为一致。
  HOSTS_SCHEMA 也有相同写法的外键，但 hosts.groupId 从旧版本起就一直存在（不是像
  proxies.groupId 那样后来才用 ALTER TABLE 补上的字段），没有新装/升级不一致的证据，
  不在本次改动范围内。
测试证据：typecheck:node 通过；新增 src/main/core/db/__tests__/Schema.test.ts，
  直接断言 PROXIES_SCHEMA.foreignKeys 为空、且 generateCreateTableSQL(PROXIES_SCHEMA) 生成的
  建表语句里不再出现 FOREIGN KEY，这条测试不依赖真实 SQLite 原生模块。
  【后续更新，随 CR-012 一起补上】修 CR-012 时补上了 rebuild:node 脚本，用它把 better-sqlite3
  切到 Node ABI 后重新跑过一次 src/main/core/db/__tests__/SQLiteDB.proxyGroup.test.ts
  （真实建库，覆盖从 v8/v11/v13 升级到 v14 的场景），5 条全部通过，没有因为去掉外键声明
  产生新的迁移或建表异常，之前"建议合入前用 Node ABI 实际跑一次"这条待办已经完成。
```

### CR-007

```
编号：CR-007
等级：P2
状态：已修复
模块：代理检测历史
文件与函数：
  src/main/core/dao/ProxyTestHistoryDao.ts（全文仅 addHistory / getByProxyId）
  src/main/core/store/modules/ProxyManager.ts :: deleteProxy
触发条件：长期使用批量检测
实际行为：proxy_test_history 只有插入和查询，**没有任何 DELETE / 保留期 / 条数上限**。
  每次批量检测为每个代理插一条，1000 个代理每天测一次，一年就是 36 万行。
  删除代理时也不清理其历史，记录永久残留。
期望行为：清单 4.4 明确要求"历史记录有保留/清理策略，避免数据库无限增长"。
修复建议：
  按 proxyId 保留最近 N 条（例如 100），或按 checkTime 保留最近 90 天，
  在 ProxyBatchTestService.run 的 finally 里做一次清理；
  ProxyManager.deleteProxy 增加 DELETE FROM proxy_test_history WHERE proxyId = ?。
  绑定表 proxy_device_bindings 的保留是**有意为之的审计设计**（注释已说明），不在此列。
修复记录：
  按 proxyId 保留最近 N 条（选了这个方案，不是按 checkTime 保留天数——单个代理的行数上限
  比时间窗口更直接地限制了总行数增长）：
  - ProxyTestHistoryDao 新增 pruneHistory(keepPerProxy = 100)：用一条基于窗口函数
    ROW_NUMBER() OVER (PARTITION BY proxyId ORDER BY checkTime DESC, id DESC) 的 DELETE
    语句，每个 proxyId 只保留最近 100 条，其余整条删除；keepPerProxy 做了 [1, 500] 夹紧。
  - ProxyTestHistoryDao 新增 deleteByProxyId(proxyId)，返回删除行数。
  - ProxyBatchTestService.run 的 finally 里调用一次 pruneHistory()，包了 try/catch + 
    logger.warn，清理失败不会影响本次检测结果的返回。
  - ProxyManager.deleteProxy 把"删代理"和"删该代理的检测历史"放进同一个
    dbInstance.transaction，代理删除成功才清理历史，两者要么都成功要么都不生效。
  - proxy_device_bindings 未改动，按备注保持审计用途的永久保留。
测试证据：typecheck:node 通过。新增
  src/main/core/dao/__tests__/ProxyTestHistoryDao.test.ts，两条用例覆盖
  deleteByProxyId 只删目标 proxy 的记录、pruneHistory 按 proxyId 独立保留最近 N 条。
  这条测试当时和 CR-012 记录的原生模块 ABI 问题一样被跳过；本次尝试切到 Node ABI 时
  node-gyp 编译因为本机没有 Visual Studio C++ 工具链而失败，已用
  node scripts/rebuild-native.cjs 恢复回 Electron ABI，当时受此限制，pruneHistory
  用到的窗口函数 DELETE 语句没有在真实 SQLite 上跑过，只做了代码走查确认。
  【后续更新，随 CR-012 一起补上】修 CR-012 时发现 better-sqlite3 自带
  prebuild-install（会下载匹配当前 Node 版本的预编译产物，不需要本地编译），
  绕开对 Visual Studio 工具链的依赖后，rebuild:node 稳定成功；用它重新跑了这两条用例，
  真实通过（deleteByProxyId 和 pruneHistory 的窗口函数 DELETE 语句都在真实 SQLite 上
  验证过了），之前"合入前建议在有工具链的机器上补跑"这条待办已经完成。
```

### CR-008

```
编号：CR-008
等级：P2
状态：已修复
模块：批量代理检测
文件与函数：src/main/core/store/modules/ProxyBatchTestService.ts :: run
触发条件：启动批量检测后想中途停止
实际行为：服务有 running 互斥锁、MAX_CONCURRENCY=4 上限、finally 里 worker.destroy()，
  这几项都符合清单 4.4。但**没有取消接口**：
  proxy.handler.ts 只注册了 BATCH_CHECK_PROXY，没有对应的 cancel/stop 事件，
  关闭 ProxyBatchTestDialog 后任务仍在后台跑到结束，期间无法启动新任务。
期望行为：可取消，取消后释放 worker 并允许重新发起。
修复建议：引入 AbortController 或 cancelled 标志位，在 runWorker 的循环头检查；
  新增 PROXY_EVENTS.BATCH_CHECK_CANCEL；UI 关闭弹窗时提示"任务仍在后台运行"或直接取消。
修复记录：
  采用 cancelled 标志位方案（不是 AbortController）：只停止领取新代理，已经在检测中的代理
  跑完当次尝试即可，不需要真的中断进行中的网络请求，标志位更简单直接。
  - ProxyBatchTestService 新增 currentTaskId / cancelRequested 私有状态和 cancel(taskId)
    公开方法；taskId 必须和当前运行的任务一致才会真正生效，避免"取消请求"来自上一个已经结束
    的任务时误伤新任务。runWorker 的 while 循环条件加上 !this.cancelRequested。
  - 进度上报的 finished 字段改为 completed === proxies.length || this.cancelRequested，
    并在 Promise.all(...) 之后补发一次 notify()，保证取消发生在两次设备完成之间（没有触发
    循环体里的那次 notify）时，渲染进程也一定能收到 finished:true，不会卡在"运行中"。
    ProxyBatchCheckResult 新增可选的 cancelled 字段，返回给调用方。
  - PROXY_EVENTS.BATCH_CHECK_CANCEL 新增 IPC 事件，proxy.handler.ts 里转发给
    getBatchTestService().cancel(taskId)。
  - ProxyBatchTestDialog.vue：footer 按钮在 running 时显示"取消检测"（调用 BATCH_CHECK_CANCEL），
    结束后才显示"确定"；新增 close-on-press-escape="!running"，避免运行中被 ESC 悄悄关掉
    弹窗——这之前是真实存在的口子：弹窗原本只设了 show-close 和 close-on-click-modal，
    没有禁用 ESC，运行中按 ESC 会直接把可见状态设为 false（没有 @closed 清理逻辑），
    弹窗消失但后台任务照样在跑，且没有任何入口能再监控或取消它，是 CR-008 描述的问题
    在这个对话框里的具体触发方式。
测试证据：typecheck:web / typecheck:node 均通过。新增
  src/main/core/store/modules/__tests__/ProxyBatchTestService.test.ts（2 条用例），
  用模拟的 worker 验证：取消后不会再检测新代理、返回结果带 cancelled:true、最后一次进度
  带 finished:true、互斥锁会释放（取消后可以立即发起新一轮 run）；以及 taskId 不匹配或
  没有任务在跑时 cancel() 不生效。这条测试过程中发现一个之前凭直觉判断错的细节：
  由于 4 个 worker 是在同一个同步的 Promise.all(workers.map(...)) 阶段依次启动的，
  取消如果发生在第 3 个 worker 处理期间（同步执行到 await 之前），第 4 个 worker
  还没进入循环就会直接因为 cancelRequested 已经是 true 而不处理任何代理——最初我以为
  会是"当前这一批 4 个都测完"，实际跑测试后发现只有前 3 个会被检测，已经按实测结果
  改了断言和注释，不是凭猜测写的。
```

### CR-009

```
编号：CR-009
等级：P2
状态：已修复
模块：批量代理检测
文件与函数：src/main/core/store/modules/ProxyBatchTestService.ts :: runWorker
触发条件：historyDao.addHistory 或 proxyManager.updateProxy 抛异常（磁盘满、库锁、约束冲突）
实际行为：这两个调用在 runWorker 里没有 try/catch，异常会冒泡到 Promise.all，
  导致**整批检测中断**，已完成的进度不再上报，用户只看到一条通用错误。
期望行为：单条写入失败记日志、计入 failed、继续跑完剩余代理。
修复建议：给写库部分单独包一层 try/catch + logger.error。
修复记录：
  按建议把 proxyManager.updateProxy 和 historyDao.addHistory 这两个写库调用包进同一个
  try/catch：失败时用 logger.error 记下 proxyId 和原始异常，标记 persisted = false，
  这条代理无论检测本身是否成功都计入 failed（写不进去的检测结果对用户来说等同于失败，
  不应该算成功）；catch 块之后的 completed++/notify() 等收尾逻辑照常执行，循环继续处理
  下一个代理，不会让异常冒泡到 Promise.all 中断整批任务。
测试证据：typecheck:node 通过。在 ProxyBatchTestService.test.ts 里新增了
  "ProxyBatchTestService write failures (CR-009)" 一组共 2 条用例：分别让
  proxyManager.updateProxy 和 historyDao.addHistory 对同一批 3 个代理中的 1 个抛异常，
  断言批次仍然正常跑完（total:3），失败的那条计入 failed、其余两条仍然计入 success，
  logger.error 被调用且带上了出错的 proxyId，且没有抛出异常中断整个 run()。
```

### CR-010

```
编号：CR-010
等级：P2
状态：已修复
模块：批量代理设置
文件与函数：src/renderer/src/views/cloudPhone/modules/batchProxy.vue :: handleSubmit
触发条件：自定义模式下 customProxyForm.parsed 为空时进入第二段校验
实际行为：
  isProcessing.value = true 之后，custom 分支里有一段
    if (!customProxyForm.value.parsed) { ElMessage.warning(...); return }
  这个 return **不复位 isProcessing / isExecuted**，而它们的复位依赖队列完成回调，
  此时队列里一个任务都没有，弹窗会永久停在"执行中"状态，只能关掉重开。
  （前面已有同样的校验，理论上不可达，但属于确定性的状态泄漏。）
期望行为：任何早退路径都复位执行状态。
修复建议：改为 resetExecutionState() 后 return，或把 isProcessing=true 移到 enqueue 之后。
修复记录：
  采用方案一（改动最小）：在这个早退分支的 return 之前加一行 resetExecutionState() 调用，
  没有改动整个函数的结构（没有把 isProcessing=true 挪到 enqueue 之后——那样改动面更大，
  且要重新核对 queue.on('change') 等回调是否隐含依赖 isProcessing 已经为 true 的时序）。
  确认过这条分支在当前代码里确实理论上不可达（自定义模式下从第一次校验到这里全程同步、
  中间没有 await，不存在状态在两次检查之间变化的窗口），保留检查本身是防御性的：
  以后如果这段逻辑被重排或加了异步等待，这行 resetExecutionState() 能保证即便真的走到
  这条早退路径，弹窗也不会卡死在"执行中"。
测试证据：typecheck:web 通过。batchProxy.vue 没有 Vue 组件级测试基础设施
  （项目未引入 @vue/test-utils），这个状态泄漏场景本身也需要先人为制造出"理论上不可达"的
  条件才能复现，只做了代码走查确认，未做自动化覆盖。
```

### CR-011

```
编号：CR-011
等级：P2
状态：已修复
模块：开机代理恢复
文件与函数：src/renderer/src/views/cloudPhone/utils/startProxyRecovery.ts :: restoreProxyAfterDeviceStart
触发条件：云机开机后自动恢复代理
实际行为：恢复链路的 params 构造是正确的（buildProxySetParamsFromSnapshot 显式写死 isRestart=false，
  并且能还原出口 + 单个中转的完整链），但恢复成功后**不调用任何绑定接口**，
  绑定表要等到下一次 reconcileBindings 才会被校准。
期望行为：恢复成功后同步更新当前绑定。
修复建议：与 CR-003 一并处理，恢复成功后调用一次 bindDevices([出口, 中转])。
修复记录：
  这条在修 CR-003 的时候已经一并做掉了（审查建议里也明确写了"与 CR-003 一并处理"），
  这里只是补一条独立确认，避免被遗漏：
  - startProxyRecovery.ts 的 restoreProxyAfterDeviceStart 在 status: 'restored' 时把解析出的
    完整链（chain: LocalProxyChain，包含 exitProxy 和可选的 transferProxy）一并返回。
  - startProgress.vue 的 recoverStartedTask 在收到 status === 'restored' 后调用
    bindProxiesToDevice([chain.exitProxy.id, chain.transferProxy?.id], task.device)，
    只在真正下发成功（'restored'）时才绑定，proxy_not_found / proxy_ambiguous /
    config_unavailable / skipped 都不会触发绑定。
  - 确认过 bindProxiesToDevice 内部即使 IPC 绑定失败也只是 console.warn，不会 throw，
    不会让 recoverStartedTask 的 catch 把一次已经成功的代理恢复误判成失败任务；
    绑定本身失败时仍然可以靠下一次 reconcileBindings 校准，作为兜底。
测试证据：随 CR-003 一起验证——utils/__tests__/startProxyRecovery.test.ts 已更新为断言
  'restored' 结果携带 chain；startProgress.vue 同样没有 Vue 组件级测试基础设施，
  这一步的绑定调用依赖代码走查确认。
```

### CR-012

```
编号：CR-012
等级：P3
状态：已修复（且不属于 46e8f273）
模块：原生依赖构建
文件与函数：scripts/rebuild-native.cjs、package.json :: postinstall
触发条件：本地开发既要跑 Electron 又要跑 vitest
实际行为：工作区存在**未提交**改动：
    postinstall: "electron-builder install-app-deps && node scripts/rebuild-native.cjs"
  以及新文件 scripts/rebuild-native.cjs（把 better-sqlite3 重建为 Electron ABI）。
  这两处均**不在提交 46e8f273 内**，与清单第 11 节的提醒一致，审查结论不应把它们计入本次合并。
  就脚本本身而言：错误处理、退出码、耗时日志都齐全，质量可以；
  但它只提供了 Node ABI -> Electron ABI 一个方向，**没有配套的回切脚本**，
  跑 vitest 时凡是触碰 better-sqlite3 的用例（ProxyGroupManager / ProxyUsageManager /
  SQLiteDB.proxyGroup / ProxyDeviceBindingDao 等）会因 ABI 不匹配失败。
修复建议：补一个 rebuild:node 脚本（或在 vitest 配置里 mock 掉 better-sqlite3），
  并在 README / AGENTS.md 写清"跑测试前执行哪个、跑应用前执行哪个"。
  这批改动建议单独成一个提交，不要混进合并提交。
修复记录：
  选了"补 rebuild:node 脚本"，没有选"vitest 里 mock 掉 better-sqlite3"——SQLiteDB.proxyGroup /
  ProxyDeviceBindingDao 这些用例的价值就在于跑真实 SQLite（迁移、约束、SQL 语法），
  全局 mock 掉等于把这些测试变成假阳性，不划算。
  - package.json 新增 rebuild:electron（= 原来 postinstall 里那条）和 rebuild:node 两个脚本，
    postinstall 本身不变（仍然默认构建 Electron ABI，开发者装完依赖直接能跑 pnpm dev）；
    另外顺手补了一个项目里原本没有的 test 脚本（"vitest run"），README 里新写的用法要用到它。
  - scripts/rebuild-native.cjs 改成按 --target 参数区分两个方向，并且新增了一层备份/回滚：
    重建前把 build/Release 备份到 <module> 目录之外（不能放在 build/ 里面，node-gyp 编译前会把
    整个 build 目录删掉，备份放里面等于没备份——这是我在验证过程中先犯的一个错误，后来改掉了），
    重建失败时自动恢复，避免"目标机器缺工具链导致编译失败"时把应用和测试两头都搞坏。
  - rebuild:node 一开始按最直接的想法写成转手调用 `npm rebuild better-sqlite3`，
    实测发现被 `npm run rebuild:node` 这样嵌套调用时不稳定：直接跑 `node
    scripts/rebuild-native.cjs --target=node` 能成功，但套一层 npm 脚本后经常失败、
    落到 node-gyp 编译又因为本机没有 Visual Studio C++ 工具链而报错。查了 better-sqlite3
    自己 package.json 的 install 脚本，发现它是 "prebuild-install || node-gyp rebuild
    --release"——于是把 rebuild:node 改成直接解析并调用 prebuild-install / node-gyp 的 CLI，
    不再经过嵌套的 npm，之后 npm run rebuild:node 就稳定成功了（几百毫秒内下载到匹配当前
    Node 版本的预编译产物，不需要真的本地编译）。
  - README.md 新增"单元测试"小节和一条故障排除条目，AGENTS.md 新增"原生模块与测试"小节，
    写清 rebuild:node / rebuild:electron 何时用哪个。
测试证据：这是本次唯一一条做了完整真实端到端验证的修复——反复切换目标并实际跑了测试：
  1) npm run rebuild:node 成功后，SQLiteDB.proxyGroup.test.ts（5 条，原本因 ABI 不匹配被跳过）、
     ProxyDeviceBindingDao.test.ts（2 条，原本因 ABI 不匹配直接报错失败）、
     ProxyTestHistoryDao.test.ts（本次新增的 2 条）全部真实跑通，不再是跳过或失败。
  2) npm run rebuild:electron 成功后，上述用例恢复到"因 NODE_MODULE_VERSION 不匹配而失败/跳过"
     的状态，确认原生模块确实换回了 Electron ABI（应用可用的状态）。
  3) 人为制造一次 rebuild:node 失败（在旧版本脚本上，转手调用 npm rebuild 那次），确认失败后
     自动回滚生效——回滚后原生模块仍是 Electron ABI，没有变成"两头都不能用"的状态。
  4) typecheck:node / typecheck:web 均通过。收尾时确认原生模块最终停在 Electron ABI
     （应用可运行的状态），没有遗留在 Node ABI。
  按 CR-012 原文的备注，scripts/rebuild-native.cjs 和 package.json 的 postinstall/新增脚本
  仍然建议单独成一个提交，不要和这次 CR-001~CR-011 的代理/数据库修复混在一起提交。
```

### CR-013

```
编号：CR-013
等级：P3
状态：已修复
模块：批量代理检测
文件与函数：src/main/core/store/modules/ProxyBatchTestService.ts :: run
触发条件：worker 返回的 result 不带 attempts
实际行为：
    const attempts = result.attempts || (error.toLowerCase().includes('timeout') ? 6 : 1)
  用错误文本猜测尝试次数，写入 proxy_test_history.attempts。
  错误信息一旦本地化或改文案，统计就会失真；6 也是硬编码的魔法数字。
修复建议：让 worker 始终返回真实 attempts，取不到时写 NULL 而不是猜。
修复记录：
  查了 proxyCheckWorker.ts 的 handleCheck：worker 侧其实已经做到位了——不管是检测成功
  提前返回，还是重试耗尽后返回，'result' 消息里的 attempts 字段始终是真实值（review 的
  "让 worker 始终返回真实 attempts" 这半句其实已经满足）。会走到猜测分支的唯一场景是
  worker.check() 这个 Promise 本身被拒绝（ProxyCheckWorkerManager 里的超时 setTimeout、
  worker 'error'/'exit' 事件），这种情况下根本没有 'result' 消息、自然也没有 attempts。
  没有直接改成"取不到时写 NULL"，而是先看有没有更准的数据源：runWorker 在调用
  worker.check() 之前会先用 attempt:1 做一次 updateActiveProgress，之后每次重试 worker 都会
  推 'progress' 消息更新它，这些都记在 activeChecks 里、且要等这条代理处理完才会被删除。
  也就是说被拒绝时 activeChecks 里还留着这条代理"最后一次已知的真实尝试次数"，这比 NULL
  更有信息量，也完全不依赖错误文案。所以改成 result.attempts ?? activeChecks.get(proxy.id)
  ?.attempt ?? null——优先用 worker 返回的真实值，其次用进度上报里最后已知的真实值，
  两者都没有才写 null（不再编造任何默认数字，包括原来硬编码的 6）。
  ProxyTestHistory.attempts 类型同步改成 number | null；BaseDao.serialize 对 null 值的处理
  和对 undefined 的处理是分开的两条分支（null 会原样写入、undefined 才会被跳过走 schema
  default），确认过不会意外落回 schema 里 attempts 列的 defaultValue: 1。
  检查过 attempts 字段目前没有被渲染进程读取或展示，改成可空类型不会影响 UI。
测试证据：typecheck:node / typecheck:web 均通过。
  ProxyBatchTestService.test.ts 新增两条用例：worker.check() 在推送过两次 'progress'
  （attempt 2、3）之后被拒绝，断言落库的 attempts 是真实的 3，不是猜的；
  worker.check() 在还没来得及重试就被拒绝（只有最初的 attempt:1），断言落库的 attempts 是 1，
  不是旧代码里对"timeout"字样猜出来的 6——这条直接证明了修复前后行为的差异。
```

---

## 五、按清单逐节的核查结果

| 清单章节 | 结论 | 说明 |
| --- | --- | --- |
| 2 审查前准备 | 通过 | 基线三方一致；resources 零差异；未提交改动已识别并隔离（见 CR-012） |
| 3.P0 isRestart | 通过（已修复） | CR-001 |
| 3.P0 落库时机 | 通过（已修复） | CR-002 |
| 3.P1 中转绑定 | 通过（已修复） | CR-003 |
| 3.P1 引擎默认值 | 通过（已处理） | CR-004 |
| 4.1 请求模型与协议 | 基本通过 | plugin-opts 归一化、IPv6 方括号、日志脱敏均已处理并有单测 |
| 4.2 运行态设置/关闭/恢复 | 通过 | stop→set、等待 running/ROM、120s 超时、重试上限均已实现；CR-001 / CR-011 均已修复 |
| 4.3 代理分组 | 通过 | proxy_default 唯一、type 严格隔离、迁移与删除同事务、批量移动返回真实变更数、名称校验（非空 / ≤20 字符 / 同类型不重名） |
| 4.4 批量检测与绑定 | 通过 | 互斥锁、并发上限、worker 释放到位；CR-007 / CR-008 / CR-009 均已修复 |
| 5 云机管理与批量操作 | 未深入 | 官方 CreateCloud / Batch Execute 均保留，未做逐项验证 |
| 6 上传安装与媒体扫描 | 未深入 | batchMediaScan.ts 及其单测存在，未做逐项验证 |
| 7 数据库一致性 | 通过 | DB_VERSION=14 与建表一致、迁移幂等；CR-006 已修复 |
| 8 场景与 vmos_scripts | 通过（抽查） | safeSceneJoin 拒绝绝对路径 / `..` / 反斜杠 / NUL；isUnsafeZipEntry 拒绝符号链接（unixMode 0o120000）；zip bomb 防护（10000 条 / 1GB）；写文件用 flags:'wx' 拒绝覆盖；spawn 全部 shell:false + 参数数组 |
| 9 官方功能回归 | 通过 | 无删除/重命名；Workflow、AI Agent、Batch Execute、ImportProxySourceDialog 全部保留官方实现；aiAgent/automation 仅做 formatHostForUrl 的 IPv6 最小适配，符合 AGENTS.md 的最小改动原则 |
| 10 产品与数据隔离 | 通过 | productName `VMOS Edge Fix`；appId `com.vmos.edge.desktop.fix`；executableName `vmos-edge-fix`；版本 `2.2.5-fix-1`（合法 SemVer）；bootstrap.ts 作为 index.ts 的**第一条 import**，在业务模块前完成 userData 隔离；DesktopUpdateChecker 移除、CbsUpdateChecker 保留 |
| 11 构建与依赖 | 部分通过 | vmos_scripts 依赖未进 package.json ✓；asar 排除规则正确 ✓；缺口见 CR-012 |
| 12 测试矩阵 | **未执行** | 见下节 |

> 关于第 10 节"确认桌面端自动更新已禁用"：官方 2.2.5 源码中本就不存在 autoUpdater，
> 二开只是移除了 `DesktopUpdateChecker` 组件。这一项与其说是"禁用"，不如说是"移除入口"，
> 建议在清单里改写描述避免误导。

---

## 六、本次未执行的验证项

以下内容本次**没有做**，不能算通过，也不能算失败：

- `typecheck:node` / `typecheck:web` / ESLint
- 全量 Vitest，以及与官方 master 的失败基线对照
- `vmos_scripts` 的 156 个单元测试与场景构建
- Electron 生产构建、Windows 解包产物检查
- 全部数据库升级实测（新装 / 官方 2.2.5 库 / 旧 fix-master 库 / 升级中断）
- 全部真机矩阵（IPv4/IPv6/域名主机、库代理、自定义代理、模式互切、中转 + IP 仿真、批量部分失败与重试、Google 检测）

其中**数据库升级实测**和**一次带 IP 仿真的自定义代理真机验证**是优先级最高的两项，
因为 CR-002 和 CR-006 只能靠实测确认影响面。

---

## 七、合入判定

**暂不建议直接合入，但 CR-001~CR-013 全部已修复或处理完毕，代码层面已知风险清零；
不建议合入的原因是"合入前还需补"一节列出的实测工作本次仍未执行，不是还有代码缺陷。**

已完成：

1. ~~CR-001 修复~~ + 已补单测锁定最终 proxy_set 的 `extraData.isRestart === false`。
2. ~~CR-002 修复~~（已恢复官方的"先下发后落库"顺序；批量场景通过惰性 saveOnce 使全失败/取消场景天然不落库）。
3. ~~CR-003 修复~~（BIND_DEVICE 改为一次性传 proxyIds，出口 + 中转合并绑定；设置、批量设置、
   开机恢复三条链路都已补齐，ProxyUsageDialog 的统计不再需要免责声明）。
4. ~~CR-004 处理~~（默认值经产品确认保留现状；因无法获得 CBS"引擎不支持"的真实错误格式，
   降级策略采用通用兜底——proxy_set 相关操作失败且选择器隐藏时临时显示选择器并提示用户重试）。
5. ~~CR-005 处理~~（既不恢复官方确认弹窗也不保持静默，改为单台设置里加一个默认关闭的"是否
   重启"开关，和批量设置已有的开关语义、样式、文案对齐；自定义代理分支的重启行为不在本次范围内）。
6. ~~CR-006 修复~~（采用方案 B，去掉 PROXIES_SCHEMA 的 groupId 外键声明，完全依赖已确认覆盖
   全部写入口的应用层校验 ProxyManager.resolveProxyGroupId；新装库与升级库自此约束一致）。
7. ~~CR-007 修复~~（ProxyTestHistoryDao 新增 pruneHistory 按 proxyId 保留最近 100 条，
   ProxyBatchTestService.run 的 finally 里调用；ProxyManager.deleteProxy 同事务内清理该代理
   的检测历史）。
8. ~~CR-008 修复~~（ProxyBatchTestService 新增 cancel(taskId) + cancelRequested 标志位，
   新增 PROXY_EVENTS.BATCH_CHECK_CANCEL；ProxyBatchTestDialog.vue 运行中显示"取消检测"
   按钮并禁用 ESC 关闭——原本运行中按 ESC 会让弹窗消失但任务继续在后台跑且无法再取消，
   是 CR-008 描述问题的具体触发方式，这次一并堵上了）。
9. ~~CR-009 修复~~（updateProxy / addHistory 两个写库调用包进同一个 try/catch，失败记日志、
   计入 failed、不中断整批任务）。
10. ~~CR-010 修复~~（batchProxy.vue handleSubmit 里那条理论上不可达的早退分支补上
    resetExecutionState()，避免以后被重排/加异步后真的把弹窗卡在"执行中"）。
11. ~~CR-011 修复~~（在修 CR-003 时一并做了：开机恢复成功后调用 bindProxiesToDevice 绑定
    出口 + 中转，不用再等下一次 reconcileBindings 才校准）。
12. ~~CR-012 修复~~（补了 rebuild:node / rebuild:electron 两个脚本，重建前自动备份、失败自动
    回滚；发现 better-sqlite3 自带 prebuild-install，不需要本机装 Visual Studio 工具链也能
    切到 Node ABI；README / AGENTS.md 补了对应文档。这也是本次唯一做了完整端到端真实验证的
    修复：用它把 CR-006 / CR-007 之前"未在真实 SQLite 上跑过"的用例都补跑通过了，
    详见 CR-006 / CR-007 的测试证据）。
    **提醒：scripts/rebuild-native.cjs 和 package.json 里新增的 rebuild:electron /
    rebuild:node / test 脚本，按 CR-012 原文的备注，应该单独成一个提交，
    不要和这次 CR-001~CR-011 的代理/数据库修复混在一起提交。**
13. ~~CR-013 修复~~（result.attempts 拿不到时，改用 activeChecks 里最后一次进度上报记录的
    真实尝试次数，而不是用错误文案猜；两者都没有才写 null，去掉了硬编码的魔法数字 6）。

合入前还需补：

- 数据库升级至少覆盖官方 2.2.5 库和旧 fix-master 库两份真实备份。
- 真机验证至少覆盖一种库代理、一种自定义代理、一次批量部分失败。
- 发布说明列出保留的二开能力、未验证项和已接受风险。
