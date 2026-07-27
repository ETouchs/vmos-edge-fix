# 项目协作规则

## 项目性质与改动原则

- 本项目是 fork 项目，后续需要合并主分支代码。
- 非必要不要进行整体逻辑优化；即使发现代码存在不规范之处，也不要擅自调整。
- 所有改动应遵循最小化原则，只修改完成当前任务所必需的内容，避免扩大改动范围和增加后续合并冲突。

## 独立模块

- `vmos_scripts/` 是随主仓库管理的独立 Python 模块，不属于 Electron 桌面端的构建流程。
- 修改 `vmos_scripts/` 时，必须同时遵守 `vmos_scripts/AGENTS.md`；安装依赖、运行脚本和执行验证均以 `vmos_scripts/` 为工作目录。
- `vmos_scripts/` 使用独立的 `requirements.txt`，其 Python 依赖不得并入桌面端的 `package.json`。

## 逻辑链路文档

- `docs/逻辑/` 用于存放各条功能链路可能涉及的完整逻辑链路、实现原理和关键调用关系。
- 当用户主动要求查询某个逻辑时，应梳理该逻辑的完整链路，并将结果写入 `docs/逻辑/` 下对应的文档。
- 涉及 IPv6 网络兼容的逻辑，均需同步补充到 `docs/逻辑/ipv6相关支持项.md`。
- 未经用户明确要求，不需要主动为其他逻辑补充链路文档。

## API 参考文档

- Container API：主机管理、实例生命周期、应用安装、文件操作。对应 `docs/api/vmos-container-api.txt`。
- Android Control API：Android 系统控制、输入模拟、权限管理、传感器控制。对应 `docs/api/vmos-control-api.txt`。
- JavaScript SDK：Web/桌面应用集成、实时视频流、远程控制。对应 `docs/api/vmos-javascript-sdk.txt`。
- 后续任务涉及上述能力时，应优先查阅对应 API 文档。
