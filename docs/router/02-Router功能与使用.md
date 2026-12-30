# Godot AI Router 功能与使用

本文对应增强分支第二阶段，配套 Godot 4.8 和 Godot AI 4.6.2。先读 [安装说明](INSTALL.md)。后续计划见 [增强版开发方案](01-增强版开发方案.md)。

## 一次调用如何找到编辑器

```text
Codex 线程或 OpenCode v2 会话
  → 项目级 Router（按客户端和会话标识查绑定，校验工作树）
  → godot-ai attach（带上匹配的 session_id）
  → 共享后端（HTTP 8001、WebSocket 8002）
  → 对应项目路径的 Godot 编辑器
```

Router 按 MCP 连接运行，不额外监听端口。每个工作树通过 Git 持有同一套代码和配置，运行时按需启动编辑器。10 个槽位不意味着常驻 10 个编辑器。

| 数据 | 范围 | 用途 |
|---|---|---|
| 线程绑定、锁、托管进程记录及启动日志 | 同一仓库各工作树共享 | 放在 Git 公共目录的 `godot-ai-router/` 下，绑定表为 `leases.db` |
| 会话缓存、后台刷新任务 | 每个 Router 进程独立 | 加速已核实的托管会话 |
| Godot 导入缓存 | 每个工作树独立 | 保留各自的 `.godot/`，避免交叉覆盖 |

## 日常使用

OpenCode v2 从工作树根目录启动，使用 `opencode debug config` 核对项目的 `mcp.servers.godot-ai`。每个新对话独立绑定。使用 Code Mode 时通过 `tools["godot-ai"]` 调用下方工具。安装命令见[安装说明](INSTALL.md)。

在可信工作树根目录运行 `codex mcp get godot-ai --json`，确认入口为 `python -B addons/godot_ai_router/router.py`。依赖 Windows、Git、Python 3.11–3.14、匹配的本地候选后端、Godot 4.8 和已启用的 Godot AI 插件。实测 Codex CLI 0.178.0 启动时需追加 `--enable mcp_2026_07_28`。编辑器路径可用环境变量 `GODOT_AI_EDITOR` 覆盖，指向编辑器本体。后端和本机启动缓存的安装方法见[安装说明](INSTALL.md)。

以下是 MCP 调用示例。每个线程首次操作编辑器前绑定一次。先检查 `branch`、`editor_pid` 和 `readiness`。下面的测试示例需要 `ready`。其他状态按以下规则处理，验收步骤见[增强版测试清单](testing/README.md)。

- `playing` 时可直接查询运行状态、调用 `game_manage` 或 `editor_screenshot(source="game")`。写入限制由后端判断。修改场景前先调用 `project_manage(op="stop")`。
- `no_scene` 时可调用 `scene_open` 打开第一个场景。两种状态下 Router 都会返回实际状态。
- `importing` 时继续等待扫描结束。最后一个绑定释放时，如果托管编辑器仍在运行游戏，会先停止游戏，再退出编辑器。外部编辑器和还有其他绑定的编辑器不受影响。

```text
workspace_bind(workspace="main")
test_run(test_name="<游戏项目中的测试名>", verbose=true)
test_manage(op="results_get", params={verbose:true})
workspace_release()
```

`main` 表示主工作树，包括主工作树临时使用集成分支的情况。子代理必须独立绑定分给自己的工作树。例如已按 游戏项目槽位手册 认领 `slot-01` 后，将第一行换成 `workspace_bind(workspace="slot-01")`。换工作树前先释放。

| 调用 | 行为 | 需要核对 |
|---|---|---|
| `workspace_bind` | 优先复用匹配的编辑器，缺失时启动无头编辑器 | `managed=true` 表示路由器托管，外部编辑器为 `false` |
| `workspace_status()` | 查询当前线程绑定和编辑器实时状态，不启动进程 | 绑定、分支、PID、就绪状态 |
| `workspace_restart()` | 重启独占的托管编辑器 | 有其他绑定或使用外部编辑器时拒绝自动重启 |
| `workspace_release()` | 解除本线程绑定，最后一个绑定释放时尝试关闭托管编辑器 | `remaining` 是其他绑定数，`stopped` 表示是否实际关闭 |
| `session_manage(op="list")` | 可在未绑定时列出会话，清空当前进程的会话缓存 | 检查路径、PID、就绪状态及是否存在重复会话 |

截图和画面验收前先打开对应工作树的图形编辑器。修改预加载依赖后先重启编辑器，外部编辑器需手动重启。测试结果要核对命中、失败、跳过及运行完整性。`results_get` 只回读最近一批，具体测试名和验收批次由游戏项目定义。

## 工作树和线程隔离

- Codex 使用 `threadId`，OpenCode v2 使用 `_meta["ai.opencode/sessionID"]`。Router 给 OpenCode 的绑定键加上 `opencode:` 前缀。标识缺少或冲突时拒绝项目操作。不要用父线程 ID、上一次绑定或全局活动编辑器代替。标识只用于分流。
- 默认按路径约定筛选已登记槽位。例子为 `D:\Projects\demo-slots\slot-01`。槽位编号为至少两位数字，没有固定数量上限。新增标准路径的槽位在认领后可按名称绑定。绑定时按 Git 登记信息发现工作树，可显式配置容器和历史路径。
- 校验项目文件、Git 根目录、公共目录和分支。处于 detached HEAD 的空闲槽位不能绑定。每次转发复核工作树指针、HEAD 和最近一次 checkout，未变化时复用已验证路径。归还后即使再次使用同名分支，旧绑定也失效。
- 同一工作树的操作串行，不同工作树可以并行。按项目绝对路径唯一匹配会话，出现重复匹配时停止转发。
- 调用方省略 `session_id`。Router 隐藏全局 `session_activate`，阻止直接退出编辑器。代理范围是 MCP 工具，未代理资源和提示模板。当前保留上游工具的原始返回结果。

