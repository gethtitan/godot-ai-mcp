## 增强版新增 Godot AI Router

平级的 `addons/godot_ai_router` 为 Codex 提供多工作树绑定、编辑器按需启动与释放、会话缓存和长测试支持。请同时安装两个目录，在游戏项目根目录运行 `python -B addons/godot_ai_router/install.py`。增强版禁用官方在线更新。以下为上游介绍，安装步骤以增强版随包说明为准。

# Godot AI

Connect AI assistants to a live Godot editor via the [Model Context Protocol](https://modelcontextprotocol.io/introduction) (MCP).

Godot AI bridges Claude Code, Codex, Antigravity, DeepSeek Harness, and other MCP clients with your editor — inspect scenes, create nodes, modify properties, run tests, search project files, and more, all from a prompt.

## Quick Start

Already installed? Click **Update** in the Godot AI dock.
See the [v3 migration guide](https://github.com/hi-godot/godot-ai/blob/main/docs/v4-migration.md)
if you are moving from v3.

1. Install Godot AI from the **Asset Store** tab.
2. Enable **Project → Project Settings → Plugins → Godot AI**.
3. Open **Godot AI → Clients & Tools** and choose your app. Click
   **Configure** or follow its manual setup instructions.

## Requirements

- Godot 4.7+ within the 4.x line
- [uv](https://docs.astral.sh/uv/) (used to install the Python server)
  <details>
  <summary>Install uv</summary>

  **macOS / Linux:**
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

  **Windows (PowerShell):**
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```

  **Homebrew (macOS / Linux):**
  ```bash
  brew install uv
  ```

  **pipx:**
  ```bash
  pipx install uv
  ```

  See the [uv install docs](https://docs.astral.sh/uv/getting-started/installation/) for more options.

  </details>
- An MCP client ([Claude Code](https://docs.anthropic.com/en/docs/claude-code) | [Codex](https://openai.com/index/codex/) | [Antigravity](https://www.antigravity.dev/))

## Documentation

Full documentation, contributing guide, and source code: [github.com/hi-godot/godot-ai](https://github.com/hi-godot/godot-ai)

## License

[MIT](LICENSE)
