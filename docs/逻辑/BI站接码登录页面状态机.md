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
    K -->|"无倒计时"| L["点击一次并重跑完整发码后状态机"]
    L --> M
    M --> N["当前轮独立轮询 getStatus 60 秒"]
    N -->|"WAIT_CODE / WAIT_RESEND / WAIT_RETRY"| N
    N -->|"STATUS_OK"| Q["先记录完成意图并 setStatus=6"]
    Q --> R["提交短信码并确认登录"]
    R -->|"确认成功"| Z
    R -->|"失败或未知"| S["停止；禁止自动换号"]
    N -->|"本轮等待用尽"| T["每秒检查 resend，最多 5 次"]
    T -->|"没有 resend"| W["人工接管，停止全部自动操作"]
    T -->|"存在 resend"| U["依次 setStatus=-1、8"]
    U -->|"任一 ACCESS_CANCEL"| V{"还有换号预算?"}
    V -->|"是"| E
    V -->|"否"| X["号码预算耗尽"]
    U -->|"均为 EARLY_CANCEL_DENIED 且未到第 5 轮"| O["setStatus=3 / ACCESS_RETRY_GET"]
    U -->|"结果不确定，或第 5 轮仍拒绝"| W
    O --> P["点击一次 resend，等待 2 秒"]
    P --> AA["重跑点选/滑块/失败/Loading 状态机"]
    AA --> AB["每 2 秒重跑完整页面识别并检查倒计时，最多 5 次"]
    AB -->|"确认倒计时"| N
    AB -->|"约 10 秒仍未确认"| W
