# B 站转正答题等待与答案来源日志

> 全流程状态、dry-run 安全门和本轮可靠性整改见
> [B站转正答题完整流程与可靠性审查](./B站转正答题完整流程与可靠性审查.md)。

## 1. 点击后的等待起点

普通题首次处理的顺序是：

```text
截图 -> RapidOCR -> 题库查询或模型请求 -> 记录题目决策
     -> 调用设备点击接口
     -> 点击接口成功返回
     -> 按 click.page_transition_delay_ms 等待页面开始跳转
     -> 按 execution.retry_interval_range 随机等待
     -> 开始下一轮截图和 RapidOCR
```

因此，固定毫秒缓冲从设备点击接口成功返回后开始；缓冲结束后才开始计算唯一的随机
等待区间。随机等待结束后才开始下一轮截图和 OCR，不会从上一轮截图开始倒计时。

下一轮截图和 OCR 完成后，如果题目文字仍与 `pending` 中的上一题相同，并且 OCR
没有识别到答错反馈，则不会重复点击，而是继续使用同一个
`execution.retry_interval_range` 等待：

```text
点击接口返回
  -> click.page_transition_delay_ms
  -> execution.retry_interval_range
  -> 截图耗时 + OCR 耗时
  -> 同题且无答错反馈
  -> execution.retry_interval_range
  -> 再次截图
```

所以页面未及时翻题时，用户感受到的首轮总等待约为：

```text
固定页面跳转缓冲 + 随机等待 + 截图/OCR耗时
+ 页面未翻题后的同一随机等待
```

两种等待都会在真正调用 `sleep` 之前输出：

- `等待页面跳转 ... delay_ms=...` 对应固定页面跳转缓冲；
- `trigger=页面跳转缓冲结束，等待下一轮截图` 对应唯一随机区间；
- `trigger=页面仍是上一题，等待反馈` 对应
  `execution.retry_interval_range`；
- `wait_seconds` 是该次实际随机出的休眠秒数；
- `range` 只是配置的随机区间。

## 2. 这段重复页日志是否再次查题库或请求模型

不会。普通题先判断当前题目是否与 `pending` 中已点击的题目相同：

- 同题且有明确答错反馈：标记上一答案错误，跳过模型，按原始选项顺序尝试下一个；
- 同题且没有答错反馈：记录“页面仍是上一题”，直接进入重试等待；
- 已进入下一题：确认上一答案后，才为新题执行题库优先、模型兜底流程。

因此，当日志已经出现：

```text
页面仍是上一题且没有答错反馈，跳过重复点击
```

这一轮既没有重新查询题库，也没有请求大模型。答案来源应查看该题第一次点击前的日志。

## 3. 答案来源日志与级别

| 场景 | 日志特征 | 级别 |
| --- | --- | --- |
| 题库完整键命中 | `题库命中已确认答案 ... match_type=exact_key` | `INFO` |
| 题干二级命中 | `题库命中已确认答案 ... match_type=normalized_question` | `INFO` |
| 题库没有可复用正确答案 | `题库正确答案查询完成：result=miss reason=...` | `INFO` |
| 历史错项诊断 | `题库历史错项查询完成 ... advisory_only=true` | `INFO` |
| 模型候选构造 | `模型候选构造完成 ... recognized_option_count=... model_option_count=...` | `INFO` |
| 开始请求文本模型 | `请求答题模型` | `INFO` |
| 模型响应校验通过 | `答题模型响应校验通过` | `INFO` |
| 最终决策来自题库 | `题目决策完成 ... source=question_bank` | `INFO` |
| 最终决策来自模型 | `题目决策完成 ... source=answer_model` | `INFO` |
| 答错后直接尝试下一项 | `题目决策完成 ... source=wrong_feedback` | `INFO` |
| 模型提示词和原始响应 | `答题模型提示词`、`答题模型原始响应` | `DEBUG` |

