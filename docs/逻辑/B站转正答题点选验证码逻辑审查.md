# B 站转正答题点选验证码逻辑与整改结果

> 2026-08-07：点选识别已抽离到 `vmos_scripts/common_helper/captcha/`，并与登录滑块通过
> `CaptchaSolver.solve(image, type)` 形成统一公共入口。最新公共链路和中英文支持见
> [B站验证码公共识别与登录滑动逻辑](./B站验证码公共识别与登录滑动逻辑.md)。

## 结论

点选验证码的代码闭环已经补齐：本地会检测 1～4 个目标字数量并强制校验模型匹配项
数量；模型返回后重新截图确认验证码摘要未变化；点击序列发送成功只进入“待业务确认”
状态，只有下一轮离开验证码并进入稳定页面才算成功。同一验证码仍然留屏时会加入拒绝
集合并刷新，后续不会重复提交同一个失败挑战。

代码级阻断问题已经整改并有回归测试。当前剩余风险主要是外部验收：还没有在本次整改
中调用真实视觉模型或连接 VMOS 设备，因此模型字形匹配准确率、真实点击坐标以及 B 站
成功/失败页面反馈仍需用新密钥和真实设备验证。

## 完整调用链

```mermaid
flowchart TD
    A[main.run 初始化 OCR、CaptchaLayoutDetector、CaptchaMatcher] --> B[QuizWorkflow.run]
    B --> C[截图 PNG]
    C --> D[RapidOCR + page_kind]
    D -->|captcha| E[确认上一道题状态]
    E --> F[CaptchaLayoutDetector.detect]
    F --> G[OpenCV 定位白色弹窗、验证码图、确认/刷新按钮]
    G --> H[检测 1~4 个目标字和 3~8 个候选区域]
    H --> I[构造 TARGET + C1...Cn 组合图并计算 digest]
    I --> J[CaptchaMatcher.match]
    J --> K[JSON、置信度、目标数量严格校验]
    K -->|解析失败/低置信度| L[点击刷新并等待下一轮]
    K -->|通过| M[重新截图校验 digest 未变化]
    M -->|变化| L
    M -->|未变化| N[按 order 点击候选字并确认]
    N --> O[记录 pending_captcha_digest]
    O --> P[下一轮截图]
    P -->|同一 digest 仍存在| Q[标记拒绝并刷新，禁止重复提交]
    P -->|新 digest| I
    P -->|进入稳定后续页面| R[确认业务成功并重置状态]
```

### 入口和页面分类

- `vmos_scripts/bilibili/quiz/main.py:104-178` 创建视觉模型、布局检测器和工作流。
- `vmos_scripts/bilibili/quiz/helper/workflow.py` 每轮先截图和 RapidOCR，再由 `page_kind()` 分类。
- `vmos_scripts/bilibili/quiz/helper/quiz.py` 的优先级为昵称弹窗、完成页、晋级成功、验证码、提前交卷、普通题；验证码提示支持被 OCR 拆成多行。
- 命中验证码后先确认上一道题的暂存答案，再进入验证码处理。

### 本地布局与候选区域

- `vmos_scripts/bilibili/quiz/helper/captcha_vision.py` 从 OCR 提示行和确认按钮得到弹窗锚点，并用低饱和高亮掩膜定位白色弹窗。
- 在提示行与确认按钮之间找验证码图片区，在底部找确认和刷新按钮；区域必须通过弹窗包含关系、垂直层级、左右位置和重叠校验。
- 过滤目标条边线和提示语小墨迹后，按水平墨迹跨度估算 1～4 个目标字。
- 用候选图中的局部颜色残差、积分窗口和非极大值抑制生成 3～8 个候选区域，按屏幕位置编号为 `C1...Cn`。
- 将目标字条和候选区域裁剪、放大并拼成一张模型输入图；运行时不把整屏发送给模型。

### 视觉模型和点击执行

