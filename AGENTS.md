# VMOS Scripts 项目协作规则

## 项目定位

本仓库用于编写通过 VMOS Edge 辅助操作 Android 应用的 Python 脚本。脚本应以
“可直接运行的任务入口 + 可复用的公共封装”为核心，避免把一次性验证代码长期
留在仓库中。

## 目录职责

- `docs/api/`：VMOS 官方接口参考。调用接口前必须先查阅对应文档，不凭印象猜测
  路径、参数或响应字段。
- `vmos_helper/`：所有 VMOS 接口封装，包括基础地址构造、HTTP 请求、响应校验、
  截图、输入、应用启动和无障碍操作。业务目录不得直接调用 VMOS HTTP 接口。
- `common_helper/`：与 VMOS 业务场景和具体 App 都无关、可跨任务复用的公共能力，
  例如图片解析、OCR 基础封装、通用数据处理。
- `<app>/helper/`：同一个 App 下多个任务都能复用的公共封装。例如
  `bilibili/helper/` 只放 B 站包名、App 启动和跨任务通用操作，不能放某个任务的
  页面或业务逻辑。
- `<app>/<task>/helper/`：仅服务于单个任务的内部封装。例如转正答题的题目解析、
  答题模型和验证码处理放在 `bilibili/quiz/helper/`。
- `<app>/<task>/main.py`：具体任务的唯一可执行入口，只负责编排参数、公共封装和
  运行流程。一个任务目录只保留一个入口文件，固定命名为 `main.py`。
- `<app>/<task>/config.yaml`：具体任务的全部运行配置。入口固定读取同目录 YAML，
  不使用命令行参数覆盖配置。

## 强制分层规则

1. 新增或修改 VMOS 接口调用时，先核对 `docs/api/`；调用实现统一放到
   `vmos_helper/`，不得在 `main.py` 或 App 业务 helper 中重复使用 `urllib`、
   `requests` 等直接请求 VMOS。
2. 多个 App 都能复用的逻辑放 `common_helper/`；多个 B 站任务都能复用的逻辑才放
   `bilibili/helper/`；只属于答题等单个任务的逻辑必须放在对应任务自己的
   `helper/`。不能仅因为代码与 B 站有关就放进 `bilibili/helper/`。
3. 任务入口不得堆积可复用实现。出现设备调用、OCR、页面解析、模型响应校验等独立
   职责时，应按复用范围下沉到 `vmos_helper/`、`common_helper/`、App 公共
   `helper/` 或任务内部 `helper/`。
4. 不为同一任务增加第二个可执行 Python 或 Shell 入口。调试开关写入任务 YAML，
   调试实现放到不可独立执行的 helper，不增加临时命令行参数。
5. 包目录保留 `__init__.py`，公共对象通过它显式导出；文件名和函数名使用
   `snake_case`。
6. 任务不得使用 `argparse`、`sys.argv` 或其他命令行参数方案。设备、导航、OCR、
   模型、点击、执行方式和日志等参数必须完整写入任务目录的 `config.yaml`。
7. YAML 的加载、环境变量占位符展开、字段类型和取值范围校验放在任务内部
   `helper/config.py`；`main.py` 只读取经过校验的配置对象。配置中允许使用
   `${ENV_NAME}` 引用环境变量。
8. 等待区间使用 `"最小秒数,最大秒数"` 格式。答题任务首次立即识别；答案点击
   成功且任务仍需继续时使用 `ocr.interval_range`，验证码、识别失败、页面未翻题、
   dry-run、低置信度或接口异常后使用 `execution.retry_interval_range`。等待必须
   放在具体条件分支之后并记录触发原因，不得在循环开头统一休眠，也不得无间隔重试。
9. 启动 App 时优先使用只传包名的 `POST /activity/start`，需要明确跳转特定
   Activity 时才使用 `/activity/start_activity`。可能恢复已有页面的任务必须先
   判断目标页面状态，再决定是否点击导航入口，不能用固定 Activity 或无条件导航
   打断正在进行的业务页面。

## 注释与可审查性

- 新增或修改的模块、公共类和公共函数必须有清晰的中文 docstring，说明用途、关键
  输入输出以及重要限制。
- 接口路径来源、坐标换算、OCR 筛选、容错回退、去重、置信度阈值和安全跳过等不容易
  从代码本身直接看懂的逻辑，必须写明“为什么这样处理”。
- 任务入口的主流程应按阶段添加简洁注释，让审查者能快速定位配置校验、初始化、页面
  导航、截图识别、模型决策和设备操作。
- 注释必须与实现同步更新，不保留过期描述；不得添加只复述变量名或逐行翻译代码的
  无效注释。
- `config.yaml` 中每个配置项都必须有可独立理解的中文注释，写清用途、单位、有效
  范围、特殊值（例如 `null`、`0`）及其实际行为；随机种子、跳过开关、停止条件等
  非直观配置还必须说明会影响哪些流程，不能只写分组标题让使用者再查代码。
- 对照 `docs/api/` 实现接口时，在封装模块或方法附近注明文档来源或接口语义，方便
  后续审查接口升级影响。

