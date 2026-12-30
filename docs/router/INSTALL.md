# Windows 安装与升级

## 快速上手

**Codex 与 OpenCode v2 每个项目安装一次，无需登记。DeepSeek Harness 桌面版每个 Windows 用户安装一次，每个项目再登记一次。** 三者都能自动发现工作树槽位，无需逐个登记。

### 1. 把插件复制到游戏项目

准备好 Godot 4.8、Git、Python 3.11–3.14 和 uv。游戏项目应在 Git 仓库根目录，且已有至少一次提交。

1. [下载 enhanced 源码 ZIP](https://github.com/gethtitan/godot-ai-mcp/archive/refs/heads/enhanced.zip)，解压后打开 `plugin/addons/`。
2. 把 `godot_ai` 和 `godot_ai_router` 两个文件夹完整复制到游戏项目的 `addons/` 下，保留 `.gdignore`。已有旧版请先看[升级和回退](#升级和回退)。
3. 先完成下方的本地后端和客户端安装，再在 Godot 的「项目设置 → 插件」中启用 **Godot AI**，然后打开并保存一个场景。

### 2. 安装匹配的本地 Python 后端

本次破坏性升级只支持 MCP **2026-07-28**。旧的 PyPI `godot-ai==4.6.2` 不包含本次候选改动，不能继续使用旧配置里的 `uvx --from godot-ai==4.6.2`。先将候选源码或 wheel 安装到项目外的独立环境；以下路径替换为实际候选源码和环境位置。

```powershell
uv venv "D:\Tools\godot-ai-2026"
uv pip install --python "D:\Tools\godot-ai-2026\Scripts\python.exe" "D:\Downloads\godot-ai-mcp-candidate"
$backend = "D:\Tools\godot-ai-2026\Scripts\python.exe"
```

候选发布若提供 wheel，最后一个参数改为该 wheel 的完整路径。不要将后端环境建立在源码的临时工作树中。安装器的 `--backend-python` 默认使用运行安装器的解释器，写入配置时固定为绝对路径；该解释器必须已安装匹配后端。安装前会在隔离 Python 进程中检查新版后端模块，失败时停止且不改客户端配置。模块检查不替代下方的真实连接验证。

安装器同时把已验证解释器写入本工作树的 `.godot/godot-ai/backend.json`，供手工启动的编辑器独立启动后端。它是本机缓存，禁止提交或复制到其他机器；发布包不包含该文件。删除 `.godot`、移动后端环境或新建工作树后，在该工作树重新运行安装器。Harness 登记项目时也会写入该记录，换后端后需重新登记已有项目。插件缺少有效记录时明确提示安装，不再用 PyPI 4.6.2 自行回退；开发源码环境仍可使用自身 `.venv`。

### 3. 配置你使用的客户端

在游戏项目的主工作树根目录（能看到 `project.godot` 的目录）打开 PowerShell。只运行你使用的客户端对应的命令。

**Codex** 在每个新项目中运行一次，然后在该项目中新开 Codex 会话。

```powershell
python -B addons/godot_ai_router/install.py --backend-python $backend
codex --enable mcp_2026_07_28
```

**OpenCode v2** 在每个新项目中运行一次，然后从项目根目录启动 OpenCode。若同时使用 Codex，把 `opencode` 换成 `all`。

```powershell
python -B addons/godot_ai_router/install.py --client opencode --backend-python $backend
```

**DeepSeek Harness 桌面版** 首次使用时，先打开一次桌面端并完全退出，再运行以下安装命令。已安装过的用户直接跳到下一条登记命令。

```powershell
python -B addons/godot_ai_router/desktop.py install --backend-python $backend
```

**每个项目都要登记，包括第一个。** 把 `mygame` 换成唯一的项目名，保留末尾表示当前目录的 `.`。

```powershell
python -B addons/godot_ai_router/desktop.py add mygame .
```

首次登记后重新打开桌面端。以后接入新项目，复制并启用插件后，在新项目根目录运行 `add` 即可，无需重启。

### 4. 验证连接

在客户端新对话中发送下面这句话，确认返回的项目路径和场景正确。

> 请用 Godot AI Router 绑定当前项目的 main 工作树，查看编辑器就绪状态和当前场景，最后释放绑定。不要修改场景。

## 准备项目

适用于 Windows 上的可信 Git 项目。仓库需要至少一次提交（可用 `git rev-parse --verify HEAD` 检查）。主工作树根目录应同时包含 `.git` 目录和 `project.godot`。准备 Godot 4.8、Git、Python 3.11–3.14 和 uv，并按快速上手安装候选后端。后端使用固定的本地 Python 环境，不会通过 uvx 下载旧版。无需 GDA。

1. 下载 [enhanced 分支源码 ZIP](https://github.com/gethtitan/godot-ai-mcp/archive/refs/heads/enhanced.zip)，在项目外解压，进入 `plugin/addons/`。如果已有增强版发布包，直接进入包内的 `addons/`。Harness 需要 `godot_ai_router/desktop.py` 和 `project_hub.py`，旧包缺少这些文件时请用分支源码。
2. 将 `godot_ai` 和 `godot_ai_router` 两个目录并排放进每个游戏的 `addons/`，保留 Router 的 `.gdignore`。已有旧版时先按下方升级步骤备份。打开项目，在「项目设置 → 插件」启用 Godot AI，打开并保存一个场景。Router 由 Python 启动，无需在 Godot 中启用。
3. 从游戏根目录打开 PowerShell，检查环境。若有多个 Godot 版本，先把示例路径换成本机图形编辑器的完整路径，避开 `_console.exe`。

```powershell
git --version
python --version
uv --version
$env:GODOT_AI_EDITOR = "D:\Tools\Godot_v4.8-stable_win64.exe"
Test-Path $env:GODOT_AI_EDITOR  # 应返回 True
```

按需选择以下客户端。三种客户端可以同时使用。

## Codex 项目级配置

使用支持线程 ID 和 MCP 2026-07-28 的 Codex。实测 CLI 0.178.0 需显式追加 `--enable mcp_2026_07_28`；默认功能开关关闭。CLI 结果不代表 Codex 桌面 UI 已验收。上面的环境变量只影响当前 PowerShell 及其子进程。若需指定编辑器，请确保 Codex 也能读取该变量。默认依次查找 PATH、Program Files 下的 Godot 和脚本所在盘根目录。

```powershell
python -B addons/godot_ai_router/install.py --backend-python $backend --dry-run
python -B addons/godot_ai_router/install.py --backend-python $backend
codex mcp get godot-ai --json
```

核对命令指向 `addons/godot_ai_router/router.py`。脚本读取 Godot 4.8 的端口记录，缺省使用 HTTP 8642、WebSocket 9500。需要时在两次调用中都追加 `--port 8001 --ws-port 8002`，以实际编辑器设置为准。若已有同名配置，先核对预览，再给安装命令追加 `--replace`。脚本只修改项目的 `.codex/config.toml`，修改前备份已有文件到 Git 公共目录下的 `godot-ai-router/backups`。请另外核对用户级配置中是否有其他名称的直连入口。

在受信任的项目根目录新开 Codex 会话，调用 `workspace_bind(workspace="main")`，确认分支和 `readiness="ready"`，再调用 `workspace_status()`。结束时调用 `workspace_release()`。日常工具省略 `session_id`。

## OpenCode v2 项目级配置

Windows CLI v2.7.0 的配置 schema 支持显式 `protocol: "2026-07-28"`，安装器固定该值；不使用 `auto` 或 `legacy`。需要客户端在每次工具调用时提供 `ai.opencode/sessionID`。与 Codex 共用本地后端版本、端口和工作树池。无需单独配置端口或注册项目。静态版本检查不代表已完成真实客户端验收。

```powershell
python -B addons/godot_ai_router/install.py --client opencode --backend-python $backend --dry-run
python -B addons/godot_ai_router/install.py --client opencode --backend-python $backend
opencode debug config
```

- 默认创建根目录的 `opencode.json`。已有配置时，识别根目录或 `.opencode/` 下的 `opencode.json`、`opencode.jsonc`。若同时存在多份，安装器会停止，避免修改被覆盖的配置。保留其他服务和条目外的注释。
- 核对 `mcp.servers.godot-ai` 的命令指向 `addons/godot_ai_router/router.py`。迁移同名入口前检查预览，再追加 `--replace`。替换会重写该条目，保留本地服务的环境变量、自定义超时等独立设置。原文件备份在 Git 公共目录的 `godot-ai-router/backups`。配置输出可能包含私密信息，请勿原样公开。
- `--client all` 只配置 Codex 和 OpenCode。无参数仍只安装 Codex。端口覆盖参数与 Codex 一致。安装后从工作树根目录打开新会话，避免启动命令中的相对路径失效。
- 首次下载后端可能比第一次模型请求慢。若工具尚未出现，请等待连接完成，再在同一会话中检查。单次 `opencode mcp list --standalone` 可能在服务就绪前退出。以实际调用 `workspace_bind(workspace="main")`、`workspace_status()` 和 `workspace_release()` 的结果为准。省略 `session_id`、`project` 和 `binding_id`。
- 实测 OpenCode v2.7.0 用持久 `serve` 进程等待 MCP 状态为 connected 后执行 `run --attach` 可完成真实验收。Code Mode 目录搜索可能截断匹配结果；精确调用 `tools["godot-ai"].scene_save({})`，不要据一次搜索缺项推断工具不存在。

## DeepSeek Harness 桌面版

每个 Windows 用户安装一次。先运行一次 Harness 桌面版，保存工作并完全退出。以下命令从**第一个游戏的根目录**运行。项目名 `mygame` 可自定，后续绑定使用同一名称。

```powershell
$tool = "addons/godot_ai_router/desktop.py"
python -B $tool install --backend-python $backend
python -B $tool add mygame .
python -B $tool list
```

确认输出中 `mygame` 对应当前游戏的绝对路径，然后重新打开 Harness 桌面版。要接入另一个游戏，先为它完成「准备项目」，再从第一个游戏目录运行以下命令，将路径换成第二个游戏的主工作树。无需再次安装或重启。

```powershell
python -B $tool add othergame "D:\Godot\othergame"
python -B $tool list
```

首次安装或升级后完全退出再打开桌面端。安装器将 Router 运行文件复制到 `%USERPROFILE%\.dsh\godot-ai-router`，备份并更新 `profiles/desktop/cordis.patch.yml`，设置了 `DSH_HOME` 时使用该根目录。无需额外启动 Web 服务。更换 Godot 可执行文件、后端 Python 环境或共享端口后，重新执行 `install --backend-python <绝对路径>`。

`install` 只更新共享入口和当前工作树的独立启动记录，不自动向登记表中的其他工程写文件。每次安装会逐项输出 `Re-register project: 名称 (路径)`。更换后端后，先关闭相关编辑器，核对每个路径仍是可信的主工作树，然后逐一执行下面的命令；不能仅重新登记当前项目。失效或不可信的登记用 `remove 名称` 移除。

```powershell
python -B $tool add mygame "D:\Godot\mygame"
python -B $tool add othergame "D:\Godot\othergame"
python -B $tool list
```

每次 `add` 都会重新检查 Git 主工作树和插件版本，写入该工程的 `.godot/godot-ai/backend.json`，成功后输出 `Verified editor backend: 名称 (路径) -> Python路径`。逐项核对均指向新的 `$backend`，再重启编辑器和 Harness，并按「验证与排障」分别绑定和释放各项目。已有槽位仍需在对应工作树重新运行项目安装器来更新独立启动记录；共享入口切换不代表所有工程和槽位均已迁移。

只登记可信 Git 主工作树。各项目和所用槽位都要启用与共享后端版本匹配的 Godot AI。安装器检查主工作树的插件版本。新增或移除登记后，下一次列举或绑定立即生效。移除前先释放该项目的会话。所有使用该入口的本地会话都能看见登记的项目和路径，绑定 ID 只用于分流。

1. 调用 `workspace_projects()`，用工作目录核对项目名。
2. 调用 `workspace_bind(project="mygame", workspace="main")`，确认返回的项目、分支和就绪状态。已认领的工作树使用 `slot-01` 等名称。
3. 使用返回的 `binding_id` 调用 `workspace_status(binding_id="…")` 和其他工具。每个会话独立绑定，不传 `session_id`。
4. 结束或切换项目时调用 `workspace_release(binding_id="…")`。连接重建后重新绑定。超时先核对实际状态。

`python -B $tool remove mygame` 取消项目登记。`python -B $tool uninstall` 移除桌面配置入口，保留登记表和备份。Codex 继续使用项目配置和线程 ID。

### 验证与排障

可以在 Harness 新对话中发送下面的请求，替换项目名即可。

> 请用 Godot AI 列出登记的项目，确认 mygame 的路径与当前目录一致后绑定它的 main 工作树。用返回的 binding_id 调用 editor_manage(op="state")，报告分支、就绪状态和场景路径，最后释放该绑定。不要修改场景。

- 看不到 `workspace_projects` 时，确认已完全退出并重启桌面端，且安装使用的 `DSH_HOME` 与桌面端一致。检查是否已有名为 `godot-ai` 的直连配置，先备份再处理冲突。
- 项目搬家时，先释放旧绑定，运行 `remove`，再用新路径 `add`。更换电脑时重新安装并登记本机路径。
- 遇到 `Unknown binding_id` 时，重新绑定并使用新 ID。若返回了其他项目的路径，立即释放并核对登记表。

## 协议升级与连接排查

- Codex：使用支持逐请求 MCP 2026-07-28 元数据的版本。预研 CLI 0.178.0 含新版实现，仍须按实际流量验收。安装或迁移后在项目根目录新开会话。
- OpenCode：重新安装时先 `--dry-run`，确认 `protocol` 为 `2026-07-28`，再追加 `--replace` 迁移旧条目；保留其他 MCP、环境变量和自定义超时。重新启动项目会话。客户端不识别该协议值时先升级客户端，禁止改回 legacy 或 auto。
- Harness：预研桌面 0.4.0-rc.2 自动协商，没有已验证的公开 pin 选项。新版入口严格拒绝旧请求；自动协商成功与否以实际新版请求为准。用新版 `desktop.py install --backend-python $backend` 更新运行副本后完全退出并重启桌面端。
- 收到要求 MCP 2026-07-28 的错误时，升级客户端和本地候选后端，重新运行安装预览并迁移，再新开会话。不要恢复旧握手、旧会话或回退配置。若新版仍失败，记录版本、启动方式和脱敏协议错误，保留未验收状态。
- 安装验证分三层记录：配置与幂等性、用生成命令启动后的 `server/discover` / `tools/list` 与绑定说明、真实客户端到编辑器的读写和释放。前两层不能代替第三层。Codex CLI、OpenCode CLI 和 Harness 桌面必须分别取得实际请求证据。
- 实测版本、候选包校验值、隔离启动方式及尚未覆盖的桌面 UI 见[候选包与真实客户端验收](testing/mcp2026-candidate.md)。Harness 验收使用 Desktop 0.4.0-rc.2 随包官方 CLI 和官方 MCP 插件，经安装器生成的 ProjectHub 显式项目入口；未操作桌面聊天界面。
- 隔离测试必须将 `DSH_HOME` 指向临时目录。Harness Electron userData 和单实例锁并不随 `DSH_HOME` 隔离；真实桌面验收还需独立桌面配置/实例，不能操作日常实例来绕过。

## 多个工作树

将两个目录和不含机器私密信息的项目配置随分支同步到各工作树。无需按槽位单独配置端口。Router 从 Git 登记的工作树中识别同级 `<项目名>-slots/slot-NN`。仅绑定已经切到任务分支的槽位。自定义布局时在主工作树创建 `.codex/godot-ai-router.toml`，路径相对主工作树。以下示例替换默认容器，并将一个历史目录命名为 slot-03。

```toml
containers = ["../custom-slots"]
[slots]
slot-03 = "../legacy-three"
```

## 升级和回退

增强版关闭官方在线自更新。先释放绑定、退出项目编辑器，备份两个目录和项目配置，再成对替换两个目录、升级候选 Python 环境，并用相同的 `--backend-python` 重新预览安装。已有同名旧入口需确认预览后追加 `--replace`；再次安装应报告 Already configured，配置字节不变。回退时恢复这两个目录和原配置，首次安装没有原配置时仅移除新增的服务器表。保留其他 MCP 配置和各工作树的 `.godot` 缓存。

Harness 升级后还要从新版目录运行 `python -B addons/godot_ai_router/desktop.py install` 并重启桌面端，更新用户目录中的副本。回退时同样用旧版安装器恢复，若旧版不含桌面入口，先用新版执行 `uninstall`。

在增强版源码仓库运行 `python -B script/custom-release.py --revision 1` 可生成 ZIP 和 SHA-256 校验文件。另运行 `uv build --wheel --out-dir <候选目录>` 构建自有后端 wheel，并用 `Get-FileHash -Algorithm SHA256 <文件路径>` 核对两个文件。wheel 和插件必须来自相同候选源码；当前 wheel 的元数据版本仍为 4.6.2，不能据版本号把它替换为 PyPI 同名包。打包器只读取 Git 已登记的两个插件目录以及许可证和本指南，不包含机器缓存、凭证或绝对后端路径。候选验证不执行对外发布。
