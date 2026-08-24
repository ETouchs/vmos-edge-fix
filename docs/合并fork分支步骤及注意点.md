# 合并 fork 分支步骤及注意点

## 1. 文档目的

本项目是 `vmos-dev/vmos-edge-desktop` 的 fork：

- `upstream`：官方仓库 `https://github.com/vmos-dev/vmos-edge-desktop.git`
- `origin`：本项目仓库 `https://github.com/ETouchs/vmos-edge-fix.git`
- `master`：只用于镜像官方最新 `master`，不承载二次开发
- `fix-master-*`：基于某个官方版本保留二次开发的交付分支

以后官方分支更新时，必须按本文执行。目标不是让 Git 冲突数量变成 0，而是：

1. 让本项目 `master` 与官方 `upstream/master` 完全一致。
2. 从新的官方 `master` 创建新的二开分支。
3. 先审查官方新增能力，再迁移仍有价值的二开功能。
4. 官方代码负责结构和基础能力，二开代码只保留官方尚未等价支持的行为。
5. 通过数据库、自动化测试、生产构建和真实设备验证后再发布。

## 2. 核心原则

### 2.1 master 永远以官方为准

- 不在 `master` 上开发或修复二开功能。
- 官方更新后，本地 `master` 和 `origin/master` 都应与 `upstream/master` 指向同一提交。
- 如果 fork 的 `master` 有独有提交，先创建备份分支，再对齐官方。
- 对齐 `master` 允许使用 `reset --hard` 和 `push --force-with-lease`，但只能在完成备份、确认目标提交和确认工作区干净后执行。

### 2.2 不机械搬运旧二开

每项旧功能先归类：

| 分类 | 处理方式 |
| --- | --- |
| 官方已经等价支持 | 使用官方实现，删除旧重复实现 |
| 官方部分支持 | 保留官方结构，只补充缺失行为 |
| 官方尚未支持 | 迁移二开实现，并适配新架构 |
| 已无产品价值 | 不迁移 |
| 无法确认 | 标为待审查，不凭猜测合入 |

不能因为旧文件“功能更多”就整文件覆盖官方文件。覆盖会丢失官方新增字段、生命周期、异常处理和后续可合并性。

### 2.3 冲突中的 ours/theirs 含义必须先确认

当在“新官方分支”上执行：

```bash
git merge --no-ff --no-commit <旧二开分支>
```

此时：

- `ours`：新的官方基线，是默认结构来源
- `theirs`：旧二开分支，只作为功能来源

禁止全局使用 `git checkout --theirs .`、`git merge -X theirs` 或类似命令。它们会让旧代码大面积覆盖官方更新。

### 2.4 二进制资源以官方为准

`resources/` 下的 scrcpy、FRP、Flow Engine、aapt、mediamtx 等二进制不做文本式合并，也不默认沿用旧二开版本。除非有单独、可验证的升级任务，否则最终内容必须与新官方 `master` 一致。

### 2.5 修改范围保持最小

- 只处理本次官方升级和二开迁移所需内容。
- 不顺手重构官方旧代码、统一代码风格或修复无关 lint。
- 官方基线自身的测试失败要单独记录，不得为了“全绿”擅自改变官方行为。
- 所有验证结论以实际命令结果为准，不能把未运行写成通过。

## 3. 分支与版本命名

示例：官方从 `2.2.5` 更新到 `2.3.0`。

```text
旧官方基线：2.2.5
旧二开分支：fix-master-2.2.5
新官方基线：2.3.0
新二开分支：fix-master-2.3.0
```

如果官方没有发布 tag，以实际 `upstream/master` 提交为准，同时在审查文档中记录提交 SHA 和日期，不自行推测版本。

## 4. 第一阶段：更新前备份与检查

### 4.1 确认远端

```bash
git remote -v
git fetch --prune origin
git fetch --prune upstream
```

