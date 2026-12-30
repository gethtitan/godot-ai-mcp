# Godot 4.8 增强版测试清单

范围为 Windows、Godot 4.8、增强版插件、Router 和安装配置指定的 Python 后端。主工程和槽位都由测试程序在新的临时目录中创建。无需打开日常项目，也不会运行游戏业务回归。

## 运行方式

在增强版仓库根目录用 PowerShell 运行。需要 Python 3.11–3.14、Git、uvx 和 Godot 4.8 图形编辑器可执行文件。第一次使用 uvx 需要联网。测试以无头模式启动编辑器，游戏截图时会启动测试游戏。

```powershell
$env:GODOT_AI_EDITOR = "D:\Tools\Godot_v4.8-stable_win64.exe"
python -B -m unittest discover -s tests/router
python -B script/test-enhanced.py
```

把示例路径换成本机编辑器路径。脚本会检查版本，拒绝其他版本。默认按顺序跑完五组，遇到异常停止，退出码非零。单独复跑某组可用 `python -B script/test-enhanced.py --suite states`。可选值为 `catalog`、`baseline`、`states`、`isolation`、`recovery` 和 `all`。

每次运行会打印独立的 `%TEMP%\godot-enhanced-…` 目录。项目、日志和 `report.json` 保留在该目录，便于复查。使用独立的 Godot 配置、用户目录、Harness 登记表和动态端口，复用 uv 包缓存。两个槽位只属于测试专用的 Git 仓库。故障注入只终止本次测试自己创建的进程。

## 本期验收

候选插件 ZIP、本地 wheel 与三款真实 CLI 的范围、取证和限制见
[候选包与真实客户端验收](mcp2026-candidate.md)。

MCP 2026-07-28 的整合结果、逐段协议证据和覆盖边界见
[集成回归记录](mcp2026-regression.md)。

### MCP 2026-07-28 动态目录与订阅

运行 `.venv\Scripts\python.exe -B -m pytest tests/integration/test_catalog_subscriptions.py`。
专项在真实 TCP HTTP 后端、Attach stdio、Router 和 ProjectHub 两个入口验证
订阅确认、新增、移除、刷新、并发订阅、单方关闭后其他订阅继续与重新订阅。
使用 SDK 客户端和独立记录型服务，不启动日常游戏工程，也不代表三款桌面客户端验收。
`tests/router/test_catalog_modern.py` 验证直接调用、仅读一页、并发翻页和移除后的拒绝。
调用权限从后端当前完整目录判定，不依赖客户端先完成列举；重复游标明确失败。

### MCP 2026-07-28 最小调用链

在本仓库安装本地源码依赖后，使用同一个虚拟环境运行：

```powershell
$env:GODOT_AI_EDITOR = "E:\Godot_v4.8-stable_win64.exe\Godot_v4.8-stable_win64.exe"
.venv\Scripts\python.exe -B script/test-mcp2026.py
```

脚本从独立空白工程冷启动，使用本地源码 Attach 和后端，依次发现服务、
绑定主工作树、读取场景树、与直连会话核对 PID 和根节点、通过 ProjectHub
核对同一编辑器、执行一个真实 `test_run`，最后释放所有绑定。
输出目录内的 `modern-report.json` 应有 `completed: true` 和空的
`cleanup_errors`。`protocol.jsonl` 逐段记录客户端到 Router、Router 到 Attach、
Attach 到 HTTP 的版本、方法和结果，不记录令牌、应用绑定或工具参数。
三个边界必须都是 `2026-07-28`，没有 `initialize`。

该脚本使用独立 stdio 测试客户端，验证的是新版链路和真实 Godot 行为；
Codex、OpenCode、Harness 桌面客户端的实际版本和启动配置仍需分别验收。
完整五组验收可显式设置 `GODOT_AI_TEST_LOCAL_BACKEND=1`，让所有模拟客户端
使用当前虚拟环境的源码后端，避免测试已发布的旧版 uvx 包。

长任务专项见[长任务、进度与取消](long-calls.md)。

见[首次验收结果和逐工具覆盖表](phase-1.md)。

