# 工作树异常处理与 Windows 联接参考

日常认领、验证和归还见[固定工作树槽位操作手册](worktree-playbook.md)。发现异常时先停止对该槽位的写入，记录槽位路径、分支和诊断输出，再交由主会话或人工确认。

## 1. 槽位异常

| 现象 | 诊断 | 恢复 |
| --- | --- | --- |
| 脏工作区 | `git -C <slot> status -sb`、`git -C <slot> diff --stat` | 确认改动归属，由变更所有者决定如何保存。干净后再分配或归还 |
| 未完成 merge、rebase 或 cherry-pick | `git -C <slot> status`，核对 Git 目录内的操作标记 | 确认上下文后继续操作或中止该次操作，再核对状态 |
| 残留 `index.lock` | 用 `git -C <slot> rev-parse --absolute-git-dir` 定位槽位的 Git 目录，并用 `Get-Process git -ErrorAction SilentlyContinue` 检查进程 | 确认无活跃 Git 进程使用该槽位后，由人工仅移除对应的锁文件 |
| 缺失资产或插件联接错误 | `Get-Item -LiteralPath '<slot>\tests\godot\addons\godot_ai' -Force`，核对 `LinkType` 和 `Target` | 按手册第 1 节补齐独立配置或修复槽位内联接 |
| 分支已被其他工作树检出 | `git worktree list --porcelain` | 等所在槽位正常交付并归还，再认领该分支 |
| 登记标记 `prunable` 或 `.git` 指针损坏 | `git worktree list --porcelain`，核对原路径和可能搬迁的位置 | 停止分配并确认未跟踪资产与备份。搬迁路径已知时可用 `git worktree repair "<实际槽位路径>"` 修复登记，再复查 |

在槽位中禁止执行 `git reset --hard`、`git checkout --force`、`git clean -fdx`、`git clean -fd`、`git stash`、`git worktree remove`、`git worktree prune` 和 `git config --local`。

## 2. Windows 目录联接

测试工程的 `tests/godot/addons/godot_ai` 必须指向当前槽位内的 `plugin/addons/godot_ai`。已有 `.gitignore` 规则覆盖该联接。

```powershell
$slot = 'E:\GodotPro\godot-ai-mcp-slots\slot-01'
$addons = Join-Path $slot 'tests\godot\addons'
$link = Join-Path $addons 'godot_ai'
$target = Join-Path $slot 'plugin\addons\godot_ai'
# 确认源目录存在、联接路径空闲后执行
New-Item -ItemType Directory -Path $addons -Force | Out-Null
cmd /c mklink /J "$link" "$target"
Get-Item -LiteralPath $link -Force | Select-Object LinkType, Target
```

- 需要补充跨槽位共享资产时，仅为确认只读的目录建立联接。`.gitignore` 中对应路径写成 `addons/local-plugin`，末尾省略斜杠。
- 修复错误联接前，先确认 `LinkType` 为 `Junction`。用 `cmd /c rmdir "$link"` 仅移除联接指针。若路径是普通目录，先确认其中的改动归属，避免丢失本地文件。
- 禁止用 `Remove-Item -Recurse` 清理联接，避免删除源目录中的内容。
