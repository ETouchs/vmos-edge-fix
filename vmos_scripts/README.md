# VMOS Scripts

用于通过 VMOS Edge Control API 辅助操作 Android 应用的 Python 脚本集合。

## 目录

```text
.
├── docs/api/                 # VMOS 接口文档
├── vmos_helper/              # VMOS 接口调用封装
├── common_helper/            # 跨应用公共能力
└── bilibili/
    ├── helper/               # 多个 B 站任务共用的基础封装
    └── quiz/
        ├── helper/           # 仅供转正答题任务使用
        ├── config.yaml       # 转正答题全部运行配置
        └── main.py           # 转正答题唯一入口
```

详细的放置规则和开发约束见 [AGENTS.md](AGENTS.md)。

## 安装

建议使用 Python 3.10 及以上版本和独立虚拟环境：

```bash
python3 -m pip install -r requirements.txt
```

## 配置

所有运行参数都在
[`bilibili/quiz/config.yaml`](bilibili/quiz/config.yaml) 中维护，脚本不接收命令行
参数。配置按设备、页面导航、OCR、模型、点击、执行方式和日志分组。

`model.api_key` 支持 `${环境变量名}` 写法。默认配置使用：

```bash
export DASHSCOPE_API_KEY="your-api-key"
```

## 运行答题脚本

```bash
python3 bilibili/quiz/main.py
```

脚本始终先按包名启动 B 站，不指定具体 Activity；启动后会用 OCR 判断当前是否已在
答题流程。若命中“第 X/Y 题”或验证码页面特征，会直接进入处理循环，不再重复点击
“我的”和“挑战转正答题”。确认不在答题流程时，脚本才会启动
`tv.danmaku.bili.MainActivityV2`，等待主页面稳定后继续导航。

需要只截图、OCR，不调用模型也不点击答案时，修改 `config.yaml`：

```yaml
navigation:
  skip: true

execution:
  dry_run: true
  once: true
```

`navigation.skip: true` 只会跳过启动 `MainActivityV2` 后的 App 内导航点击，不会
跳过按包名启动 B 站、答题页判断和不在答题页时的主页面回退。

需要审查接口选择器回退、OCR 行数等细节时，将 `logging.level` 改为 `DEBUG`。
VMOS 请求地址由 `device.device_host` 与 `device.device_id` 按官方“云机外 HTTP
调用”规范自动构造，不需要手工填写完整地址。

`ocr.interval_range` 使用 `"最小秒数,最大秒数"` 格式，例如 `"5,8"`。脚本首次
立即识别；成功点击答案且任务需要继续时，才会在该范围内随机等待，然后识别下一题。
验证码、识别失败、页面未翻题、dry-run、低置信度或接口异常等可恢复分支使用
`execution.retry_interval_range` 等待后重试，避免无间隔请求设备或模型。

验证码页面当前只记录 OCR 上下文，不会自动识别或点击。

同一题再次出现时，脚本会区分“仍在等待翻题”和“已经答错”：只有未出现明确反馈时
才随机等待；若选项变成“别气馁，……”，脚本会排除已经答错的选项，不再调用模型，
按原选项顺序直接点击下一个尚未尝试的选项。

如果 OCR 在页面底部识别到“提前交卷”，脚本会优先按该文字框坐标直接点击，不再解析
或回答当前题目；`dry_run: true` 时只记录命中信息，不执行点击。
