# 自定义场景资源 Hook 逻辑

## 1. 设计边界

客户端不识别题库、账号库或其他业务资源的文件格式，也不在 Node 中实现具体资源的
读取、导入或导出。每个场景在 `scene.yaml` 中只声明资源名称、扩展名和支持的动作；
客户端据此动态显示“查看某资源”“导入某资源”“导出某资源”。

声明资源的场景必须在 `main.py` 同目录提供固定名称 `resource_hook.py`。构建工具
负责把该文件写入清单和校验和，客户端统一调用它。

```text
scene.yaml 资源声明
  -> 客户端读取清单并生成菜单
  -> 客户端选择输入/输出文件
  -> 调用场景 resource_hook.py
  -> Hook 读取该场景 config.yaml
  -> Hook 执行业务格式的查看/导入/导出
  -> 客户端展示标准 JSON
```

因此新增其他场景资源时，不需要在 Electron 主进程新增相应数据库或文件格式代码。

## 2. 场景声明

```yaml
resources:
  - id: question_bank
    name: 题库
    description: 已确认答案、错误答案和题目 OCR 原文
    extensions: [sqlite3, db]
    actions: [view, import, export]
```

`name` 决定界面文案。本例自动显示“查看题库、导入题库、导出题库”；其他场景可以
声明“账号库”“素材库”等名称。

## 3. 固定调用协议

```text
resource_hook.py
  --config <用户 config.yaml>
  --action view|import|export
  --resource-id <资源 ID>
  [--input <导入文件>]
  [--output <导出文件>]
  [--page <页码>]
  [--page-size <每页数量>]
```

Hook 的 stdout 只能输出一个 JSON：

```json
{"success":true,"data":{}}
```

失败时返回非零退出码，并输出：

```json
{"success":false,"error":"错误说明"}
```

查看动作的 `data` 使用通用表格结构：

```json
{
  "columns": [{"key":"field","label":"显示名称"}],
  "rows": [{"field":"值"}],
  "total": 1,
  "page": 1,
  "pageSize": 50
}
```

客户端只校验协议、限制输入文件大小与 Hook 输出大小、处理超时，并展示 Hook 返回的
动态列；它不解释字段含义。

## 4. B 站题库实现

B 站 Hook 通过 `load_config()` 读取 `question_bank.path`：

- 查看：只读打开 SQLite，按更新时间分页返回动态表格数据；
- 导出：使用 SQLite backup API 创建包含 WAL 最新数据的一致性快照；
- 导入：先执行完整性和 `questions` 表结构校验，再原子替换目标题库；
- 场景仍有执行任务时，客户端只基于通用安全规则阻止导入，避免运行进程持有旧连接。

SQLite 路径、表结构、备份方式和原子替换都只存在于
`vmos_scripts/bilibili/quiz/resource_hook.py`，Node 端没有题库专用实现。

## 5. 代码位置

- 资源声明与固定 Hook 打包：
  `vmos_scripts/tools/build_scene.py`、`vmos_scripts/bilibili/quiz/scene.yaml`；
- B 站资源实现：`vmos_scripts/bilibili/quiz/resource_hook.py`；
- 通用 IPC 与进程调度：
  `src/shared/ipc/customScene.types.ts`、
  `src/main/core/store/modules/CustomSceneManager.ts`；
- 动态菜单和通用表格：
  `src/renderer/src/views/customScenes/index.vue`、
  `src/renderer/src/views/customScenes/components/SceneResourceDialog.vue`。
