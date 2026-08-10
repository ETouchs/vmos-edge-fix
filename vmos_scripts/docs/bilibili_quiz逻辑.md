# B 站转正答题 RapidOCR 混合识别逻辑

## 1. 总体链路与代码分层

常规识别轮次只获取一次 VMOS PNG 截图；验证码模型返回后，提交点击前会额外截图一次，
确认页面摘要和布局没有变化。RapidOCR 负责页面分类、题目文字、选项坐标、答错反馈和
提前交卷；普通题使用文本模型，验证码才使用视觉模型，而且只发送本地裁剪后的小型候选
卡片组合图。

```text
VMOS PNG 截图
  -> RapidOCR
  -> quiz_intro / captcha / early_submit / question / promotion_success /
     nickname_dialog / quiz_complete / unknown
       ├─ quiz_intro: 英文欢迎弹窗按 Start OCR 框点击
       ├─ question: SQLite 题库 -> 未命中才调用文本模型
       ├─ captcha: 本地布局与颜色分割 -> 单次小图字形匹配
       ├─ early_submit: OCR 框内点击
       └─ unknown: 不点击
```

- `vmos_helper/`：VMOS Control API、截图和原始坐标点击。
- `common_helper/`：RapidOCR、PNG 校验、Base64 Data URL 和通用图片模型调用。
- `bilibili/quiz/helper/`：题目解析、SQLite 题库、验证码布局、提示词和工作流。
- `main.py`：解析四个标准参数、加载配置并初始化各封装。
- `test.py`：本地图只读验证和打点，不连接设备。

## 2. RapidOCR 页面识别

截图交给同一个 RapidOCR 实例。分类优先级固定为：

1. 同时存在“设置昵称/Set Nickname”和“确定/Confirm”：`nickname_dialog`；
2. 同时存在“晋级大成功/Promoted”“恭喜你成为哔哩哔哩正式用户/Welcome to
   bilibili Membership!”和“退出答题/Exit Quiz”，并且不存在“设置昵称/Unlock with
   Nickname”入口：`quiz_complete`；
3. 存在“晋级大成功/Promoted”：`promotion_success`；
4. OCR 行同时包含“下图”和“点击”，或匹配完整提示语：`captcha`；
5. 同时存在“bilibili Certification Quiz”和“Start”：`quiz_intro`；
6. 屏幕下半部分存在中文“提前交卷”：`early_submit`；
7. 存在“第 X/Y 题”或“Question X/Y”：`question`；
8. 以上均未命中：`unknown`。

验证码优先级最高，避免弹窗覆盖题目时仍点击后方选项。启动 B 站后的幂等判断也使用
这套 OCR 特征；已经处于答题流程就保留当前页面，否则才回到 `MainActivityV2`
执行导航。主页面 OCR 必须先确认“我的”或“Me”，个人页也必须确认对应认证入口；
英文入口显示可能被截断，因此确认 `Take the Certification Q...` 后使用受控文本正则
`Take\s+the\s+Certification\s+Q.*` 点击，未确认语言或入口时不盲点。

普通题以题号后的文本作为题目，优先寻找以问号结尾的题目末行；多行题目用空格连接，
避免英文换行处单词粘连。题目下方 OCR 行先过滤中英文得分、规则和固定说明文字，再把
垂直间距不超过典型文字高度 0.75 倍的连续行合并为同一个选项块。配置
`ocr.option_count` 不为空时对合并后的选项块计数，否则按行距自动截断，最多六项。

## 3. 题库键与 SQLite 数据

题目和每个选项分别执行：

```text
Unicode NFKC -> 英文 casefold -> 只保留 isalnum 字符
```

因此中英文标点、空白和全半角差异被删除，中文、英文字母和数字保留。归一化后空文本
或重复选项会产生歧义，禁止建立题库索引。

稳定键是以下紧凑 JSON 的 SHA-256：

```json
{"question":"归一化题目","options":["排序后的归一化选项"]}
```

选项顺序变化仍命中同一题。数据库保存原始题目和选项用于审查，但答案查找使用归一化
答案文本，再映射到当前 OCR 选项索引，不复用历史索引。