```

## 页面恢复状态机

脚本按包名恢复任务栈，每轮重新截图、OCR 和查询节点，不假设首次启动页面固定按顺序出现。

| 状态 | 主要证据 | 唯一允许动作 |
| --- | --- | --- |
| `language_prompt` | `Match app language` | 点击 `Enable` 后重查 |
| `privacy_prompt` | `privacy_info` 节点 | 点击 `agree` 后确认弹窗关闭 |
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

### 隐私弹窗的点击确认

隐私页的英文说明正文也可能包含 `Accept`，因此仅用文本正则
`.*Accept.*` 查找动作目标时，会同时命中不可点击的说明节点和真正的接受按钮。
VMOS 返回 `action_success=true` 只能证明节点动作请求被处理，不能代替弹窗已关闭的
业务确认。状态迁移使用 `tv.danmaku.bili:id/privacy_info` 识别隐私页，
使用唯一且可点击的 `tv.danmaku.bili:id/agree` 执行接受动作，并在动作后
重新查询隐私标记；标记仍存在时立即报告“隐私弹窗未关闭”，不再循环点击。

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
等待 `navigation.page_delay`（默认 2 秒），重新截图、OCR 和查询节点，并重跑与首次发码相同
的完整页面状态机：点选验证码执行识别、点击和确认，滑块验证码重新识别并滑动，失败反馈、
Loading 或未知过渡态每 2 秒重新截图识别。验证码覆盖层的证据优先于底层残留的
`GET_CODE/CODE_INPUT` 节点，不能因底层节点仍在而提前结束验证码处理。

重新回到短信页后，每 2 秒确认一次、最多 5 次；每次都先重新截图并执行完整页面识别，
因此倒计时等待期间延迟出现的点选或滑块验证码仍会被处理。倒计时可延迟到第 3～5 次出现；
确认前不重复点击 resend，也不启动下一轮短信计时。点击后的截图、OCR、模型或页面确认
出现异常时，以及约 10 秒（5 次）仍未出现倒计时时，均判定发送确认失败并直接报错；当前
租约进入 `manual` 人工接管状态，请用户自行确认页面和短信状态，退出清理不会继续取消、
重发或换号。该规则同时适用于首次 `Get Code` 和后续 resend。

## Grizzly 状态与精确响应

`setStatus` 请求与唯一允许的成功响应如下：

| 请求状态 | 业务语义 | 必须精确等于的响应 |
| --- | --- | --- |
| `-1` | 取消激活（第一种协议状态） | `ACCESS_CANCEL` |
| `1` | 已向该号码发送短信，准备接收 | `ACCESS_READY` |
| `3` | 同一号码等待下一条短信 | `ACCESS_RETRY_GET` |
| `6` | 完成激活 | `ACCESS_ACTIVATION` |
| `8` | 取消激活 | `ACCESS_CANCEL` |

不能把不同 `ACCESS_*` 响应混用。例如请求状态 8 却收到 `ACCESS_READY`，不能据此认定取消
成功。`getStatus` 返回的 `STATUS_CANCEL` 是“查询到已取消”，与主动取消请求成功返回的
`ACCESS_CANCEL` 不是同一个值。

## 五轮独立等待与同号重发

默认配置为：

- `poll_interval: 1`；
- `round_timeout: 60`；
- `verification_round_limit: 5`；
- `number_retry_limit: 1`，即总计最多使用 2 个号码。

每个号码最多 5 轮，每轮都有独立的 `round_timeout`。首次发码或同号重发只有在页面倒计时
确认成功后，才开始该轮 60 秒计时；点击、验证码处理及倒计时延迟确认不会侵占下一轮的
接码时间。旧配置 `sms.poll_attempts` 和 `sms.activation_timeout` 已删除。

首次状态查询立即执行，后续每次按 `poll_interval` 等待，直到本轮真实单调时钟达到
`round_timeout`。单次 `getStatus` HTTP 超时会收紧为请求超时和本轮剩余秒数的较小值；临时
网络错误留在当前轮继续。`STATUS_WAIT_CODE`、`STATUS_WAIT_RESEND` 和
`STATUS_WAIT_RETRY:<lastcode>` 都只代表继续等待，不决定重发时机。

每轮等待结束后，每 1 秒只读检查一次可点击的 resend，最多 5 次。仍没有 resend 时直接
人工接管，不做取消。发现 resend 后固定执行双取消决策；只有明确允许同号继续时，才调用
`setStatus=3`，并且必须精确取得 `ACCESS_RETRY_GET` 后点击一次 resend。

第 5 轮仍无码也会做最后一次双取消；若取消仍被明确拒绝，则不再 resend，转人工。

## 计费证据与激活终结

### 未收到码

轮末发现 resend 后，固定按 `-1`、`8` 的顺序调用两次 `setStatus`，即使第一次已经成功也
仍执行第二次。每次尝试结构化记录请求状态、期望响应、原始响应、是否确定及是否成功，再
合并为以下三种决策：

- 任意一次精确返回 `ACCESS_CANCEL`：整体取消成功，租约关闭，可按换号预算取新号码；
- 两次都明确返回 `EARLY_CANCEL_DENIED`：可证明激活仍有效；未到第 5 轮时允许同号重发；
- 出现超时、断网、空响应、`NO_ACTIVATION`、未知响应或其他混合结果，且没有任何成功：
  状态不确定，转人工。

租约有 `open`、`closed`、`manual` 三态。`manual` 表示用户接管，退出清理禁止再次取消、
重发或取号；这与“请求失败后再尽力清理”的普通异常路径不同。

### 已出现验证码证据

只有 `STATUS_OK:<code>` 是本轮收到最终短信码。其他三个等待状态统一继续轮询，不再用其
推断计费或决定是否重发。

`STATUS_OK` 出现后先把租约记录为不可逆的完成意图，再请求状态 6。即使完成请求响应超时，
也继续使用已经取得的验证码，并且租约退出时绝不再发送相反的状态 8。码不是 B 站允许的
4～8 位数字时也停止且禁止换号，不能因为本地格式校验失败就把可能已计费号码当作未使用。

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
| 发码后只读确认 | 固定 5 次，每次 2 秒 |
| resend 可用检查 | 固定 5 次，每次 1 秒 |
| 每轮接码时限 | 配置 60～600 秒，默认 60 秒 |
| 单号码发码轮数 | 配置 1～5，默认 5 轮 |
| 同号重发 | 最多 4 次；必须双取消明确拒绝且 status=3 确认成功 |
| 自动换号 | 配置 0～3 次，默认 1 次；取消必须精确确认 |
| 登录后 Activity 检查 | 固定 3 次 |

所有 YAML 浮点数必须是有限值，拒绝 `NaN` 和无穷大；标准参数 `--request-timeout` 同样拒绝
非有限值。Grizzly、VMOS 和视觉模型请求都配置了单次超时，因此不存在无界 `while`、无间隔
轮询路径。

## 日志定位契约

INFO/WARNING/ERROR 日志覆盖：

- 国家、服务、单价上限、号码序号和总号码预算；
- 激活 ID、手机号尾四位和当前业务阶段；
- 页面分类证据、动作请求结果和动作后业务确认；
- 发码前倒计时证据、单次点击、完整验证码重跑和 5 次只读确认结果；
- 每次 Grizzly 状态变更的请求状态、期望响应、原始响应和确定性；
- 接码轮次、轮内查询序号、剩余秒数和脱敏状态类别；
- 双取消合并决策、同号重发、换号、人工接管及最终停止原因；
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
