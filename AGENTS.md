# Godot AI MCP 增强版维护指南

本仓库维护 Windows 上的 Godot 4.8 增强版。开发从 `enhanced` 切出 `feat/*` 或 `fix/*`，合并目标为 `origin/enhanced`。`main` 只用于同步上游。

- **修改原生插件或 Python 后端、使用工作树、提交代码或处理 PR 时**，先查[上游维护指南](AGENTS.upstream.md)对应章节。增强版的分支、版本、路由与发布规则以本页为准。
- **同步上游时**，按[增强版开发方案](docs/router/01-增强版开发方案.md)选定版本。将上游的 `AGENTS.md` 原样更新到 `AGENTS.upstream.md`，保留本页作为增强版入口。

## 操作编辑器

按 [Router 使用指南](docs/router/02-Router功能与使用.md)绑定目标工作树。`main` 表示主工作树，槽位填写已认领的 `slot-NN`。核对分支、编辑器 PID 和状态，省略 `session_id`。结束或切换工作树前释放绑定。

- **Codex 与 OpenCode v2** 每个会话调用一次 `workspace_bind(workspace="main")`，结束时调用 `workspace_release()`。OpenCode 使用项目级 `godot-ai` 入口，按客户端自动传递的会话 ID 分流。
- **DeepSeek Harness 桌面版** 先用 `workspace_projects()` 核对路径，再调用 `workspace_bind(project="项目名", workspace="main")`。后续调用和释放都传本会话的 `binding_id`。
- **运行中**（`playing`）可查询游戏、截图或停止游戏。**无场景**（`no_scene`）可用 `scene_open` 打开首个场景。超时先核对实际结果，避免重复写入。

## 验证增强版

1. **选择专项或规划后续测试时**，先读[测试清单与运行方式](docs/router/testing/README.md)。用独立测试工程验证插件与路由，保留日常游戏项目和工作树。
2. **修改 Router 或合并上游后**，从仓库根目录运行 `python -B -m unittest discover -s tests/router`，再运行[自动化测试入口](script/test-enhanced.py) `python -B script/test-enhanced.py`。确认五组全部通过，`report.json` 中 `completed` 为 `true`、`cleanup_errors` 为空。改动长测试处理器时保留 `test_run_checkpoint`，用长用例验证连接保持到结果返回。
3. **排查回归或补齐工具覆盖时**，对照[第一阶段验收报告与逐工具覆盖表](docs/router/testing/phase-1.md)。分别报告接口检查、模拟转发和真实调用结果，列出失败及未覆盖项。

## 安装与发布

- **修改客户端配置时**，按[安装与升级指南](docs/router/INSTALL.md)验证重复安装无变化。Codex 与 OpenCode v2 由 `install.py` 合并项目配置，保留其他 MCP 和用户配置。测试 Harness 安装器时将 `DSH_HOME` 指向临时目录。
- **发布时**，保持官方在线更新关闭。用 `script/custom-release.py` 打包，核对 ZIP 中的 `addons/godot_ai/`、`addons/godot_ai_router/` 和 Router 的 `.gdignore`，再在空白项目验证绑定和释放。

## Worktree Pool

- **启用条件与手册指针**：仅在需要建立 worktree 或多代理并行修改时——即运行 `/implement-spec`、派发并行写代码子代理、或用户要求隔离开发（以及处理槽位异常）——先读 [docs/worktree-playbook.md](docs/worktree-playbook.md)（异常恢复见 [docs/worktree-reference.md](docs/worktree-reference.md)）。
- **生命周期与技能覆盖**：固定槽位永久保留，归还用 `git switch --detach enhanced` 替代删除；**严禁 `git worktree remove` / `prune`**。
- **未跟踪资产护栏**：保留槽位内本地插件、配置与热缓存，变更只经当前分支 commit 交付（严禁 `git clean -fdx`、`git clean -fd`、`git stash`、`git config --local`）。

## Agent skills

### Issue tracker

议题和规格记录在 `gethtitan/godot-ai-mcp` 的 GitHub Issues。见 [议题跟踪](docs/agents/issue-tracker.md)。

### Triage labels

分流时使用五个默认状态标签。见 [分流标签](docs/agents/triage-labels.md)。

### Domain docs

本仓库使用单一领域文档布局。见 [领域文档](docs/agents/domain.md)。