## 日志要求

- 主流程和 helper 的关键分支必须记录日志，至少覆盖：任务启动与配置、页面
  导航、条件触发、接口动作、识别摘要、模型决策、点击目标、主动跳过原因、重试、
  结束原因和处理数量。
- 条件分支日志要说明“触发了什么条件”和“因此执行或跳过了什么”，不能只写
  “失败”“异常”等无法定位上下文的信息。
- 捕获异常时必须记录当前阶段、主要业务对象和原始异常信息；设备接口异常还应尽量
  包含路径、状态码、`msg`、`request_id`。
- `INFO` 用于正常关键流程，`WARNING` 用于可恢复且本轮被跳过的情况，`ERROR` 用于
  当前任务或关键动作失败，`DEBUG` 用于接口路径、选择器回退、OCR 行数等审查细节。
- `DEBUG` 可以按个人审查需要输出完整请求参数和上下文，不做强制脱敏。大段截图/OCR
  明细优先放 `DEBUG`；`INFO` 保留摘要，避免持续运行时刷屏。
- 日志文案使用中文，携带必要的设备、题目或坐标上下文，但避免无意义重复；修改条件
  或异常处理时必须同步更新对应日志。

## 配置与安全

- API Key、Token、密码等配置优先通过环境变量或本地未跟踪配置提供，不得硬编码
  到仓库文件。日志是否输出完整上下文按个人审查需要决定，不做强制脱敏。
- 设备 ID、主机地址、模型和账号相关配置统一写入任务 YAML；需要从运行环境注入的
  值使用 `${ENV_NAME}` 占位符。
- VMOS 局域网请求不得继承系统 HTTP/HTTPS 代理。
- 自动点击前必须校验识别结果、坐标边界和必要的置信度；识别失败时记录原因并跳过，
  不盲点。
- 页面导航必须按目标状态实现幂等判断。例如底部标签节点已经
  `selected=true` 时，应记录“目标状态已满足”并跳过重复点击，不能因为 VMOS
  返回 `action_performed=false` 而误报节点不存在或中断任务。
- 答题等可恢复页面在启动 App 后必须先识别稳定页面特征；已处于题目或验证码页面时
  直接进入处理循环，并记录命中的判断特征，不得重复点击 App 内导航入口。
- 验证码等高风险页面默认只识别和记录，不自动操作，除非任务明确实现并验证了对应
  流程。

## 接口封装要求

- VMOS Control API 的通用响应必须校验顶层为 JSON 对象且 `code == 200`；错误信息
  应包含接口路径、状态码、`msg` 和 `request_id`（若存在）。
- `/accessibility/node` 的文档字段是 `action_performed`，但实际 VMOS 版本还可能
  使用 `action_success` 表示动作结果；封装必须兼容两者，并在 DEBUG/成功日志中
  同时记录字段值和 `request_id`。只有其中一个明确为 `true` 才能判定动作成功，
  不得仅根据节点非空推定点击成功。
- 路径和字段名以 `docs/api/vmos-control-api.txt` 为准。当前项目用到的主要接口：
  `POST /activity/start`、`POST /activity/start_activity`、
  `POST /accessibility/node`、
  `POST /input/click`、`GET /screenshot/format`。
- 云机外调用地址固定由 `vmos_helper` 根据 `device_host` 和 `device_id` 按文档格式
  `http://{主机IP}:18182/android_api/v2/{云机ID}` 构造；任务 YAML 不提供完整
  VMOS `base_url` 覆盖项，避免绕过统一格式化和校验。
- 业务代码只调用语义化方法，例如 `start_activity()`、`click_text()`、
  `screenshot_png()`，不自行拼请求体。

## 依赖与运行

- Python 版本要求 3.10 及以上。
- 第三方依赖统一记录在根目录 `requirements.txt`；整理已验证可用的旧脚本时必须
  保留已有最低版本约束，新增依赖也应声明经过验证的最低版本，避免新环境安装到不兼容
  版本。
- 运行任务前先编辑对应的 `config.yaml`，再从仓库根目录直接执行
  `python3 bilibili/quiz/main.py`，不附加命令行参数。
- 导入第三方重型或可选依赖时，尽量延迟到实际使用位置，并在缺失时给出明确安装
  提示。

## 修改后的验证

至少执行：

```bash
python3 -m compileall -q bilibili common_helper vmos_helper
DASHSCOPE_API_KEY=config-check python3 -c "from pathlib import Path; from bilibili.quiz.helper import load_config; load_config(Path('bilibili/quiz/config.yaml'))"
```

涉及真实设备或模型调用时，应先在 YAML 中设置 `execution.dry_run: true`、
`execution.once: true`，并按需设置 `navigation.skip: true` 做安全验证。若受设备、
网络、私服、API Key 或本地依赖限制而无法验证，必须如实说明，不得声称已通过。

一次性测试脚本、截图、OCR 输出、日志和调试数据在验证后必须删除；只有与业务强相关
的长期回归测试才可以保留。交付前检查 `git status --short`，确认没有 IDE 元数据、
缓存或临时产物。
