# BI站接码登录完整链路与计费安全状态机

## 目标与边界

入口为 `vmos_scripts/bilibili/login/main.py`。场景负责在一台 VMOS Android 设备上完成：

1. 校验配置、设备参数和运行面板选择的 Grizzly 国家；
2. 恢复 B 站当前任务栈，处理首次启动页面并进入手机号登录页；
3. 在用户明确配置的单号最高价格内获取 Grizzly B 站服务（`zs`）号码；
4. 选择国家、输入本地号码、处理点选或滑块验证码；
5. 有限发送、轮询和提交短信验证码；
6. 以 Activity 和“我的”页节点的正向证据确认登录；
7. 按明确的 Grizzly 响应完成或取消激活。

安全目标是：不根据 HTTP 请求已返回就猜测业务成功；不重复点击结果不确定的发码按钮；
不在已收到验证码或取消未确认时自动换号；所有循环和外部请求都有上限。

## 组件与调用关系

| 层级 | 文件 | 职责 |
| --- | --- | --- |
| 场景入口 | `bilibili/login/main.py` | 四个标准参数、日志、运行参数、依赖初始化和退出码 |
| 配置 | `bilibili/login/helper/config.py` | 严格字段、类型、有限数字、等待和重试上限 |
| 运行参数 | `bilibili/login/helper/runtime.py` | 从 `VMOS_SCENE_RUNTIME_PARAMETERS` 读取国家代码 |
| 登录状态机 | `bilibili/login/helper/workflow.py` | 页面分类、动作后确认、计费风险和登录结果 |
| 接码客户端 | `bilibili/login/helper/sms.py` | Grizzly 协议、价格上限、状态精确校验和激活租约 |
| App 公共层 | `bilibili/helper/app.py` | 按包名恢复 App、必要时进入 `MainActivityV2` |
| VMOS 公共层 | `vmos_helper/control_api.py` | Activity、无障碍节点、输入、点击、滑动、截图和权限接口 |