SQLite 默认位于 `config.yaml` 同级的 `quiz_bank.sqlite3`。相对路径以配置文件目录
为基准，绝对路径直接使用。数据库启用 WAL、事务和 busy timeout，多个 VMOS 进程
共享同一文件。主要状态：

- `provisional`：设备点击成功，但尚未看到页面跳转；
- `confirmed`：随后识别到新题、验证码或提前交卷页，确认该答案有效；
- `known_wrong_json`：已经收到“别气馁”反馈的归一化答案集合。

只允许 `confirmed` 命中并跳过模型。完整键未命中时，会查询归一化题干完全相同的
已确认记录；只有历史答案能唯一映射到当前选项，且所有可映射记录指向同一答案时，
才按 `normalized_question` 二级命中。这样可以容忍某个非答案选项的 OCR 文本变化，
但不会对题干做可能反转题意的模糊匹配。题库创建、锁或读取失败时记录 WARNING，
本进程停用题库并继续调用文本模型，不中止任务。

## 4. 普通题决策和纠错

新题执行：

1. 构造稳定键并读取题库已知错误答案；
2. 查询已确认答案，能唯一映射到当前选项时直接使用；
3. 未命中时把题目和未排除选项发送给 `answer_model`；
4. 严格校验 `answerIndex`、`confidence` 和 `reason`；
5. 达到阈值后在 OCR 选项框内生成随机点；
6. 设备点击成功后写入 `provisional`。

后续截图仍是同一道题时：

- 没有明确答错反馈：可能正在提交或翻页，只等待，不重复调用和点击；
- 中文出现“别气馁”，或英文选项区域恰好有一个选项命中高饱和红色文字/叉号：把刚才
  答案加入错误集合，清除错误缓存，不再调用模型，按上次
  索引之后的原顺序选择下一个未尝试项，并写入新的 `provisional`；
- 所有选项都被排除：停止自动选择并等待页面变化。

英文红色反馈使用 HSV 红色区间和像素面积双门槛；没有命中、命中不足或多个选项同时
命中时都不推断错误答案。颜色检测只读取当前截图，不调用视觉模型。

识别到另一道题、验证码或提前交卷时，将上一 `provisional` 更新为 `confirmed`。
进程在确认前退出时，数据库保留暂存记录，但下次不会把它作为题库命中使用。

### 4.1 提前交卷、晋级成功与昵称设置

中文提前交卷不是进程结束条件。点击后继续截图，识别到“晋级大成功”时进入
`promotion_success`，在成功文字存在的前提下取位置最低的“设置昵称”OCR 框并点击。
英文版没有提前交卷入口，答满 18 题后直接识别 `Promoted`，再点击
`Unlock with Nickname`。

昵称弹窗由“设置昵称/Set Nickname”和“确定/Confirm”共同确认，避免把成功页底部按钮
误判为弹窗。中文“输入昵称”兼容 RapidOCR 可能输出的繁体“輸入昵称”；英文空输入框
没有占位文字，因此使用标题、说明文案和 Cancel/Confirm 的当轮 OCR 坐标推导输入框
中心。输入后必须在新截图中识别到完整的本次生成昵称，才能使用最新 Confirm 坐标提交。

昵称复用 `answer_model` 的 OpenAI 兼容文本接口，每个进程只成功生成一次。不同任务
进程之间不共享 `generated_nickname`；原实现发生重名，是因为每个进程发送的 system
和 user 消息完全相同，`temperature=0.8` 不能保证请求结果唯一，模型高概率答案或
服务端缓存都可能返回同一昵称。当前每次请求通过 `secrets.token_hex()` 生成独立创意
标识并放入 user 消息，打散请求内容；标识只影响选词，禁止出现在昵称中。

模型返回单字段 JSON `{"nickname":"..."}`，本地按字符类型再次硬校验：中文汉字必须
为 3～5 个、英文字母必须为 3～5 个，且至少包含 1 个数字，只允许汉字、英文字母和数字，
不接受空格或标点。因此不含数字的 `光影剧Lens` 会被拒绝。流程依次执行：