## 会话缓存和后台刷新

缓存只保存已确认的托管会话。命中时还要核对 PID 与进程创建时间。外部编辑器每次查实时列表。绑定、状态、重启、释放都会丢弃目标工作树的缓存。

| 时间条件 | 当前行为 |
|---|---|
| 每轮等待 1.5 秒 | 单个后台任务查询一次共享列表，检查本进程所有活跃工作树。实际间隔还包括查询耗时 |
| 距最近确认达到 3 秒 | 前台调用不能再使用旧缓存，重新查找会话 |
| 距最近使用达到 12 秒 | 在刷新或下次访问时移除该项。没有活跃项时后台任务结束 |

闲置只清缓存，保留绑定和编辑器。下一次调用重新查询，确认就绪后恢复缓存。后台遇到重复、离线、未就绪、查询失败或会话身份变化时丢弃缓存。旧刷新结果不能恢复已释放的会话。命令失败或重载插件也会使对应缓存失效。

### 为什么有时会看到 importing

[插件的扫描状态判断](../../plugin/addons/godot_ai/connection.gd) 同时考虑文件系统扫描、资源导入以及扫描完成信号。只扫描文件也可能报告 `importing`。因此即使 PID 没变，Router 仍可能丢弃缓存。

本机验证时关闭了 Godot 编辑器的“失去焦点时导入资源”和“失去焦点时保存”。单独开关前者的临时项目对照实验中，开启后空闲时约每 0.5 秒扫描一次，关闭后在观察期内未见周期扫描。没有证据表明保存设置有同样影响。关闭后台导入后，外部修改是否及时生效仍需按脚本和资源类型验证。

### 这次原型实测的边界

| 场景 | 观察结果 |
|---|---|
| 主项目外部图形编辑器 | 约 27 秒采样 120 次，全部就绪。该场景不使用托管缓存 |
| 同一提交的临时副本，预导入并恢复首个房间场景后 | 无头编辑器连续 24 次状态调用均无需额外前台会话查询，23 次后台检查均为就绪 |
| 闲置恢复 | 等待 14 秒后缓存为空，刷新任务停止。随后两次调用分别查询 1 次、0 次 |
| 新副本首次冷启动 | 一次在 90 秒内未获得就绪会话。预导入并恢复场景后通过，具体原因未定位 |

这些是本机短时样本。不能据此保证其他机器、持续编辑资源或多槽位并发下的命中率。新项目验收应单独测试第一次启动。

## 常见故障

| 现象 | 先做什么 |
|---|---|
| 绑定超时 | 先查 `workspace_status()`，再查会话列表、项目路径、插件启用状态、端口及启动日志。绑定记录可能已经建立 |
| 同一路径有多个编辑器 | 核实要保留的编辑器，消除重复后再绑定 |
| 命令超时或中断 | 核对场景、文件或最近测试结果。Router 不自动重放命令，避免重复写入 |
| 编辑器异常退出 | 普通工具报告离线，不自动启动替代实例。手动重开原工程，或显式 `workspace_bind(workspace="原工作树")` 启动托管实例，然后核对 PID、分支及场景 |
| 工作树被重新分配 | 核对任务归属，停止使用旧绑定，按新分配重新绑定 |
| 代理意外退出 | 优先恢复原线程释放。无法恢复时按下方步骤处理 |
| 修改 Router 后行为没变 | 已运行的 MCP 进程可能仍加载旧代码。重新连接 MCP 后再验证 |

写入后回执丢失会返回 `TRANSPORT_OUTCOME_UNKNOWN`，并标记 `retryable=false`。先用同一工作树的 `scene_get_hierarchy`、`node_get_properties`、`filesystem_manage(op="read_text")` 或 `test_manage(op="results_get")` 回读。确认实际结果后再决定是否重做。Attach 退出时重新连接 MCP；工作树分配未变时原绑定仍保留，不会改投其他编辑器。

只读查看绑定记录的命令如下。

```powershell
python -B addons/godot_ai_router/recover.py
```

仅在确认原会话已结束、核实完整分支名且准备归还槽位时，由主代理执行以下命令。替换两个占位符，不要批量释放。OpenCode 使用列表中的完整标识，保留 `opencode:` 前缀，恢复脚本会读取项目的 OpenCode 配置。

```powershell
python -B addons/godot_ai_router/recover.py --release "<线程ID>" --branch "<完整分支名>"
```

## 代码索引和回归检查

| 入口 | 查看内容 |
|---|---|
| [router.py](../../plugin/addons/godot_ai_router/router.py) | 工具过滤、绑定和命令转发 |
| [workspaces.py](../../plugin/addons/godot_ai_router/workspaces.py) | 槽位定位、Git 校验、绑定数据库与锁 |
| [editors.py](../../plugin/addons/godot_ai_router/editors.py) | 会话匹配、进程归属、启动与停止 |
| [session_cache.py](../../plugin/addons/godot_ai_router/session_cache.py) | 缓存命中、失效和后台刷新 |
| [transport.py](../../plugin/addons/godot_ai_router/transport.py) | stdio 通信、请求转发、取消与超时 |
| [recover.py](../../plugin/addons/godot_ai_router/recover.py) | 异常绑定恢复 |
| [test_router.py](../../tests/router/test_router.py) | 路由回归测试 |

在增强版源码仓库根目录执行以下检查。首版基线有 24 项 Router 单测。修改插件或启动流程时，还要验证真实编辑器冷启动、双槽位隔离、长测试保活、闲置恢复及最后释放。

```powershell
python -B -m unittest discover -s tests/router
ruff check
```
