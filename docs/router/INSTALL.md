# Windows 安装与升级

适用于 Git 仓库根目录包含 `project.godot` 的可信项目。使用 Godot 4.8、Git、Python 3.11–3.14、uvx 和支持线程 ID 的 Codex。首次启动需要下载与插件版本匹配的官方 Python 后端。

1. 在项目外解压增强包。将 `addons/godot_ai` 和 `addons/godot_ai_router` 一起复制到项目的 `addons`。保留 `.gdignore`。仅在编辑器中启用 Godot AI，打开并保存一个场景。
2. 从项目根目录运行下列 PowerShell 命令。多版本 Godot 建议先把环境变量 `GODOT_AI_EDITOR` 设为实际编辑器 exe 的绝对路径，让安装脚本和 Codex 都能读取。默认依次查找 PATH、Program Files 下的 Godot 和脚本所在盘根目录。

```powershell
python -B addons/godot_ai_router/install.py --dry-run
python -B addons/godot_ai_router/install.py
codex mcp get godot-ai --json
```

3. 核对命令指向 `addons/godot_ai_router/router.py`。脚本读取 Godot 4.8 的端口记录，缺省使用 HTTP 8642、WebSocket 9500。需要时在两次调用中都追加 `--port 8001 --ws-port 8002`，以实际编辑器设置为准。若已有同名配置，先核对预览，再给安装命令追加 `--replace`。脚本只修改项目的 `.codex/config.toml`，修改前备份已有文件到 Git 公共目录下的 `godot-ai-router/backups`。请另外核对用户级配置中是否有其他名称的直连入口。
4. 在受信任的项目根目录新开 Codex 会话，调用 `workspace_bind(workspace="main")`，确认分支和 `readiness="ready"`，再调用 `workspace_status()`。结束时调用 `workspace_release()`。日常工具省略 `session_id`。

## 多个工作树

将两个目录和不含机器私密信息的项目配置随分支同步到各工作树。无需按槽位单独配置端口。Router 从 Git 登记的工作树中识别同级 `<项目名>-slots/slot-NN`。仅绑定已经切到任务分支的槽位。自定义布局时在主工作树创建 `.codex/godot-ai-router.toml`，路径相对主工作树。以下示例替换默认容器，并将一个历史目录命名为 slot-03。

```toml
containers = ["../custom-slots"]
[slots]
slot-03 = "../legacy-three"
```

## 升级和回退

增强版关闭官方在线自更新。先释放绑定、退出项目编辑器，备份两个目录和项目配置，再成对替换两个目录并重新预览安装。回退时恢复这两个目录和原配置，首次安装没有原配置时仅移除新增的服务器表。保留其他 MCP 配置和各工作树的 `.godot` 缓存。

在增强版源码仓库运行 `python -B script/custom-release.py --revision 1` 可生成 ZIP 和 SHA-256 校验文件。用 `Get-FileHash -Algorithm SHA256 <压缩包路径>` 核对。打包器只读取 Git 已登记的两个插件目录以及许可证和本指南。