- `CaptchaMatcher` 以组合图摘要缓存模型结果，并通过 `parse_captcha_match()` 校验顶层字段、版本、顺序、候选 ID 唯一性、置信度范围和目标数量。
- 阈值不满足时刷新，不执行候选点击；通过后重新截图并比较 digest，页面变化时丢弃旧结果。
- `vmos_scripts/bilibili/quiz/helper/captcha.py` 按模型返回顺序点击候选字，每次之间等待随机间隔，最后点击本地检测的确认按钮。
- 刷新只使用通过轮廓检测的刷新框；设备动作通过 `vmos_helper.ControlApiClient` 调用 `/input/click`。
- `QuizWorkflow` 负责最多 5 次处理尝试、待业务确认、失败 digest 拒绝、刷新、dry-run 和人工等待。

## 已完成部分

- 有完整的验证码分支，不再依赖 OCR 直接识别并猜测候选汉字。
- 候选 ID、顺序、重复候选、未知候选、目标数量和置信度均有结构校验；异常结果不会盲点。
- 坐标来自当前截图和弹窗相对布局，不写死单一屏幕坐标；点击点会限制在候选框、确认框或刷新框内。
- 视觉模型输入已裁剪为目标条和候选卡片组合图，正式工作流不落盘 Base64 或模型输入图。
- 模型返回后会重新截图复核当前布局；页面变化时不执行任何点击。
- 点击接口成功不会直接当作业务成功；同一失败挑战只刷新、不重复提交。
- 有刷新、重试、dry-run、日志和人工等待分支。
- 对已有的 7 张 `1080x2520` 本地验证码图片，当前 OCR、目标数量和布局检测均通过：目标数为 2～4、候选数为 3～5。该结果只证明本地检测，不代表视觉模型匹配或真实设备提交成功。

## 整改结果

| 原问题 | 整改方式 | 状态 |
| --- | --- | --- |
| 明文模型 Key | 本地 `config.yaml` 两处 Key 已清空，运行时改读 `DASHSCOPE_API_KEY`；已暴露的旧 Key 仍需在平台撤销。 | 代码侧完成，外部轮换待处理 |
| HTTP 点击成功被当作业务成功 | 增加 `pending_captcha_digest`，只有进入稳定后续页面才确认业务成功。 | 已完成 |
| 相同失败挑战永久跳过 | 增加失败 digest 拒绝集合；同图留屏时持续刷新且计入上限，禁止重复提交。 | 已完成 |
| 模型可能只返回部分目标 | 本地估算目标数量，并强制 `len(matches) == target_count`。 | 已完成 |
| 模型期间页面变化导致过期点击 | 点击前重新截图、OCR、检测并比较 digest；变化时零点击。 | 已完成 |
| OCR 提示被拆行 | 页面分类支持跨 OCR 行组合判断“下图/依次 + 点击”。 | 已完成 |
| 布局轮廓误用 | 增加弹窗包含、按钮层级、左右位置及重叠校验。 | 已完成 |
| 工作流测试缺失 | 新增提交待确认、同图刷新不重提、页面变化零点击、目标数量不一致和 OCR 拆行测试。 | 已完成 |

## 剩余验收项

1. 在模型平台撤销旧 Key，使用新生成的环境变量 Key 做真实 DashScope 调用。
2. 在 VMOS 设备上先执行 `dry_run`，核对目标数、候选框、点击顺序和点击前二次摘要。
3. 执行一次真实闭环，分别保留成功离页、错误留屏刷新和达到上限等待人工的日志。
4. 后续取得不同 UI 形态、宽高比和验证码样式时，将脱敏样本纳入长期回归集。

## 本次验证记录

在 `vmos_scripts/` 目录执行：

```text
python3 -m unittest tests.test_vision_quiz -v
# 30 tests，全部通过

python3 -m compileall -q bilibili common_helper vmos_helper
# 通过

python3 -c "from pathlib import Path; from bilibili.quiz.helper import load_config; load_config(Path('bilibili/quiz/config.template.yaml'))"
# 通过

python3 tools/build_scene.py bilibili/quiz
# 通过，生成场景包
```

另外执行了当前实现对本地 7 张验证码图片的 OCR、目标数量和布局检测，均通过；没有
调用视觉模型，也没有连接 VMOS 设备，因此尚未验证模型匹配准确率、真实点击坐标和
B 站业务成功反馈。
