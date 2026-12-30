# MCP 2026-07-28 集成回归

本记录对应 [#11](https://github.com/gethtitan/godot-ai-mcp/issues/11)，
范围为 Windows、Godot `4.8.stable.official.6b1d9928d` 和本地源码后端。
使用固定 `slot-01`、分支 `feat/mcp-2026/11-regression`，基于
`spec/mcp-2026` 的 `8f259941`。测试工程由各运行器独立创建；没有绑定日常工程。
Python 为槽位自己的 `.venv`（3.14），依赖按 `pyproject.toml` 安装。

## 运行步骤

从槽位根目录运行，证据目录记为 `$evidence`。Git 自带 OpenSSL 仅加入本次
PowerShell 进程的 PATH，不修改用户或系统配置。

```powershell
$evidence = 'E:\GodotPro\godot-ai-mcp-temp\mcp11'
$env:PATH = 'C:\Program Files\Git\usr\bin;' + $env:PATH
$env:GODOT_BIN = 'E:\Godot_v4.8-stable_win64.exe\Godot_v4.8-stable_win64.exe'
$env:GODOT_AI_EDITOR = $env:GODOT_BIN
uv pip install -e ".[dev]" --python .venv\Scripts\python.exe
.venv\Scripts\python.exe -B -m unittest discover -s tests/router
.venv\Scripts\python.exe -B -m pytest -m 'not editor' -q --tb=short
.venv\Scripts\python.exe -B -m pytest -m editor -v --tb=short
$env:GODOT_AI_PROTOCOL_TRACE = "$evidence\five-protocol.jsonl"
.venv\Scripts\python.exe -B script/test-enhanced.py
Remove-Item Env:GODOT_AI_PROTOCOL_TRACE
.venv\Scripts\python.exe -B script/test-mcp2026.py
.venv\Scripts\python.exe -B script/test-mcp2026-long.py
.venv\Scripts\python.exe -B -m pytest tests/integration/test_mcp_protocol_wire.py tests/integration/test_mcp_protocol_security.py tests/integration/test_catalog_subscriptions.py tests/integration/test_long_call_progress.py tests/integration/test_router_recovery.py tests/integration/test_attach_bridge.py -q --tb=short
.venv\Scripts\python.exe -m ruff check
git diff --check
```

## 已运行的协议和真实编辑器验收

| 检查 | 结果 |
| --- | --- |
| Router 单测 | 61 tests，OK |
| 非 editor 全套（修复后） | 3526 passed、76 skipped、114 deselected、10 subtests passed；430.04 秒，退出码 0 |
| editor 全套 | 96 passed、15 skipped、3 failed、3602 deselected、2 warnings；886.76 秒，退出码 1；失败边界见下文 |
| 协议、安全、动态目录订阅、取消、写后断流和 Attach 专项 | 55 passed |
| 五组增强版验收 | `catalog`、`baseline`、`states`、`isolation`、`recovery` 全部通过；`completed: true`，`cleanup_errors: []` |
| 新版最小真实链路 | 发现、绑定、同一 PID/场景直连对照、ProjectHub 回读、真实 `test_run` 和释放全部通过；`completed: true`，`cleanup_errors: []` |
| 真实长测试 | checkpoint 用例执行 35.28 秒，1 passed、0 failed，收到 8 次进度，释放后会话为空；`completed: true`，`cleanup_errors: []` |

五组重复运行两次均通过。带协议记录的完整报告位于
`%TEMP%\godot-enhanced-xxskg0w6\report.json`，首次报告为
`%TEMP%\godot-enhanced-h8gb9c19\report.json`。
最小链路报告为 `%TEMP%\godot-enhanced-lf41jvnb\modern-report.json`，
长测试为 `%TEMP%\godot-enhanced-xg6scb6w\long-report.json`。
命令日志和逐段记录保留在上述 `$evidence` 目录，待主会话验收后清理。

`five-protocol.jsonl` 最终 1289 条：`client-router` 119、`router-attach` 332、
`attach-http` 838。最小链路的 `protocol.jsonl` 最终 89 条：分别为 12、23、54。
两份记录的全部版本均为 `2026-07-28`，`initialize` 次数为零。
最小链路报告在最终关闭前记为 88 条，关闭清理后文件增加一条；此处统计完整文件。
每条只含 `boundary`、`method`、`version`、`outcome`，不含令牌、绑定或工具参数。

## 分层结果与覆盖边界

接口对照：原生 47 个工具，两种入口各转发 46 个，`session_activate` 按设计隐藏。
名称、参数、必填项、输出与注解逐项比较；每工具覆盖三种结果变体，另检查三类协议错误。
这不等于每个工具的编辑器行为都已实际执行。

模拟转发：全部 46 个名称通过记录型后端核对目标、参数和结果；真实 TCP/HTTP、
Router/Attach/ProjectHub stdio 专项覆盖直接调用、未列完即调用、分页、订阅变更、
断开清理、旧版和非法报文在执行前拒绝。取消测试覆盖只结束目标等待、并发调用继续、
迟到进度不再转发；写后丢回执测试确认最多执行一次并在原工作树回读。
这些测试不证明 Godot 中已派发的操作可以撤销。

真实调用：五组报告中 12 个原生工具至少成功一次（direct 11、codex 11、hub 3、
opencode 3，入口名称表示自动化客户端）。保存后磁盘、关闭重开与直连对照通过；
两个项目、四个编辑器、七个绑定完成 14 次并发读取和七次并发写入，无串写。
恢复验证外部编辑器保留、离线必须显式重绑、后端恢复保留目标、托管编辑器崩溃重绑、
正常重启及最终绑定/会话/托管记录清空。最小和长链路另实际执行了 `test_run`。
全部工具和 `op` 的真实行为覆盖仍以报告 `tools.<name>.successful_calls` 的实际记录为准。

真实 Codex、OpenCode、DeepSeek Harness 桌面应用的版本和交互由
[#12](https://github.com/gethtitan/godot-ai-mcp/issues/12) 单独验收。
这里使用 SDK/stdio 自动化客户端；其通过不能替代三款桌面客户端通过。
截图只验证有效图像和状态，不验证画面内容。Godot 内部强制取消测试不在已证实范围。

## 基线失败及修复

复现 `test_release_support.py` 三个既有失败：`prepare_b` 报版本不匹配、
`validate_sources` 报 source version mismatch，以及 CLI 对应失败。
相关发布实现和两个 fixture 文件相对 `enhanced` 完全相同。
首轮完整非 editor 为 3523 passed、76 skipped、114 deselected、10 subtests passed、
仅该三项 failed；`pytest-noneditor.log` 保留失败。独立红测 `release-red.log`
也为 3 failed；检查 fixture 提交中的两个版本文件，
均存在 CRLF。真实仓库的 `pyproject.toml` 和 `plugin.cfg` index/worktree 均为 LF。

仅将该测试模块生成候选 A/B 时的两个版本文件显式写成 UTF-8/LF，保持生产的
精确源文件/版本校验不变。修复后完整发布支持模块 `release-green.log` 为 111 passed，
并重新跑完非 editor 全套（`pytest-noneditor-final.log`）。
不将这些失败归因于新版协议，也不通过跳过或放宽发布校验掩盖失败。

完整真实 editor 套件还发现三项既有场景继承测试的前置条件失败：
`test_inheritance_preserves_scene_pinned_edit_after_save_all[False/True]` 和
`test_inheritance_refuses_global_and_unrelated_scene_edits`。
它们均在第一次编辑前断言 `cached_shape == true`、`cached_base == false`，
实际是二者均为 true。尚未执行后面的脏资源保存与继承断言，因此这三项的后续
行为本次没有验到；不能把完整 editor 套件报告为通过。

`test_scene_inheritance.py`、其 GDScript probe、原生测试辅助文件及整个 Godot
handlers 目录相对 `enhanced` 无差异。另在 `$evidence\cache-probe` 建立只有
`Base.tscn`、实例化它的 `Level.tscn` 和独立探针插件的空白工程，用独立用户配置
启动同一 Godot 4.8，不加载 Godot AI、不连接后端、不使用 MCP。结果同样为
`cached_base: true`、`cached_shape: true`、`shape_size: [20, 30]`，退出码 0。
保留 `cache-probe/result.json`、工程和 `cache-probe.log`。这将失败定位到本机
引擎下可独立复现的原有缓存前置条件；没有运行 Godot 4.7 对照，不据此推断版本差异。
按本票边界保留原测试与断言，后续单独处理场景继承测试，不放宽它们。

editor 的 15 个跳过均来自已有条件：四项 Unix/Linux 平台测试、一项 Windows
上由 private-https 变体覆盖的重复 local-files 场景、十项需显式开启
`GODOT_AI_FLEET_CROSSINGS=1` 的旧版 nightly 升级组合。本次没有改变跳过条件。
两个 warning 来自 `test_client_owner_restarts` 和 `test_test_run_cache_warning`
的 subprocess 文本读取线程按系统 GBK 解码 Godot 输出失败；两项本身通过，
日志保留 warning，未将其隐藏。对应测试文件相对 `enhanced` 无差异。

五组的无头保存仍在直连和 Router 两侧记录 dummy renderer 的
`ERROR: Parameter "t" is null.` 缩略图诊断，两次磁盘写入和重开核对通过。
该现象保留在报告中，沿用[第一阶段记录](phase-1.md)的独立跟踪，
不据此宣称所有渲染场景都无影响。

最终进程核对：本次测试创建的 Godot 均已退出，只留下运行前就存在的
`follow-game3d` 编辑器 PID 744。没有对它调用停止、重启或释放。