必须确认 `origin` 和 `upstream` 没有配置反向。不要只依赖 GitHub 网页的 “Sync fork”，CLI 流程更容易保留审计证据。

### 4.2 确认工作区干净

```bash
git status --short --branch
```

如果存在修改：

1. 判断改动属于用户、其他任务还是本次升级。
2. 用户改动必须提交到独立分支或由用户自行备份。
3. 不得用 `reset --hard`、`checkout --` 或清理命令覆盖未知改动。
4. 构建产物、调试文件和临时脚本应在确认后删除或保持忽略。

### 4.3 备份旧二开状态

```bash
git switch fix-master-2.2.5
git branch backup/fix-master-2.2.5-before-2.3.0
```

如果旧二开分支尚未推送，先推送旧分支或备份分支。备份分支创建后不要在其上继续开发。

### 4.4 检查 master 是否有独有提交

```bash
git log --oneline upstream/master..master
git log --oneline master..upstream/master
```

- 第一条有输出：本项目 `master` 有官方不存在的提交，必须先备份。
- 第二条有输出：官方有新提交，需要更新。
- 两条都无输出：已经对齐，不需要强制更新。

## 5. 第二阶段：让 master 完全对齐官方

以下命令有覆盖本地和远端 `master` 的效果，只能在第 4 节全部确认后执行：

```bash
git switch master
git fetch --prune upstream
git reset --hard upstream/master
git push --force-with-lease origin master
```

完成后核对：

```bash
git rev-parse master
git rev-parse origin/master
git rev-parse upstream/master
git status --short --branch
```

三个 SHA 必须一致，工作区必须干净。

注意：

- 只能对 fork 的 `origin/master` 执行推送，禁止向 `upstream` 推送。
- 使用 `--force-with-lease`，不用裸 `--force`。
- 如果 lease 检查失败，说明远端在 fetch 后发生变化，必须重新 fetch 和审查，不能强推。

## 6. 第三阶段：从新 master 创建新二开分支

```bash
git switch master
git switch -c fix-master-2.3.0
```

如果分支已经存在，停止并检查它的来源，不要直接覆盖或复用一个未知状态的同名分支。

创建后确认：

```bash
git merge-base --is-ancestor master fix-master-2.3.0
git log -1 --oneline master
git log -1 --oneline fix-master-2.3.0
```

新分支刚创建时两者应指向同一官方提交。

## 7. 第四阶段：先审查，再合并

### 7.1 确定旧二开的官方基点

```bash
git merge-base master fix-master-2.2.5
```

将输出保存为“旧官方基点”。然后分别查看官方升级和旧二开差异：

```bash
git diff --stat <旧官方基点>..master
git diff --stat <旧官方基点>..fix-master-2.2.5
git diff --name-status <旧官方基点>..master
git diff --name-status <旧官方基点>..fix-master-2.2.5
```

### 7.2 建立功能审查表

至少列出：

```text
功能名称
旧二开入口
官方新入口
官方是否已支持
需要保留的差异
数据库/API/配置影响
冲突文件
验证方式
处理结论
```

本项目可复用：

- `docs/fix-master-2.2.5代码审查清单.md`
- `docs/逻辑/fix-master-2.2.5分支基线与代理二开审查.md`
- `docs/逻辑/ipv6相关支持项.md`

### 7.3 审查顺序

建议按风险排序，而不是按目录字母排序：

1. 数据库版本、迁移和用户数据目录。
2. 云机生命周期、代理设置、重启和批量操作。
3. IPC、Manager、Worker 和共享类型。
4. 创建云机、ADI、随机机型和网络配置。
5. 上传、安装和媒体扫描。
6. 自定义场景和 `vmos_scripts` 集成。
7. IPv6、域名、FRP、Workflow、WebDAV。
8. 产品名、更新策略、菜单和多语言。
9. 依赖、构建脚本和二进制资源。
10. 文档和非运行时文件。

## 8. 第五阶段：建立合并工作区

