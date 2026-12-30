# 固定工作树槽位操作手册

## 1. 项目配置摘要

| 配置项 | 当前值 |
| --- | --- |
| 项目标识 | `godot-ai-mcp` |
| 开发基线 | `enhanced`，合并目标为 `origin/enhanced` |
| 远程 | `origin`（`gethtitan/godot-ai-mcp`）。`upstream` 用于同步上游 |
| 槽位容器 | `E:\GodotPro\godot-ai-mcp-slots` |
| 当前槽位 | `slot-01`、`slot-02`、`slot-03`。全满时可按需递增编号 |
| 外部临时区 | `E:\GodotPro\godot-ai-mcp-temp\<task-slug>`。合回并验收后仅清理该任务的临时子目录 |
| 外部长期资产区 | `E:\GodotPro\godot-ai-mcp-assets`。永久保留，禁止自动清理 |

### 受保护资产清单

| 分类 | 相对路径 | 来源或生成方式 | 进场必检 |
| --- | --- | --- | --- |
| 槽位内插件联接（Junction） | `tests/godot/addons/godot_ai` | 指向同一槽位的 `plugin/addons/godot_ai`，让测试工程加载该槽位的插件 | 是 |
| 共享只读资产（Junction） | 当前无 | 有新增需求时，按[异常处理参考](worktree-reference.md)核对 | 否 |
| 槽位独立配置（Copy） | 当前无 | 按实际需要独立复制 | 否 |
| 槽位独立热缓存（Warm Cache） | `.godot/`、`.venv/`、`__pycache__/`、`.pytest_cache/`、`.hypothesis/`、`.ruff_cache/`、`dist/` | 由工具生成，留在各自的槽位。禁止共享联接和使用 `git clean -fdx/-fd` 清理 | 否 |

### 按需依赖对齐与基线校验

- 仓库未跟踪锁文件。Python 依赖以 `pyproject.toml` 为准。槽位缺少环境时运行 `uv venv .venv`。首次安装或 Python 依赖变化时运行 `uv pip install -e ".[dev]" --python .venv\Scripts\python.exe`。
- Godot 工程配置或插件资源变化时按需重新导入对应槽位的工程，保留该槽位的 `.godot/` 缓存。
- 基线校验从使用中的槽位根目录运行 `python -B -m unittest discover -s tests/router`。修改 Router 或合并上游后，按[增强版测试清单](router/testing/README.md)另跑完整自动化验收。

## 2. 状态与任务分支

| 状态 | 判定 |
| --- | --- |
| 空闲 | `git branch --show-current` 和 `git status --porcelain` 均无输出 |
| 占用 | 当前有任务分支 |
| 异常 | 分离 HEAD 下有未提交改动，或发现未完成的 Git 操作。跳过该槽位并查阅[异常处理参考](worktree-reference.md) |

独立任务使用 `feat/<short-desc>` 或 `fix/<short-desc>`。执行 `/implement-spec` 时，集成分支用 `spec/<feature-slug>`，单票分支用 `feat/<feature-slug>/<NN>-<short-slug>` 或对应的 `fix/`。

## 3. 认领、集成和归还

### 3.1 认领槽位

先查阅[上游维护指南的 Worktrees 章节](../AGENTS.upstream.md#worktrees)。在干净的主工作树对齐 `enhanced`，用 `git fetch origin` 后运行 `git merge --ff-only origin/enhanced`。分叉时先处理集成问题。使用 Spec 集成分支时，从当前 Spec 基线切任务分支。

```powershell
$slot = 'E:\GodotPro\godot-ai-mcp-slots\slot-01'
git -C $slot branch --show-current
git -C $slot status --porcelain
# 上述两条均无输出后，将示例分支名替换为实际任务分支
git -C $slot switch -c feat/task-name enhanced
```

核对当前分支、工作区状态及第 1 节的进场必检项。池满时，从主工作树用 `git worktree add --detach "<下一个槽位的绝对路径>" enhanced` 按连续编号扩容，并按第 1 节建立对应的插件联接。

需要操作编辑器时，认领后按 [Router 使用指南](router/02-Router功能与使用.md)绑定目标槽位。Codex 或 OpenCode v2 使用例如 `workspace_bind(workspace="slot-01")`，核对分支、编辑器 PID 和状态。切换或归还前调用 `workspace_release()`。

### 3.2 串行集成和归还

在任务槽位提交改动并报告验证结果。在主工作树按增强版流程将任务分支串行集成到 `enhanced`，或先集成到本次 Spec 分支，然后执行基线校验。通过 PR 时目标为 `origin/enhanced`。

确认任务提交已集成、槽位干净、该会话已释放 Router 绑定后执行：

```powershell
git -C $slot status --porcelain
# 确认无输出后归还
git -C $slot switch --detach enhanced
```

确认当前分支与工作区状态均无输出。按需用 `git branch -d <task-branch>` 删除已合并分支，保留需要继续引用的探索分支。使用过外部临时区时，由主会话在验收后确认并清理该任务子目录。

## 4. 并行任务交接

- 分配时写明槽位绝对路径、任务分支、允许修改的文件或模块、验证命令及对应的任务临时目录。
- 修改前用 `git rev-parse --show-toplevel` 核对槽位路径。比较 `git rev-parse --absolute-git-dir` 与 `git rev-parse --path-format=absolute --git-common-dir`，确认两者不同，再核对任务分支、工作区和进场必检项。
- 仅提交任务边界内的修改。交付时写明槽位和分支、提交哈希、工作区状态、实测结果及待清理的任务目录。由主会话串行集成。

## 5. 工作流覆盖

`/implement-spec` 和并行开发复用本仓库的固定槽位。任务结束后切回分离的 `enhanced`，槽位和本地缓存长期保留。禁止使用 Codex 创建临时工作树或执行 `git worktree remove`、`git worktree prune`。

槽位出现未完成的 Git 操作、残留锁、缺失资产或 `prunable` 登记时，停止修改并查阅[异常处理参考](worktree-reference.md)。
