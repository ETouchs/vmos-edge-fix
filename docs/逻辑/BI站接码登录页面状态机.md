# BI站接码登录页面状态机

## 目标

登录脚本不假设首次启动步骤按顺序出现。按包名恢复应用后，每一轮都重新识别当前页面，
只执行该状态允许的动作；动作完成后再次分类确认。只有无法归入登录链路的页面才回到
`MainActivityV2`，然后直接重新判断登录入口或国家选择组件。

## 页面状态

| 状态 | 主要证据 | 迁移动作 |
| --- | --- | --- |
| `language_prompt` | `Match app language` 节点 | 点击 `Enable` |
| `privacy_prompt` | `Welcome to` 或用户协议节点 | 点击接受 |
| `translation_prompt` | `Auto-Translation` 节点 | 点击 `Start` |
| `birthday_prompt` | `your birthday` 节点 | 选择合法随机生日并继续 |
| `login_entry` | `avatar_layout` 登录入口 | 点击登录入口 |
| `phone_login` | 国家选择组件或手机号输入框 | 打开国家列表并选择运行参数指定国家 |
| `country_list` | 国家列表组件 | 直接从当前列表继续查找，不重复打开 |
| `captcha` | OCR 命中点选或滑块提示 | 启动恢复阶段先返回；本次号码提交后由验证码循环处理 |
| `sms_code` | 验证码输入框或重发控件 | 没有本次激活上下文时返回手机号页 |
| `logged_in` | 已进入主 Activity、无登录入口且命中稳定页面 OCR | 结束，不取号 |
| `unknown` | 上述证据均未命中 | 首次只回到主 Activity；再次未知则安全失败 |

## 流转

```mermaid
stateDiagram-v2
    [*] --> 恢复应用
    恢复应用 --> 页面分类
    页面分类 --> 首启弹窗: 语言、协议、翻译、生日
    首启弹窗 --> 页面分类: 动作后重新确认
    页面分类 --> 国家列表: 已打开选择列表
    国家列表 --> 手机号页: 选择指定国家
    页面分类 --> 登录入口: 发现登录按钮
    登录入口 --> 页面分类: 点击后重新确认
    页面分类 --> 手机号页: 发现国家组件或手机号框
    手机号页 --> 获取号码: 国家选择完成
    获取号码 --> 读取页面区号: country_code_text（例如 +66）
    读取页面区号 --> 截取本地号码: phoneNumber 必须以页面区号开头
    截取本地号码 --> 提交手机号
    页面分类 --> 旧登录进度: 验证码或短信页且无本次激活上下文
    旧登录进度 --> 页面分类: 返回键恢复
    页面分类 --> 未知页面: 无已知证据
    未知页面 --> 主Activity: 仅允许一次
    主Activity --> 页面分类: 不执行额外页面点击
    页面分类 --> 已登录: 主导航后无登录入口且命中稳定页面
    已登录 --> [*]
```

## 安全边界

- 国家列表、验证码覆盖层优先于底层手机号节点，避免对被遮挡控件误判和误点。
- 普通页面出现“首页/我的”不能直接证明已登录；必须先进入已知 `MainActivityV2`，
  并确认没有登录入口或国家组件。
- 验证码或短信页若没有本次运行创建的 Grizzly 激活对象，不会继续轮询或提交旧号码，
  而是有限次数返回手机号页。
- 未知页面只允许一次主 Activity 回退；回退后仍未知时停止任务，不进行猜测性点击。
- 每个状态动作后都重新识别页面，接口返回 `code == 200` 不等同于业务状态迁移完成。
- Grizzly 的 `countryCode` 是接码服务的国家 ID，不是国际电话区号。手机号提交前只从
  B 站当前页面 `tv.danmaku.bili:id/country_code_text` 节点读取区号；只有
  `phoneNumber` 与该区号严格一致时才去掉前缀并输入，节点缺失或前缀不一致均停止。
- 点选验证码截图命中公共 `CAPTCHA_TEXT_MAP["failure"]` 中任一失败语义别名时，
  说明仍是上一轮点击后的失败页。该截图不会进入候选检测或视觉模型，也不会继续
  点击；脚本按 `navigation.page_delay`（模板默认 2 秒）等待后重新截图，直到失败
  文案消失。新增语言只需扩展语义别名，不修改登录工作流。

## 短信验证码提交与激活清理诊断（2026-08-10）

### 当前实际流转

2026-08-10 08:34 的真机日志证明了以下链路：