完成审查并确认需要保留旧二开整体历史时：

```bash
git switch fix-master-2.3.0
git merge --no-ff --no-commit fix-master-2.2.5
```

使用 `--no-commit` 是为了在产生合并提交前完成：

- 冲突解决
- 重复实现删除
- 数据库迁移调整
- 类型检查与自动化测试
- 最终差异审查

如果审查结论是只保留极少数独立功能，可以改为选择性 cherry-pick 或手工迁移；但必须在文档中说明为何不保留旧分支整体历史。

发生方向错误或无法安全继续时：

```bash
git merge --abort
```

不要在错误合并上继续堆补丁。

## 9. 第六阶段：解决冲突和迁移功能

### 9.1 先恢复官方结构

对于官方已大幅重构的文件：

1. 先阅读新官方文件完整结构。
2. 找出旧二开真正增加的行为。
3. 在官方模块、组件或 service 中补入该行为。
4. 删除旧分支带来的重复页面、重复 helper 和重复状态。

只在确认某个文件应该完全采用官方版本时，按文件执行：

```bash
git checkout --ours -- <文件路径>
```

之后仍需检查是否要把二开功能迁移到官方的新文件中。`--ours` 只是解决该文件冲突，不代表功能审查完成。

### 9.2 官方二进制资源整体恢复

```bash
git restore --source=master --staged --worktree -- resources
```

然后验证：

```bash
git diff --name-status master -- resources
```

必须无输出。Windows 下如果只出现执行位差异，先检查 `core.fileMode` 和实际 blob，不要重新提交全部二进制。

### 9.3 推荐迁移顺序

1. `package.json`、`electron-builder.yml`、应用入口和 userData 隔离。
2. `Schema.ts`、`SQLiteDB.ts`、DAO 和数据库迁移测试。
3. 主进程 Manager、IPC handler、Worker 和生命周期。
4. `src/shared` 类型、事件和 API 地址工具。
5. Renderer service、composable、页面和多语言。
6. `vmos_scripts` 集成、场景打包和资源 Hook。
7. 构建脚本、文档和最终资源核对。

这个顺序可以减少前端先写完、后端契约随后改变造成的反复修改。

## 10. 本项目必须重点审查的功能

### 10.1 代理功能

官方代码作为基础，二开只补充以下能力：

- 代理分组、默认分组迁移和级联选择。
- 批量检测、重试进度和检测历史。
- 代理与云机的当前/历史绑定。
- `proxy_stop -> proxy_set` 的可靠切换。
- 必要重启后的 running/ROM ready 等待和完整配置重下发。
- SS `plugin-opts` 旧数据兼容。
- Google 连通性检查和应用重启后的代理恢复。
- IPv6 地址格式化。

每次官方升级都要重新确认官方是否已经等价支持这些能力。如果官方已支持，应删除二开重复实现。

必须防止以下已知风险再次出现：

1. 客户端已经重启后，最终 `proxy_set` 仍携带 `extraData.isRestart=true`，造成二次重启。
2. 只记录出口代理绑定，遗漏 `transferAgentId` 中转代理。
3. 远端设置失败前已经把自定义代理写入本地数据库，留下孤立记录。
4. 未经产品确认就隐藏引擎选择并默认增强模式。
5. 单台、批量、创建时代理分别维护三套不一致的 payload 逻辑。

### 10.2 数据库迁移

- 保留官方所有版本迁移，不得为了二开表结构覆盖官方 v12/v13 等步骤。
- 新增迁移必须递增 `DB_VERSION`，并且全新建库与升级路径得到相同最终 schema。
- 迁移必须幂等；中断后再次启动不能重复插入默认分组或破坏数据。
- 至少测试：上一官方版本、上一二开版本、当前版本前一版和全新数据库。
- 默认值、可空性、索引和 TypeScript 类型必须一致。
- userData 隔离必须在加载数据库、日志和配置模块前完成。

