# VMOS Scripts

用于通过 VMOS Edge Control API 辅助操作 Android 应用的 Python 场景集合。

## 目录

```text
.
├── docs/                     # API 参考与业务逻辑文档
├── vmos_helper/              # VMOS 接口调用封装
├── common_helper/            # RapidOCR、Base64 图片模型等跨场景能力
├── tools/build_scene.py      # 场景资源包构建工具
└── bilibili/quiz/
    ├── helper/               # B 站转正答题专用协议和工作流
    ├── config.form.yaml      # 桌面端通用可视化配置表单声明
    ├── config.template.yaml  # 不含设备和密钥的配置模板
    ├── main.py               # 场景唯一运行入口
    ├── resource_hook.py      # 题库查看、导入、导出固定 Hook
    ├── test.py               # 指定本地图的模型与点击标注测试
    └── scene.yaml
```

详细放置规则和开发约束见 [AGENTS.md](AGENTS.md)，答题完整实现链路见
[docs/bilibili_quiz逻辑.md](docs/bilibili_quiz逻辑.md)。

## 安装

使用 Python 3.10 及以上版本和独立虚拟环境：

```bash
python3 -m pip install -r requirements.txt
```

## 配置

复制模板并编辑本地配置：

```bash
cp bilibili/quiz/config.template.yaml bilibili/quiz/config.yaml
```

至少需要：

1. 把 `captcha_model.base_url` 中的 `{WorkspaceId}` 替换为真实百炼业务空间 ID；
2. 按需修改 `answer_model` 和 `captcha_model` 的地址与模型名；
3. 填写两组模型的 `api_key`，或设置环境变量
   `DASHSCOPE_API_KEY`；
4. `question_bank.path` 默认在配置文件同级创建共享 SQLite 题库。

设备 ID、主机地址和 VMOS 请求超时属于单次运行参数，不写入 YAML。

场景通过 `config.form.yaml` 声明配置分组、字段类型、控件和显示说明。桌面端按声明生成
可视化表单，并只读预览最终 YAML；实际保存仍由场景 `validate_hook.py` 校验。配置字段
结构变化时必须提升 `scene.yaml` 的 `config_version`，客户端会用新版模板带入兼容旧值并
要求用户确认合并。

普通题支持中英文页面自动识别，由 RapidOCR 提取文字，先查询题库，未命中才调用文本模型。
英文长选项会先把连续 OCR 行合并为一个选项，英文答错页通过唯一红色选项反馈安全纠错。
验证码只把本地
裁剪并编号后的候选卡片组合图编码为 `data:image/png;base64,...` 发送给
DashScope，不需要公网 URL 或临时截图文件。提前交卷后继续由 RapidOCR 识别晋级
成功页和昵称弹窗，文本模型生成一次影视推广主题昵称后通过 VMOS 输入接口填写。

## 运行与打包

```bash
python3 bilibili/quiz/main.py \
  --config bilibili/quiz/config.yaml \
  --device-id "VMOS_DEVICE_ID" \
  --device-host "192.0.2.10" \
  --request-timeout 30

python3 tools/build_scene.py bilibili/quiz
```

场景先按包名恢复 B 站并使用 RapidOCR 判断页面；导航会自动选择“我的”或“Me”，英文
答题欢迎弹窗会先点击 `Start`。题目点击使用 OCR 框；验证码候选、
确认和刷新坐标全部由本地图片布局检测产生，视觉模型只返回候选 ID 顺序。昵称确定
后必须识别到完整结束页，再按最新 OCR 框点击“退出答题”，接口成功后结束进程。

场景资源在 `scene.yaml.resources` 中声明。客户端按资源名称动态生成查看、导入和
导出菜单，并调用 `main.py` 同目录固定名称的 `resource_hook.py`；题库路径、SQLite
校验、导入和一致性快照导出都由 Hook 读取用户配置后执行，不写入客户端代码。

`execution.dry_run: true` 仍会执行 OCR、题库查询和必要模型调用，但不会点击或写
题库。App 内导航由 `navigation.skip` 独立控制。

`logging.level: DEBUG` 会输出完整提示词、原始模型文本、usage、图片摘要和坐标映射，
但不会输出 API Key 或 Base64 正文。所有应用日志统一写入 stdout，不再把 INFO
显示为 `[stderr]`。

## 指定本地图验证

`bilibili/quiz/test.py` 使用正式 OCR、题库只读查询、验证码裁剪、提示词和点击点
算法。它会打印决策结果并输出原图打点 PNG；验证码还会输出实际发送给模型的
`.model-input.png` 组合图：

```bash
export BILIBILI_QUIZ_TEST_IMAGE="/absolute/path/captcha.png"
export BILIBILI_QUIZ_TEST_CONFIG="/absolute/path/config.yaml"
# 可选；不设置时输出到输入图片同目录。
export BILIBILI_QUIZ_TEST_OUTPUT="/absolute/path/captcha-clicks.png"

python3 -m unittest \
  bilibili.quiz.test.LocalImageModelValidationTest.test_given_image_and_render_click_points \
  -v
```

未设置 `BILIBILI_QUIZ_TEST_IMAGE` 时测试会安全跳过，不产生模型费用。