```text
已出现短信倒计时
-> setStatus=1
-> getStatus 返回 STATUS_OK，取得 6 位验证码
-> set_text(code) 成功
-> 等待 1 秒
-> 强制点击 tv_submit，节点已消失并返回 404
-> 抛出“短信验证码登录按钮点击失败”
-> ActivationLease.__exit__ 对任何未 finish 的异常统一执行 setStatus=8
-> Grizzly 拒绝该状态更新并返回 BAD_ACTION
-> 进入“换号前页面确认”
```

因此取消激活的直接依据不是 B 站已明确返回登录失败，而是 `tv_submit` 点击时节点
未找到所产生的本地 `RuntimeError`。验证码输入后登录控件很快全部消失，反而是页面已经自动
提交或开始跳转的证据；当前逻辑把这个时序竞态误判成号码失败。

最后的“收到停止信号，已请求取消当前激活”是 `main.py` 的固定文案。该时刻工作流已经退出
`ActivationLease` 并在换号前导航中，日志中也没有第二次 `setStatus=8`，所以这条停止文案并不
能证明实际又发起了取消请求。

### `avatar_layout` 重复轮询的原因

第一个号码抛异常后，外层在取第二个号码前调用 `_reach_phone_login()`，它想确认两种结果：

1. 已经登录，则直接结束，不再取号。
2. 已回到手机号页，则才允许取第二个号。

当前页面分类器在稳定首页 OCR 标记之前查询 `avatar_layout`，一旦命中就无条件归类为
`login_entry`。首次命中后 `login_entry_seen=True`，后续还会关闭当轮 `logged_in` 分类。所以每轮都会
点击 `avatar_layout`、等待 2 秒、截图并再分类，最多 20 轮。日志中的 `action_success=True`
只证明 VMOS 派发了点击，不能证明页面已进入手机号页。

根本问题是 `avatar_layout` 不能单独区分“未登录的登录入口”和“登录后的用户头像”，但当前状态机
把它当成了排他证据，且没有对连续命中同一页增加无进展上限。

### 已实施的短信提交修复

1. 短信码 `set_text` 后至少等待 2 秒，再读取当前短信控件证据，并使用
   `node_wait_timeout` 重新查找、点击 `tv_submit`。不复用验证码输入前的节点或坐标。
2. 等待完成后始终发起一次 `tv_submit` 点击，并允许节点动作接口按 `node_wait_timeout`
   等待控件。若点击请求最终未命中、但重新读取发现短信控件均已消失，视为页面正在自动
   提交或迁移，继续执行登录结果确认，不再用瞬时 404 判定号码失败。
3. 若点击未执行且短信控件仍存在，错误会携带 `submit/code/get_code` 节点数量；此时才作为
   明确的提交失败退出当前激活租约。
4. 激活完成和取消均记录 `action=finish|cancel`、状态值和业务原因。异常退出仍由租约尽力
   `setStatus=8`，但日志会明确是哪一个异常触发；无激活时的停止日志不再宣称请求了取消。

### 已实施的短信登录结果判定

短信验证码登录按钮提交后不再用 `avatar_layout` 或连续截图判断结果，固定执行以下链路：

1. 点击 `tv_submit` 后等待 2 秒，调用 `GET /activity/top_activity`。
2. 若不是 `tv.danmaku.bili.MainActivityV2`，再重试 2 次；每次重试前等待 2 秒，
   总计最多读取 3 次顶层 Activity。
3. 三次内进入 `MainActivityV2` 后，通过 `/accessibility/node` 点击文本严格匹配
   `Me` 或 `我的` 的底部标签，再等待 2 秒。
4. 再读取一次顶层 Activity：
   - 若仍是 `MainActivityV2`，通过 `/accessibility/node` 查询
     `resource_id=tv.danmaku.bili:id/fragment_login_container`。找到节点表示仍显示
     登录容器，判定登录失败；找不到节点判定登录成功。
   - 若是 `tv.danmaku.bili.fullscreen.FullscreenLoginActivity`，判定登录失败。
   - 若是其他 Activity，未命中上述两项失败条件，按当前业务规则判定登录成功。
5. 如果前三次始终没有进入 `MainActivityV2`，无法安全点击 `Me/我的`：最终停在
   `FullscreenLoginActivity` 时记录明确登录失败；其他 Activity 记录未进入主页面并
   同样不确认成功。

该链路只查询顶层 Activity 和节点接口，不调用 `/accessibility/dump`，不依赖 OCR，
也不会因登录前后都存在 `avatar_layout` 而持续轮询截图。`_reach_phone_login()` 的启动恢复
分类仍保留原有 `avatar_layout` 逻辑；它不再参与本次短信提交后的成功判定。
