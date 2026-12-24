# Godot AI Router for Codex

Windows · Godot 4.8 · Python 3.11–3.14 · Git · uvx · Godot AI 4.6.2

Use a trusted Git repository with a Godot project at its root. Copy both sibling
directories from `plugin/addons/` into the project's `addons/`. Keep the router's
`.gdignore`. Enable Godot AI in the editor. The router is a Python process.

1. Merge the `[mcp_servers.godot-ai]` section from [config.example.toml](config.example.toml)
   into the project's `.codex/config.toml`. Replace a previous entry for that name
   and preserve unrelated settings. Match the editor's HTTP and WebSocket ports
   (8001 and 8002 in the example). Avoid registering a second direct Codex connection.
2. Set `GODOT_AI_EDITOR` to the absolute path of the Godot editor executable
   in the MCP process environment if the default path in `editors.py` differs.
   Use the editor binary itself, not the console launcher.
3. Start a new Codex session at the project root. Check the entry with
   `codex mcp get godot-ai --json`. The client must supply a thread ID.
4. Bind once per thread. Verify the branch and readiness before using tools.
   Omit `session_id`. Release before switching worktrees or returning a slot.

```text
workspace_bind(workspace="main")
workspace_status()
editor_manage(op="state")
workspace_release()
```

For a claimed worktree at `<parent>/<repository>-slots/slot-01`, use
`workspace_bind(workspace="slot-01")`. Detached worktrees are rejected.
A command that times out is never automatically replayed. Inspect its outcome
before retrying. Run `python -B addons/godot_ai_router/recover.py` from the
project root to list bindings left by interrupted clients.

This source distribution still uses the upstream plugin updater. Avoid installing
an upstream update over the modified test handler. The example uses the official
Python backend. The fork's `enhanced` branch contains Chinese design and usage notes
under `docs/router/`.