即使日志级别为 `INFO`，也能通过题库的 `match_type`、未命中原因和最终的 `source`
字段区分完整键命中、题干二级命中与模型兜底。模型提示词、原始响应等大段审查信息
仍只在 `DEBUG` 输出。

## 4. 代码位置

- 主循环截图与 OCR：`vmos_scripts/bilibili/quiz/helper/workflow.py`
  的 `QuizWorkflow.run()`；
- 同题去重、题库优先和模型兜底：同文件的
  `QuizWorkflow._handle_question()`；
- 随机等待实现：`vmos_scripts/bilibili/quiz/helper/timing.py`；
- 文本模型请求日志：`vmos_scripts/bilibili/quiz/helper/answer_model.py`；
- 题库命中/未命中日志：
  `vmos_scripts/bilibili/quiz/helper/question_bank.py`；
- 日志等级配置：`vmos_scripts/bilibili/quiz/main.py` 的
  `configure_logging()` 和实际运行配置中的 `logging.level`。

## 5. 提前交卷后的晋级与昵称链路

提前交卷点击成功后不能立即结束，因为还需要处理晋级结果和昵称：

```text
early_submit
  -> 点击提前交卷
  -> promotion_success（RapidOCR 命中“晋级大成功”）
  -> 点击“设置昵称”
  -> nickname_dialog（RapidOCR 命中“设置昵称”与“确定”）
  -> 文本模型结合每任务独立创意标识生成一次昵称
     （本地固定为中文 3 字、英文 3 字和 6 位随机数字尾缀）
  -> 点击输入框 -> /input/text
  -> 重新截图适配键盘弹出或未弹出的实际布局 -> 点击确定
  -> quiz_complete（上述三项命中且“设置昵称”入口已经消失）
  -> 按最新 OCR 框点击“退出答题”
  -> 点击接口成功后以退出码 0 正常结束当前执行进程
```

样本图只用于验证 OCR 文案特征，不提供固定坐标。输入框、成功页按钮和确定按钮均使用
各自操作前最新截图的 OCR 框；尤其不会在键盘弹出后复用弹出前的确定按钮坐标。

昵称确定点击成功后先等待页面响应并立即重新截图。弹窗仍存在时最多使用最新坐标补点
一次；重新出现“设置昵称”入口时直接判定提交未生效并更换昵称。最终截图只有同时命中
上述三项 OCR 特征且“设置昵称”入口已经消失时才结束；其他条件缺失则继续记录并重试。

多个任务的 `generated_nickname` 仅存在于各自的 `QuizWorkflow` 实例中，不会跨进程
共享。历史重名来自各进程向模型发送了相同请求：采样温度只能增加随机性，不能保证
唯一，模型高概率输出或服务端缓存仍可能重复。当前 `generate_nickname()` 每次使用
`secrets.token_hex()` 生成独立创意标识并加入 user 消息，使并发任务的请求正文不同；
同时从标识派生 6 位数字尾缀。本地先校验模型响应，再各取 3 个中文汉字和英文字母并
拼入尾缀；不含数字的 `光影剧Lens` 不会进入输入流程。

## 6. 2026-08-13 “模型只收到 1 个选项”的日志根因

### 6.1 结论

本次故障不是 OCR 漏识别，也不是截图被桌面窗口裁边。完整因果链是：

```text
历史英文答错反馈中，反馈索引与待确认答案索引不一致
  -> 工作流仍无条件把待确认答案标记为错误
  -> 正确项持久化进共享题库 known_wrong_json
  -> 本次 OCR 正常解析出 2 项
  -> 构造模型 payload 时排除题库中的“已知错项”，只剩 1 项
  -> 模型只看到明显错误的 For no specific reason
  -> 协议又要求 answerIndex 必须引用真实选项
  -> 模型返回唯一索引 0，同时用 confidence=0.01 表示几乎不可信
  -> 本地 0.5 阈值拒绝点击，相同输入重试 5 次后安全退出
```

### 6.2 当前日志证据

