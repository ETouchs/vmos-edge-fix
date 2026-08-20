# B 站验证码公共识别与登录滑动逻辑

## 公共能力

点选和滑动验证码的图片识别统一位于 `vmos_scripts/common_helper/captcha/`，
OCR 和视觉模型基础能力位于 `vmos_scripts/common_helper/vision/`。业务只创建
`CaptchaSolver`，调用 `solve(image, CaptchaType.CLICK)` 或
`solve(image, CaptchaType.SLIDER)`；公共层只输出坐标、距离、置信度和诊断布局，
不调用 VMOS 设备接口。

```text
common_helper/
├── captcha/       # 验证码服务、点选、滑动和语义文案
├── vision/        # PNG、OCR 和 DashScope 图片模型
└── __init__.py    # 稳定的跨场景公开导入入口
```

中英文页面锚点集中维护在 `captcha/text.py` 的 `CAPTCHA_TEXT_MAP`。检测前统一忽略
大小写、空白和标点，核心布局算法只查询 `click_prompt`、`confirm`、
`slider_prompt` 等语义键。增加语言或修正文案时不需要修改检测流程。

## 点选验证码链路

```text
QuizWorkflow 判断当前页为 captcha
  -> CaptchaSolver.solve(image, CLICK)
  -> RapidOCR 获取中英文提示和确认按钮锚点
  -> CaptchaLayoutDetector 定位弹窗、目标区、候选图和底部按钮
  -> 本地墨迹投影估算目标数量，颜色残差提取候选卡片
  -> CaptchaMatcher 将 TARGET 与 C1...Cn 组合图发送视觉模型
  -> 严格校验目标数量、顺序、候选 ID、去重和置信度
  -> ClickCaptchaResult 返回有序点击点、确认点、刷新点和摘要
  -> QuizWorkflow 按业务阈值判断，重新截图并比较摘要
  -> submit_captcha 执行候选点击和确认
  -> 下一轮页面离开验证码后才确认业务成功
```

模型提示词按字形、符号或图标比较，不限定中文汉字。中文提示“请在下图依次点击”与
英文提示“Select in this order”使用同一链路。验证码没有通过布局、模型响应或置信度
校验时，Quiz 只使用本地确认过的刷新区域，不盲点候选图。

## 登录滑块链路

```text
login/main.py 恢复 B 站并截图
  -> CaptchaSolver.solve(image, SLIDER)
  -> SliderCaptchaDetector 定位白色弹窗和图片区
  -> 黄色描边定位左侧拼图块
  -> 灰度模板匹配定位右侧暗色缺口
  -> 等亮度和边缘结果仅在位置一致时增强置信度
  -> 蓝色竖线定位滑块起点，底部轮廓定位刷新点
  -> SliderCaptchaResult 返回起点、终点、距离和置信度
  -> login/main.py 按配置阈值决定 dry-run 或调用 /input/swipe
```

滑动距离是缺口中心 X 减去拼图块中心 X，终点是在滑块起点上增加该水平距离。设备
动作仍由 `vmos_helper.ControlApiClient` 执行，公共识别模块不依赖具体 App 或设备。

## 本地批量验证

`vmos_scripts/tools/validate_captcha_samples.py` 遍历分类目录，输出带框、点击点和滑动线
的标注图、点选模型组合图及根目录 `summary.json`。每张图片独立记录成功、业务阈值
是否接受、置信度、耗时和失败原因，单图失败不会阻断其他样本。
