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
| 题库未命中 | `题库未命中，将由模型兜底` | `INFO` |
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