故障日志是
`95c57eb3-2ab5-4d70-ab77-f26950c70fc2/EDGEZ63OGNXAW4UZ-804ddb49.log`：

- 第 74 行识别到 `For no specific reason`，OCR 分数为 `0.982`；第二个选项被拆为
  `To maintain a healthy and friendly community` 与 `environment` 两行，分数分别为
  `0.9987` 和 `0.99999`。
- 第 75 行明确记录 `candidates=3 options=2`；第 76 行也完整输出了两个合并后的
  选项。这里的 3 是 OCR 文本行数，2 是按按钮间距分组并合并换行后的选项数。
- 第 78 行题库查询日志仍携带完整两项；到第 79、80 行，“开始请求模型”的
  `option_count` 才变为 1。因此这个字段表示“排除已知错项后的模型候选数”，不是
  OCR 识别数。
- 这里的“题库未命中”仅指 `lookup()` 没有找到可安全复用的 `confirmed` 正确答案，
  不表示题目记录不存在，也不表示 `known_wrong_json` 为空。`reason=exact_status_empty`
  恰好表示完整题目键已命中，但该行的 `answer_status` 为空；`normalized_candidates=0`
  则只是没有找到其他可用的同题干已确认答案记录，两者都不描述错题集合。
- 修复前的实际执行顺序是先调用 `known_wrong()` 读取错项并记入排除集合，再调用
  `lookup()` 查正确答案。后者未命中后，`quiz_payload()` 仍会使用前者已经填充的
  排除集合，所以可以同时出现“题库未命中”和“选项被题库错题记录过滤”。
- 第 86、87 行的实际请求 JSON 只包含 index 0 的 `For no specific reason`。普通题使用
  文本模型，该模型不会看到截图。
- 第 91 行模型理由明确说该选项“明显不符合常理和实际目的”，所以返回
  `answerIndex=0, confidence=0.01`。这个 confidence 是模型按提示词生成的自评分，
  不是 OCR 分数，也不是服务端提供的校准概率。
- 第 89 行 HTTP 请求是 `200 OK`，第 92 行响应协议校验通过；网络、JSON 解析和索引
  校验都没有失败。
- 第 93、119、145、171、197 行记录了 5 次 `0.01 < 0.5`。每轮重新截图后都会
  再次读取同一错误题库排除项，模型请求正文没有变化；同时 `temperature=0`，
  所以不会通过重试自愈。
- 第 198～200 行表明程序最终没有点击，`answered_count=0`，以错误码 1 退出。
  低置信度门禁在这次故障中阻止了错误点击。

### 6.3 题库数据与污染来源

当前配置指向的 `quiz_bank.sqlite3` 中，该题记录的 `answer_status`、`answer_normalized`
均为空，但 `known_wrong_json` 是：

```json
["tomaintainahealthyandfriendlycommunityenvironment"]
```

这恰好是本题正确选项的归一化文本。其 `updated_at` 对应 2026-08-12 22:14:10，
可与历史日志
`2aeeb1e9-1847-4660-b1fb-0f2f1713002c/EDGEZEQFBL3A93YB-cdab06d3.log`
对上：

1. 第 18～24 行：模型在完整两项中以 `0.95` 选中正确项
   `To maintain a healthy and friendly community environment`，并将它写为待确认答案。
2. 第 77 行：后续页面的反馈项是 index 1 的 `X For no specific reason`，而该进程之前点击的
   pending 是 index 0。
3. 第 78～79 行：代码同时把反馈 index 1 和 pending index 0 加入当轮排除集合，
   并无条件调用 `_mark_pending_wrong()`，导致真正写入共享题库的错误答案是 pending 的正确项。

同时运行的另一台设备日志
`2aeeb1e9-1847-4660-b1fb-0f2f1713002c/EDGEDDWEOAJ40LYA-76010aae.log`
第 58～60 行表明，它曾在 22:13:59 通过翻到下一题确认了这个正确答案；
22:14:10 的 `mark_wrong()` 又清除了共享记录的已确认答案。因此这是“反馈索引与 pending
索引不一致时的错误归因”通过共享题库放大后造成的持久污染。

