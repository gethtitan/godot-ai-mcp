# Godot AI Router for Codex, OpenCode v2 and DeepSeek Harness

For Harness Desktop, use the user-level multi-project setup in the packaged INSTALL.md. Run desktop.py install once and desktop.py add NAME ROOT per trusted project. Call workspace_projects, bind with project and workspace, then include binding_id on every subsequent call through release.

Windows · Godot 4.8 · Python 3.11–3.14 · Git · uv · MCP 2026-07-28

Use a trusted Git repository with a Godot project at its root. Copy both sibling
directories from `plugin/addons/` into the project's `addons/`. Keep the router's
`.gdignore`. Install the matching enhanced Python backend in a separate environment
before enabling Godot AI. Set `$backend` to that environment's Python executable.
All MCP connections require `2026-07-28`. Older clients and the published
`godot-ai==4.6.2` backend are incompatible. There is no protocol fallback.

1. Run `python -B addons/godot_ai_router/install.py --backend-python $backend` in the game project.
   Default is Codex. Add `--client opencode` for OpenCode v2 or `--client all` for both.
   Review migrations with `--dry-run`, then use `--replace` for existing entries.
   Pass `--port` and `--ws-port` to override automatic port selection.
2. Set `GODOT_AI_EDITOR` in the MCP environment if auto-detection chooses
   the wrong executable. Use the editor binary, not the console launcher.
3. Enable Godot AI in the editor and open a scene. Start a new session at the
   project root. For Codex CLI 0.178.0, run `codex --enable mcp_2026_07_28`. Check the entry with
   `codex mcp get godot-ai --json` or `opencode debug config`. OpenCode v2
   must send `ai.opencode/sessionID` on tool calls. Keep the installed `protocol` value of `"2026-07-28"`.
4. Bind once per thread. Verify the branch and readiness before using tools.
   Omit `session_id`. Release before switching worktrees or returning a slot.

```text
workspace_bind(workspace="main")
workspace_status()
editor_state()
workspace_release()
```

With `no_scene`, call `scene_open` to open the first scene.
While the game runs, `playing` is a connected session. Use
`editor_state()`, `editor_screenshot(source="game")` or
`game_manage(op="debug_status")` without rebinding. The backend still enforces
write restrictions. Use `project_manage(op="stop")` before editing.
The last release stops play before quitting a router-owned editor. External
editors and editors with other bindings are left running.

For a claimed worktree at `<parent>/<repository>-slots/slot-01`, use
`workspace_bind(workspace="slot-01")`. Detached worktrees are rejected.
A command that times out is never automatically replayed. Inspect its outcome
before retrying. Run `python -B addons/godot_ai_router/recover.py` from the
project root to list bindings left by interrupted clients.

The enhanced build disables public self-updates. Install both directories
together. See docs/router/INSTALL.md
in the enhanced source tree for custom pool configuration and rollback.