### 10.3 云机管理与创建

- 保留官方主机/云机双分组，不要把分组模式强制写死。
- 保留官方 Workflow、Batch Execute、FRP、共享文件夹和生命周期。
- “仅运行中”、启动进度和分组批量操作不能污染隐藏设备的选择状态。
- 随机机型应使用无偏轮转或洗牌；宽屏过滤后必须有候选值。
- 批量 ADI 上传去重，并正确映射到每个实例。
- Macvlan IP 偏移必须处理网段边界、重复地址和非法输入。
- ADI 资源沿用官方基线时，发布前必须手动导入并真机验证。

### 10.4 上传、安装和媒体扫描

- 单文件、文件传输和批量安装只在文件成功写入后扫描。
- 能力版本阈值必须有来源；当前阈值 `10400` 以后若官方 API 改动要重新核对。
- 扫描失败如果是非致命警告，不得把上传/安装成功误报为失败。
- 批量任务要按设备和文件映射结果，避免串行进度或串设备。

### 10.5 IPv6 和域名

- 裸 IPv6 放入 URL authority 时加方括号，存储值不重复加括号。
- 保存域名时保持域名，不提前解析并冻结为某个 IP。
- 新增 HTTP、WebSocket、ADB、FRP、Flow Engine、Workflow、WebDAV 调用都复用统一地址工具。
- 涉及 IPv6 的变化同步更新 `docs/逻辑/ipv6相关支持项.md`。

### 10.6 vmos_scripts 和自定义场景

- `vmos_scripts/` 是独立 Python 模块，必须遵守 `vmos_scripts/AGENTS.md`。
- Python 依赖只放 `vmos_scripts/requirements.txt`，不能合入桌面端 `package.json`。
- 安装、测试、构建均以 `vmos_scripts/` 为工作目录。
- 桌面端重点审查路径穿越、场景包原子安装、参数数组、子进程退出、日志释放和敏感信息。
- Hook stdout 只允许一行标准 JSON；日志输出 stderr。
- SQLite `with connection` 只负责事务，不保证立即关闭；Windows 下必须显式 `close()`，避免题库或临时文件被锁定。
- 场景构建包不得包含本地配置、密钥、缓存、日志、截图和测试样本。

### 10.7 产品、更新和隔离

- 产品名、`appId`、可执行文件名和 userData 必须与官方客户端隔离。
- 是否禁用桌面端更新、是否只保留 CBS 更新、是否固定 `zh-CN` 都属于产品决策，每次升级重新确认。
- 不要把官方更新器删除和 CBS 更新检查删除混为一谈。
- 官方新增菜单要保留，二开菜单通过路由和溢出机制共存。

## 11. 冲突完成后的静态检查

### 11.1 未解决索引

```bash
git diff --name-only --diff-filter=U
```

必须无输出。

### 11.2 冲突标记

```bash
rg -n "^(<<<<<<<|>>>>>>>)" . \
  -g "!node_modules/**" \
  -g "!.pnpm/**" \
  -g "!dist/**" \
  -g "!out/**"
```

必须无输出。不要只搜索当前打开的文件。

### 11.3 重复实现

重点搜索：

- 同名 proxy payload builder
- 重复 updater
- 重复数据库 Manager/handler
- 旧自动化菜单与官方 Workflow 并存
- 相同 IPC event 在多个 handler 注册
- 相同启动/退出监听器重复执行

### 11.4 差异检查

```bash
git diff --check
git diff --stat master --
git diff --name-status master -- resources
```

API 参考文档可能含用于 Markdown 换行的行尾空格，应确认来源后保留，不能为了 `diff --check` 机械清洗文档语义。

## 12. 依赖与原生 ABI 注意点

本项目使用 `better-sqlite3`，Node 测试和 Electron 运行时使用不同 ABI。

### 12.1 安装依赖

使用仓库锁定的 pnpm 版本：