```text
点击输入框 -> 等待输入焦点 -> POST /input/text
  -> 等待页面布局稳定 -> 重新截图和 OCR
  -> 按最新截图中的确定按钮框点击
```

输入框聚焦后键盘可能弹出，也可能不弹出；代码不假设固定布局，不保存样本图坐标，也
不会沿用输入前截图中的确定按钮坐标。输入和确定分属两个截图轮次，每次点击只使用当轮
RapidOCR 返回的原始截图坐标。

确定点击后若最新截图已经命中完整中英文完成页，直接确定提交成功，不再调用昵称错误
判断模型；否则模型按中英文错误语义判断重名、格式或敏感词错误。提交成功后设置
`nickname_confirm_clicked`，后续轮次禁止重复输入或重复确认。只有完整命中中英文对应的
晋级、正式会员和退出三项特征，且昵称入口已经消失，才分类为 `quiz_complete`，按当轮
OCR 框点击“退出答题/Exit Quiz”，接口成功后以退出码 `0` 正常结束。结束特征不完整时
只记录 OCR 摘要并等待，避免单个通用文案造成误结束。

## 5. 验证码本地检测

RapidOCR 只负责确认验证码页面并提供提示行、确认文字等锚点，不使用其候选汉字文本
做最终匹配。

本地 OpenCV 流程：

1. 使用低饱和高亮度掩膜找到包含提示行的大型白色弹窗；
2. 在提示行和确认按钮之间查找面积最大的非白色矩形，得到验证码图片；
3. 在图片下方通过轮廓检测确认按钮；
4. 在弹窗左下操作区检测刷新图标，尺寸不合法则禁止刷新；
5. 按弹窗相对位置裁剪提示语右侧的灰色目标字条；
6. 过滤目标条顶部/底部边线和提示语冒号等小墨迹，按水平墨迹跨度估算 1～4 个
   目标字形；数量或间距不满足质量门槛时拒绝自动点击；
7. 联合校验目标条、候选图、确认按钮和刷新按钮均位于弹窗内，且按钮左右位置、
   垂直层级和相互重叠关系合法；
8. 在候选图内计算彩色像素相对中值背景的局部颜色残差；
9. 对残差积分图执行峰值搜索和非极大值抑制，保留 3～8 个候选区域；
10. 候选按屏幕位置编号为 `C1、C2……`，同时保存原图框、掩膜锚点和得分。

所有位置均从当前截图和弹窗相对布局计算，不写死 1080×2520 的点击坐标。

## 6. 验证码模型输入与协议

程序在内存中生成一张组合 PNG：

- 顶部 `TARGET`：灰色目标字条；
- 下方：每个候选区域的独立放大卡片及 `C1、C2……` 标签。

只有这张小图被 Base64 编码为 `data:image/png;base64,...`。不发送整屏、不落盘、
不要求公网 URL；正式日志不打印 Base64。

模型只比较字形，不转录目标字，也不返回坐标：

```json
{
  "schema_version": 1,
  "confidence": 0.95,
  "matches": [
    {"order": 0, "candidate_id": "C4", "confidence": 0.97},
    {"order": 1, "candidate_id": "C1", "confidence": 0.96}
  ],
  "reason": "按目标字形从左到右匹配"
}
```

本地严格检查字段、连续 `order`、候选 ID 存在且不重复、整体置信度、逐项置信度，
并强制 `matches` 数量与本地检测的目标字数量完全一致。通过后不会立即点击，而是重新
截图、OCR 和检测布局；只有最新组合图 SHA-256 与模型请求前一致时，才使用最新布局
坐标按 `order` 点击候选字并点击确认。组合图 SHA-256 同时用于复用同一验证码的模型
结果。

候选点击和确认接口全部成功只表示点击序列已发送，工作流会保存
`pending_captcha_digest`，不会立即认定 B 站业务成功：