### 6.4 对应代码链路

- `helper/quiz.py::extract_quiz()` 将 OCR 行按垂直间距分组，并通过 `_merge_ocr_lines()`
  合并同一英文选项的换行。
- `helper/question_bank.py::known_wrong()` 聚合完整键或同一归一化题干下的历史错误文本。
- 修复前，`helper/workflow.py::QuizWorkflow._handle_question()` 把能映射到当前选项的
  `known_wrong` 加入 `attempted_option_indices`；修复后两者已经分离，历史错项只用于日志和
  模型复核，`attempted_option_indices` 只表示本轮可靠确认过的实际尝试。
- `helper/quiz.py::quiz_payload()` 保留原始选项索引，但不把已排除索引发给模型。
- `helper/answer_model.py::QuizAnswerModel.choose()` 要求模型必须在 payload 的真实索引中返回
  `answerIndex`，并只校验 `confidence` 是 0～1 的数字，不会重新校准该分数。
- `helper/workflow.py::QuizWorkflow._handle_question()` 将模型分数与
  `answer_model.min_confidence` 比较；当前阈值为 `0.5`，同题连续 5 次低分后退出。
- 历史污染分支位于同一 `_handle_question()`：只要当前同题检出任一错误反馈，
  就同时排除 `wrong_indices` 和 `pending.answer_index`，再通过
  `_mark_pending_wrong()` 调用 `QuestionBank.mark_wrong()`。当两者指向不同选项时，该假设不成立。

### 6.5 截图和 OCR 阈值为什么不是原因

日志中用于 OCR 的是 Control API 返回的 `1200×2670` 设备原图，不是用户提供的
桌面窗口截图。桌面图的右侧工具栏、顶部标题和底部导航均不在设备原图中。第二个选项在
原图的 y=1238～1357 区间，位于屏幕上半部且距边界很远。

当前 OCR 最低分数是 `0.5`，第二项两行都高于 `0.998`。两行之间的间隔小于同选项
换行合并阈值，两个按钮之间的间隔又大于该阈值，所以本轮恰好正确合并为 2 项。

### 6.6 已实施修复（场景 1.8.6）

1. 历史 `known_wrong` 与当前运行的 `attempted_option_indices` 已分离。题库没有可复用正确
   答案时，历史错项不会再静默删除模型候选；本次案例会记录识别 2 项、历史错项 `[1]`、
   历史排除为 `false`、模型候选 `[0, 1]`。
2. 英文红色/X 反馈先按归一化答案文本映射到当前选项。反馈索引与 pending 不一致时，
   记录 `feedback_pending_match=false`、待确认答案、当前映射、反馈文本及
   `bank_write=skipped click=skipped action=wait`，禁止污染题库或继续点击。
3. `mark_wrong()` 默认只纠正仍与 pending 答案一致的 `provisional` 记录，旧进程不能再清除
   其他进程已经写入的 `confirmed` 答案；题库直接命中的答案收到匹配反馈时才显式允许纠正。
4. 模型可以重新选择历史错项。该标记在 `provisional` 阶段保留，页面跳转确认后才与
   `confirmed` 更新一起原子清除，既避免过早放过真错项，也能让本次污染自动恢复。
5. 题库查询日志改为 `result=miss` 加明确 reason，区分 `exact_record_absent`、
   `exact_status_empty`、`exact_status_provisional`、答案无法映射和同题干冲突；模型前日志同时
   输出 OCR 识别项、历史错项、本轮排除项与最终候选。

本次代码修复不直接修改用户正式 `quiz_bank.sqlite3`。升级到 1.8.6 后，该题会把完整两项
交给模型；若模型选中正确项且页面成功翻题，历史错误标记会自动清除并写为已确认答案。