```bash
corepack pnpm@9.7.1 install
```

不要使用其他 pnpm/npm 版本重新生成 lockfile。

### 12.2 运行 Node/Vitest 前

```bash
corepack pnpm@9.7.1 rebuild better-sqlite3
```

这会准备当前 Node ABI。若测试提示原生模块 ABI 不匹配，先确认最近是否执行过 Electron 打包，不要把 ABI 错误误判为业务测试失败。

### 12.3 Electron 构建或打包前

```bash
corepack pnpm@9.7.1 exec electron-builder install-app-deps
```

这会重新准备 Electron ABI。Node 测试与 Electron 打包之间需要明确的重建顺序，不能假设同一个 `.node` 文件同时兼容两者。

### 12.4 postinstall 脚本

如果后续新增自动重建脚本，必须单独审查：

- 是否重复执行 `electron-builder install-app-deps` 和 `@electron/rebuild`。
- 是否在所有平台使用正确 Electron 版本和架构。
- 失败是否返回非零退出码并记录明确日志。
- 是否会让安装后无法直接运行 Node 测试。
- CI、开发环境和正式打包的 ABI 目标是否一致。

## 13. 验证顺序

### 13.1 TypeScript

```bash
corepack pnpm@9.7.1 typecheck:node
corepack pnpm@9.7.1 typecheck:web
```

### 13.2 定向测试

先运行本次改动直接相关的测试：

- 数据库迁移
- 代理 payload、设置/关闭/重试/恢复
- 代理分组、检测历史和绑定
- 媒体扫描
- 随机机型分配
- IPv6 地址
- 自定义场景安装、配置和进程

定向测试通过后再运行全量：

```bash
corepack pnpm@9.7.1 exec vitest run
```

如果全量存在官方基线失败：

1. 确认失败涉及的源码和测试相对新 `master` 是否有差异。
2. 必要时在干净官方 worktree 中复现。
3. 只有证据充分时才能标为官方基线。
4. 新增失败必须修复，不能借用“官方也失败”掩盖回归。

### 13.3 vmos_scripts

在 `vmos_scripts/` 目录执行：

```bash
python -m compileall -q bilibili common_helper vmos_helper
python -c "from pathlib import Path; from bilibili.quiz.helper import load_config; load_config(Path('bilibili/quiz/config.template.yaml'))"
python -m unittest discover -s tests -v
python tools/build_scene.py bilibili/quiz
```

如果修改了登录场景，还要构建和运行登录场景相关测试。最终确认生成包不含敏感和临时文件。

### 13.4 生产构建

```bash
corepack pnpm@9.7.1 build
corepack pnpm@9.7.1 build:unpack
```

Windows 解压 `winCodeSign` 需要创建符号链接权限。正式解决方式是启用开发者模式、授予权限或在具备权限的 CI 构建。仅为诊断使用的“跳过签名/可执行文件编辑”参数不能作为正式发布验证。

### 13.5 真实设备验证

自动化测试不能替代真实 CBS/云机验证，至少覆盖：

- 库代理与自定义代理各一次。
- 标准/增强模式互切。
- 代理设置、关闭、重启恢复和批量部分失败。
- 中转代理绑定统计。
- IPv4、IPv6 或域名主机中的实际部署类型。
- 上传、安装和媒体扫描。
- 随机机型与手动导入 ADI。
- 自定义场景启动、停止和资源 Hook。

## 14. 暂存、提交与推送

### 14.1 暂存前

```bash
git status --short
git diff --stat
git diff --cached --stat
```

逐项确认文件归属。不要把其他任务、用户改动、构建产物、调试日志或临时文件混入。

### 14.2 只暂存明确路径

禁止使用：

```bash
git add .
git add -A
```

应按确认过的文件或模块显式暂存：

```bash
git add -- <路径1> <路径2>
```

暂存后检查：