- [x] **原生直连对照**（`baseline`）。原生客户端指定准确的 `session_id`，Codex 入口按 `threadId` 绑定。核对同一编辑器的 PID、版本、场景、状态和节点树。两条路径分别创建节点，保存后从双方读取场景树并检查磁盘。
- [x] **全部工具接口**（`catalog`）。从原生 MCP 分页获取工具目录。对两个入口逐项比较名称、输入结构、必填参数、输出结构和注解。只允许预期的路由字段与本地管理工具差异。对每个可转发名称，使用记录请求的模拟后端核对会话注入、嵌套参数、返回值和调用次数。拒绝手传会话、无效绑定和全局激活。
- [x] **编辑器状态**（`states`）。在同一编辑器关闭最后一个场景、通过两种入口重新打开场景。游戏运行时核对助手连接、状态、场景树、图像格式和写保护。调用暂停、恢复和停止，最后在游戏仍运行时释放。导入中的等待、缓存刷新和停止被拒绝由单元测试覆盖。
- [x] **项目、工作树和会话隔离**（`isolation`）。动态创建两个同名 `slot-01`，两个项目分别有 2D 和 3D 场景。四个编辑器承载两个 Codex 线程、两个 OpenCode 会话和三个 Harness 绑定。测试客户端读取安装器生成的 OpenCode 命令，以 MCP 2026-07-28 请求连接真实 Router，模拟与 Codex 同名的会话标识，反向绑定主工作树和槽位。七个绑定并发写入不同节点，用原生会话分别检查四棵树和保存文件。报告记录客户端、身份标签、根节点、编辑器 PID 和每棵树的标记，不记录 binding_id。共享绑定释放后检查剩余会话。拒绝缺失、冲突、空值、跨客户端和伪造的 Hub 身份，以及手传 session_id、未知槽位、归还后的槽位和已释放的绑定。此处验证模拟客户端的新版请求，安装器配置及真实 OpenCode 客户端另行验收。
- [x] **异常恢复和回收**（`recovery`）。测试程序另启外部编辑器，确认 Router 不会重启或关闭它。让该编辑器异常退出，确认普通工具报告离线与重绑指引、不启动编辑器；显式重新绑定原工作树后核对新会话和托管重启。关闭最后一个场景后释放，核对后端会话、绑定表和托管记录无残留。

恢复组还会终止本次测试的后端，核对新后端实例复用原编辑器的 PID 与会话；再终止托管编辑器，显式重绑后核对新 PID、新会话和原场景。源码模式同时为插件配置本次 Python 解释器，防止插件自行启动已发布的旧后端。

写后断流专项运行 `python -m pytest tests/integration/test_router_recovery.py tests/integration/test_attach_bridge.py`。前者通过实际 Router/Attach stdio 和记录型后端验证写入后丢失回执、重连后原目标回读及最多执行一次；后者验证实际 HTTP/WebSocket 边界上的后端重启、断流和错误传播。记录型后端不代表真实 Godot 写入验收。

### 怎么看报告

`completed` 应为 `true`，`cleanup_errors` 应为空，完整运行应有五组通过。工具目录检查、模拟转发和真实编辑器调用分开统计。每个工具的 `successful_calls` 列出实际成功调用过的入口，未调用时为空。调用记录中的 `error: true` 也包含预期的拒绝操作，例如运行中写节点，是否符合预期由分组断言判断。定位问题先核对项目、工作树、PID、场景和同一会话的直连结果。任何一次串项目、误关外部编辑器或重复写入都应阻止交付。

Codex 和 Harness 使用真实 stdio 入口，测试程序模拟客户端发出请求。这里没有操作两个桌面应用的聊天界面。截图检查能否收到有效图像格式，画面内容需要单独验收。工具目录通过也不代表每一种业务操作都已实际执行。

## 后续清单

- [ ] **无头编辑器缩略图**。跟踪场景保存时的 `texture_2d_get` 空纹理错误。直连和经 Router 保存均可复现，详见首次验收结果。

- [ ] **工具行为覆盖**。按 `report.json` 补齐未实际调用的工具，再按每个 `op` 覆盖正常和错误路径。优先脚本、文件、资源、动画、UI、3D、物理、调试器和自定义工具。
- [ ] **更多真实编辑器状态**。触发持续导入、断点、脚本解析失败、助手连接失败、游戏主动退出。增加图形编辑器下的截图内容和输入回读，覆盖已有未保存修改。
- [ ] **真实客户端**。用 Codex 主会话、子代理和 Harness 桌面多对话复测跨回合绑定、桌面重启、同一槽位竞争、项目搬迁和取消登记。
- [ ] **缓存与生命周期**。测空闲恢复、刷新与重绑竞争、同一分支再次认领、PID 复用、缓存开关的性能差异。
- [ ] **异常与数据保护**。增加后端崩溃、Router 被中断、丢失写入回执、端口占用、残留绑定恢复和网络断开实测。
- [ ] **长任务**。分档验证保活、无进度告警、临界时间、超时、取消及部分结果。再评估异步任务接口。
- [ ] **安装升级**。源码 ZIP、Release、官方版迁移、重复安装、多项目升级和回退，检查用户配置及离线更新策略。
- [ ] **性能与压力**。长时间多编辑器运行，测 P95 延迟、内存、进程残留、错误路由和断连次数。按真实测量结果制定发布门槛。

Godot 4.8 的 [Autoload 撤销问题 #1](https://github.com/gethtitan/godot-ai-mcp/issues/1) 独立跟踪。本专项不会把其他失败自动归入该问题。