VMOS 路径和字段以 `vmos_scripts/docs/api/vmos-control-api.txt` 为准。Grizzly 使用
`https://api.grizzlysms.com/stubs/handler_api.php` 的 `getNumber`、`getStatus` 和
`setStatus` 协议。状态值依据 Grizzly 的[当前 API 文档](https://api.grizzlysms.com/docs/client)
和[详细协议说明](https://grizzlysms.com/docs-old)；运行时的最终事实仍是本次 HTTP 响应体，
不是文档示例或本地推测。

## 总流程

```mermaid
flowchart TD
    A["加载严格配置与运行国家"] --> B{"dry_run?"}
    B -->|"是"| C["仅截图和 OCR；不启动、不取号、不点击"]
    B -->|"否"| D["授权通知权限并按包名恢复 B 站"]
    D --> E["有限页面状态机进入手机号页"]
    E --> F{"已确认登录?"}
    F -->|"是"| Z["成功结束，不取号"]
    F -->|"否"| G["getNumber: service=zs + country + maxPrice"]
    G --> H["创建 ActivationLease"]
    H --> I["读取页面国际区号并输入本地号码"]
    I --> J["验证码有限处理并确认短信页"]
    J --> K["发送前检查倒计时"]
    K -->|"已有倒计时"| M["setStatus=1 / ACCESS_READY"]
    K -->|"无倒计时"| L["最多点击一次并做两次只读确认"]
    L --> M
    M --> N["在单号码总时限内轮询 getStatus"]
    N -->|"WAIT_CODE"| N
    N -->|"WAIT_RESEND 且尚有预算"| O["setStatus=3 后同号重发一次"]
    O --> N
    N -->|"WAIT_RETRY"| P["记录可能计费；继续等待但禁止超时换号"]
    P --> N
    N -->|"STATUS_OK"| Q["先记录完成意图并 setStatus=6"]
    Q --> R["提交短信码并确认登录"]
    R -->|"确认成功"| Z
    R -->|"失败或未知"| S["停止；禁止自动换号"]
    N -->|"无计费证据且等待用尽"| T["setStatus=8"]
    T -->|"精确 ACCESS_CANCEL"| U{"还有换号预算?"}
    U -->|"是"| E
    U -->|"否"| V["失败结束"]
    T -->|"其他响应或请求不确定"| W["停止；禁止自动换号"]
```

## 页面恢复状态机

脚本按包名恢复任务栈，每轮重新截图、OCR 和查询节点，不假设首次启动页面固定按顺序出现。

| 状态 | 主要证据 | 唯一允许动作 |
| --- | --- | --- |
| `language_prompt` | `Match app language` | 点击 `Enable` 后重查 |
| `privacy_prompt` | `Welcome to` 或用户协议 | 点击接受后重查 |
| `translation_prompt` | `Auto-Translation` | 点击 `Start` 后重查 |
| `birthday_prompt` | `your birthday` | 选择合法随机生日后重查 |
| `login_entry` | `avatar_layout` | 点击登录入口后重查 |
| `phone_login` | 国家组件或手机号框 | 选择指定国家并确认弹窗关闭 |
| `country_list` | 国家列表 | 从当前列表继续查找，不重复打开 |
| `captcha` | OCR 命中点选或滑块提示 | 无本次激活时按返回键恢复 |
| `sms_code` | 验证码输入框或重发控件 | 无本次激活时按返回键恢复 |
| `logged_in` | 已知主导航后的稳定页面证据 | 直接结束，不取号 |
| `unknown` | 无已知证据 | 仅一次回到 `MainActivityV2`；仍未知则停止 |

国家列表和验证码覆盖层优先于底层手机号控件。生日节点优先于可能同时残留的欢迎/隐私
节点。旧验证码或短信页最多返回 3 次；页面迁移总计最多 20 次。

## 取号与价格保护

`sms.max_price` 是用户明确授权的单号最高价格，使用 Grizzly 账户结算币种。取号请求把它
作为 `maxPrice` 与 `service=zs`、国家代码一起交给服务端，价格超过上限时由服务端原子拒绝，
避免“先取到高价号再由本地发现”的竞态。模板默认值为 `1`，用户应按账户币种和实际报价
调整。

取号成功只记录激活 ID 和手机号尾四位，不记录 API Key 或完整手机号。`getNumber` 请求
超时后无法可靠知道服务端是否已经分配号码，因此本次运行直接停止，不在同一进程内盲目
重复取号。

## 发码去重

进入短信页后先同时读取：

- `get_code` 无障碍节点文本；
- 当前截图 OCR 文本。

只有明确命中带秒数的中英文倒计时才认为已经发送，例如 `Resend verification code (57s)`、
`重新发送验证码（58秒）`、`重新获取验证码 57s`。已经存在倒计时则不点击。

未命中时，发码按钮最多点击一次。无论节点动作返回 `true`、`false` 还是请求异常，之后都
只做两次只读确认，绝不再次点击。两次仍未确认时抛出计费风险错误：租约尽力取消当前激活，
但本次运行停止，不自动换号。

## Grizzly 状态与精确响应

`setStatus` 请求与唯一允许的成功响应如下：

| 请求状态 | 业务语义 | 必须精确等于的响应 |
| --- | --- | --- |
| `1` | 已向该号码发送短信，准备接收 | `ACCESS_READY` |
| `3` | 同一号码等待下一条短信 | `ACCESS_RETRY_GET` |
| `6` | 完成激活 | `ACCESS_ACTIVATION` |
| `8` | 取消激活 | `ACCESS_CANCEL` |

不能把四种 `ACCESS_*` 响应混用。例如请求状态 8 却收到 `ACCESS_READY`，不能据此认定取消
成功。`getStatus` 返回的 `STATUS_CANCEL` 是“查询到已取消”，与主动取消请求成功返回的
`ACCESS_CANCEL` 不是同一个值。

## 两分钟总等待与同号重发

默认配置为：

- `poll_interval: 1`；
- `poll_attempts: 131`；
- `activation_timeout: 130`；
- `verification_round_limit: 2`。

`activation_timeout` 是进入接码轮询后的单号码总硬时限，包含 Grizzly 请求耗时、轮询间隔和
同号重发后的继续等待。它不会因进入第二发码轮次而重置，因此默认不会出现“两轮各等
130 秒、实际约 4 分钟”的情况。

首次状态查询立即执行，后续每次按 `poll_interval` 等待；默认 131 次保证在最坏的零请求
耗时下仍能覆盖完整 130 秒。配置加载时要求查询次数和间隔共同覆盖总硬时限，且总硬时限
不得短于 120 秒，避免在 Grizzly 允许取消前提前结束。

普通 `STATUS_WAIT_CODE`、轮询次数用尽或硬超时都不会自动重发。只有 Grizzly 明确返回
`STATUS_WAIT_RESEND`，并且尚有第二轮预算时，才依次执行 `setStatus=3` 和一次 B 站同号
重发。之后重复出现 `STATUS_WAIT_RESEND` 只记录并继续只读等待，不再点击。

单次 `getStatus` 的 HTTP 超时会收紧为“配置请求超时”和“总时限剩余秒数”的较小值。
临时网络异常消耗一次轮询并按间隔继续；到达总时限后停止，不开启新的计时轮次。

## 计费证据与激活终结

### 未收到码

`STATUS_WAIT_CODE` 等待用尽且从未出现任何验证码证据时，退出租约并请求状态 8。只有
`setStatus(status=8)` 的实际响应精确为 `ACCESS_CANCEL`，租约才标记为已关闭，外层才允许
按 `number_retry_limit` 取得下一个号码。

取消请求超时、返回其他成功文案、格式错误或服务错误时，租约保持“取消未确认”。外层抛出
计费风险错误并停止，避免同时存在两个可能有效的激活。

### 已出现验证码证据

以下两种状态都视为可能已经计费：

- `STATUS_OK:<code>`：已收到最终短信码；
- `STATUS_WAIT_RETRY:<lastcode>`：已经出现需修正的历史码。

`STATUS_OK` 出现后先把租约记录为不可逆的完成意图，再请求状态 6。即使完成请求响应超时，
也继续使用已经取得的验证码，并且租约退出时绝不再发送相反的状态 8。码不是 B 站允许的
4～8 位数字时也停止且禁止换号，不能因为本地格式校验失败就把可能已计费号码当作未使用。

`STATUS_WAIT_RETRY` 后继续在原总时限内等最终码；若最终仍无可用码，停止并禁止自动换号。
在它之后出现查询错误、`STATUS_CANCEL` 或未知状态，也仍保留“可能计费”结论，不会降级成
普通未收码失败。

验证码提交或登录结果确认失败时同样停止，不会自动购买第二个可能收费的号码。这样每次
运行不会在已出现计费证据后继续扩大支出。

## 登录结果确认

短信码写入后至少等待 2 秒，再重新定位 `tv_submit`。若点击未命中但短信控件已经全部消失，
按页面已自动提交或正在迁移处理；若控件仍在，判定提交失败。

登录成功必须满足正向链路：

1. 最多 3 次确认包名为 `tv.danmaku.bili` 且 Activity 为 `MainActivityV2`；
2. 点击或确认 `Me/我的` 标签已选中；
3. 等待后再次确认仍处于 B 站 `MainActivityV2`；
4. 再确认 `Me/我的` 的 `selected=true`；
5. `fragment_login_container` 不存在。

`FullscreenLoginActivity`、登录容器存在、标签未选中、非 B 站包或其他未知 Activity 都不能
按“未发现失败条件”猜成成功。由于此时已经收到验证码，结果未知只会停止，不会换号。

## 循环和超时边界

| 循环/动作 | 上限 |
| --- | --- |
| 页面状态迁移 | 固定 20 次 |
| 旧验证码/短信页返回恢复 | 固定 3 次 |
| 国家列表滚动 | 配置 1～500，默认 200 |
| 国家节点点击 | 固定 3 次 |
| 国家弹窗关闭确认 | 固定 3 次 |
| 图形验证码处理 | 配置 1～20，默认 5 |
| 发码后只读确认 | 固定 2 次，每次 2 秒 |
| 短信状态查询 | 配置 1～600，默认 131；需与间隔覆盖总时限 |
| 单号码接码总时限 | 配置 120～600 秒，默认 130 秒 |
| 同号重发 | 最多 1 次，且必须由 `STATUS_WAIT_RESEND` 触发 |
| 自动换号 | 配置 0～3 次，默认 1 次；取消必须精确确认 |
| 登录后 Activity 检查 | 固定 3 次 |

所有 YAML 浮点数必须是有限值，拒绝 `NaN` 和无穷大；标准参数 `--request-timeout` 同样拒绝
非有限值。Grizzly、VMOS 和视觉模型请求都配置了单次超时，因此不存在无界 `while`、无间隔
轮询或因轮次切换重置总时限的路径。

## 日志定位契约

INFO/WARNING/ERROR 日志覆盖：

- 国家、服务、单价上限、号码序号和总号码预算；
- 激活 ID、手机号尾四位和当前业务阶段；
- 页面分类证据、动作请求结果和动作后业务确认；
- 发码前倒计时证据、点击次数、两次只读确认结果；
- 每次 Grizzly 状态变更的请求状态、期望响应和实际响应；
- 接码轮询序号、总次数、剩余秒数、发码轮次和状态类别；
- 完成、取消、换号、禁止换号及最终停止原因；
- 登录 Activity、包名、`Me/我的` 选中状态和登录容器节点数量。

DEBUG 可以记录 OCR/节点审查证据，但不记录 API Key、Base64 图片、完整手机号或验证码正文。
`STATUS_OK:<code>` 和 `STATUS_WAIT_RETRY:<lastcode>` 在日志中只显示状态类别、码长度或
`<redacted>`。

## 无法由本地回归证明的事项

自动化测试使用 fake/mock 验证状态迁移，不会调用真实 Grizzly、DashScope 或 VMOS，也不会
产生真实费用。仍需按风险递进做一次真机联调：先 `execution.dry_run: true`，再使用明确的
低 `sms.max_price` 运行单设备，核对真实 Grizzly 返回是否与上述 `ACCESS_*` 契约一致。

进程被 `SIGTERM` 或 `SIGINT` 中断时会进入租约清理；`SIGKILL`、宿主机断电或进程崩溃在
任何语言中都无法保证执行清理。遇到这类中断，应根据日志中的 `activation_id` 到 Grizzly
激活记录确认状态后再重新运行，不能立即盲目启动第二次取号。