```bash
git diff --name-only --diff-filter=U
git diff --cached --check
git diff --cached --stat
git status --short
```

### 14.3 提交

提交信息使用中文，例如：

```bash
git commit -m "feat: 基于 2.3.0 合并二次开发功能"
```

确认它是双亲合并提交：

```bash
git show --no-patch --format="commit=%H%nparents=%P%nsubject=%s" HEAD
```

### 14.4 推送新二开分支

```bash
git push -u origin fix-master-2.3.0
```

推送后确认本地与远端 SHA 一致，再创建 Pull Request。PR 中必须列出：

- 官方基线提交
- 保留和删除的二开能力
- 数据库版本与迁移路径
- 实际通过的测试和构建
- 官方基线失败
- 未完成的真机验证
- 已接受风险和产品决策

## 15. 回滚方案

### 合并提交前

```bash
git merge --abort
```

### 合并提交后但尚未推送

优先创建备份分支后再处理，不直接执行破坏性 reset。确认没有其他改动时，可重新从新官方 `master` 创建目标分支。

### 已经推送

- 已协作使用的分支优先通过新提交修复或 `git revert -m 1 <合并提交>` 回退。
- 不擅自重写其他人已经拉取的分支历史。
- 确需重写时，先确认协作者状态，再使用 `--force-with-lease`。

## 16. 禁止事项

- 禁止在未备份时强制重置含独有提交的 `master`。
- 禁止向官方 `upstream` 推送。
- 禁止全局选择 `theirs` 让旧二开覆盖官方。
- 禁止整文件照搬旧页面而不检查官方新增能力。
- 禁止合并未知版本的二进制资源。
- 禁止只提升数据库版本号但不提供旧库迁移。
- 禁止在桌面端根目录安装 `vmos_scripts` Python 依赖。
- 禁止因构建环境权限问题修改正式签名策略并宣称正式构建通过。
- 禁止使用不同包管理器版本随意重写 lockfile。
- 禁止把未运行的测试写成通过。
- 禁止暂存或删除来源不明的工作区改动。

## 17. 每次官方更新的完成清单

- [ ] 已 fetch `origin` 和 `upstream`。
- [ ] 已备份旧二开分支和未提交改动。
- [ ] 本地/远端 `master` 与 `upstream/master` SHA 一致。
- [ ] 新二开分支从新官方 `master` 创建。
- [ ] 已审查官方新增功能，形成保留/删除/迁移表。
- [ ] 官方结构和二进制资源未被旧二开覆盖。
- [ ] 数据库迁移覆盖官方旧库和二开旧库。
- [ ] 代理、云机、扫描、IPv6、场景和产品隔离已专项审查。
- [ ] 无未解决索引和冲突标记。
- [ ] TypeScript 类型检查通过。
- [ ] 定向测试通过。
- [ ] 全量测试失败已逐项归因。
- [ ] `vmos_scripts` 测试和场景构建通过。
- [ ] Electron 生产构建通过。
- [ ] 正式解包/安装包在具备权限的环境构建通过。
- [ ] 真实设备关键链路已验证或明确标为未验证。
- [ ] 暂存区没有其他任务和临时文件。
- [ ] 合并提交父节点、分支和远端 SHA 已核对。
- [ ] PR/发布说明记录了基线、功能、验证和剩余风险。

## 18. 本次 2.2.5 合并参考结果

本次实际结果可作为下次升级的核对样例：

```text
官方 master / tag 2.2.5：08f278426c049cd7091dac7fb55461a1b999c3cf
旧二开 fix-master：       89423eb540898f619d85390914db1f8adee14258
新分支：                  fix-master-2.2.5
合并提交：                46e8f273d29ac3477c76e6ac094c88e57bd17f66
```

最终 `master`、`origin/master`、`upstream/master` 均指向 `08f27842`；新二开分支以官方提交为第一父节点，以旧二开分支为第二父节点。下次升级应继续保持这一拓扑和职责划分。