- 下一轮进入题目、提前交卷、晋级或完成等稳定页面，才确认验证码业务成功；
- 下一轮仍是同一 digest，说明业务未通过，将该 digest 加入拒绝集合并刷新；
- 已拒绝的 digest 即使刷新接口返回成功后仍留屏，也只会继续刷新，不会再次提交；
- 仍在验证码页但 digest 已变化时，正常处理新挑战，不把旧点击序列记为成功。

布局检测、模型结构或置信度任一失败时不点击候选。只有刷新按钮也通过轮廓校验时才
刷新。布局、模型、提交失败和已拒绝挑战刷新共同受最多五次处理尝试约束；无法安全
定位刷新或达到上限后等待人工，不降级到整屏视觉模型。

## 7. 配置、dry-run 与日志

配置版本 4 的主要分组：

- `ocr`：RapidOCR 阈值和选项数量；
- `answer_model`：OpenAI 兼容文本模型；
- `captcha_model`：DashScope Workspace 视觉模型及整体/逐项阈值；
- `question_bank.path`：共享 SQLite 文件；
- `navigation`、`click`、`execution`、`logging`：导航和运行行为。

所有可恢复分支只使用
`execution.retry_interval_range` 这一套随机等待区间。普通题的答案点击接口成功返回
后，先按 `click.page_transition_delay_ms` 做固定的毫秒级页面跳转缓冲，再开始随机
等待；随机等待结束后才执行下一轮截图和 RapidOCR。固定缓冲默认 500 毫秒，用于避免
在 Android 页面尚未响应点击时过早截图，不属于第二套重试区间。

两组模型的 `api_key` 为空时读取 `DASHSCOPE_API_KEY`。验证码
`base_url` 使用相应地域 Workspace 的 `/api/v1` 地址。

`execution.dry_run: true` 仍执行截图、OCR、题库只读查询和必要模型调用，但不会：

- 点击答案、验证码、刷新、确认、提前交卷或昵称控件；
- 向昵称输入框写入文本；
- 新增、确认或纠正题库记录。

应用日志统一写入 stdout。INFO 记录页面类型、题库/模型决策源、点击计划、验证码
候选和结束原因；DEBUG 记录 OCR 行、归一化键、提示词、模型原始响应、usage 和区域
映射；API Key 与 Base64 正文始终不输出。

## 8. 本地图打点测试

先把本地 `config.yaml` 升级为配置版本 4，然后执行：

```bash
export BILIBILI_QUIZ_TEST_IMAGE="/absolute/path/input.png"
export BILIBILI_QUIZ_TEST_CONFIG="/absolute/path/config.yaml"
# 可选；默认在输入图同目录生成 *.bilibili-quiz-clicks.png
export BILIBILI_QUIZ_TEST_OUTPUT="/absolute/path/output-clicks.png"

python3 -m unittest \
  bilibili.quiz.test.LocalImageModelValidationTest.test_given_image_and_render_click_points \
  -v
```

测试不连接 VMOS、不执行点击、不修改正式题库。普通题只读查询正式题库，未命中时
调用文本模型；验证码调用一次小图视觉模型。输出包括：

- 原截图打点图：题目选项，或验证码弹窗、目标条、候选 `C*` 框、确认/刷新框以及
  最终计划点击顺序；
- `*.model-input.png`：验证码实际发送给模型的组合图；
- stdout JSON：页面类型、决策来源、置信度、候选 ID 顺序和像素点击点。

未设置 `BILIBILI_QUIZ_TEST_IMAGE` 时 unittest 安全跳过，不调用模型、不产生费用。

## 9. 题库资源 Hook

`scene.yaml` 把 `question_bank` 声明为“题库”资源，支持查看、导入和导出。客户端只
根据声明生成菜单并调用 `main.py` 同目录固定名称的 `resource_hook.py`。

Hook 使用 `--config` 读取用户当前 `question_bank.path`，所有 SQLite 细节都留在
Python 场景内：

- 查看以只读方式分页查询；
- 导出使用 SQLite backup API，确保包含 WAL 中的最新提交；
- 导入先检查 SQLite 完整性和题库表结构，再原子替换；
- stdout 只返回标准 `success/data/error` JSON，供客户端通用表格展示。
