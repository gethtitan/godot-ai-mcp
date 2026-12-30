# MCP 2026-07-28 候选包与真实客户端验收

本票不发布到 GitHub Release、PyPI 或 Asset Library。Windows / Godot
4.8.stable.official.6b1d9928d；使用候选插件 ZIP 和本地构建、非 editable 安装的
后端 wheel。版本号仍为 4.6.2，必须按文件校验值区分候选与 PyPI 旧包。

## 可安装材料

已实测留档为 `E:\GodotPro\godot-ai-mcp-assets\mcp-2026-r14`。r14 ZIP
SHA-256 为 `bf89c7975072ad8fd6e045fbf0d68c0418ff18d1078b082a76fd9e9460e86334`，
wheel 与下方 r13 相同，已逐文件核对其 Python 源码。r13→r14 仅插件启动函数
恢复原 trace 参数签名及诊断回调、包内安装说明更新；没有后端或 Router 语义变更。
三客户端已重新对 r14 复验通过，不能只用 r13 结果代替。

r14 后发现仅在开启启动诊断时会触发的回调类型错误：启动 trace 接收 Dictionary，
新增诊断误传 String。真实 Godot 测试先明确失败，再改为既有 CliFinder 字典记录；
当前源码已修复，后续候选须在集成审查后重新打包和三客户端复验。r14 保留作为
实际通过正常启动链路的证据，不作为最终可发布结论；其目录另有 KNOWN-ISSUES.md。

长期资产目录为 `E:\GodotPro\godot-ai-mcp-assets\mcp-2026-r13`，包含插件 ZIP、
wheel、两个 SHA-256 文件、安装说明和三客户端脱敏证据。r13 ZIP SHA-256 为
`7cc7e97abb912554925b2104e785a33fb017fe7aed33b27b9577c0550bb8ae6f`；wheel
SHA-256 为 `d9e62578293b9b78ed96843ae2db4a374220a0df615061e3bcf7f6bb4ac477e7`。

把 ZIP 解压到空白 Git Godot 工程根目录，创建项目外的独立 Python 3.11–3.14
环境并安装该 wheel，再用两个插件中随附的 `install.py` / `desktop.py` 和
`--backend-python <独立环境Python绝对路径>` 配置所需入口。完整命令见
[安装与迁移](../INSTALL.md)。先装后端和配置，再启用插件并保存首个场景。
安装器写入 `.godot/godot-ai/backend.json` 作为本机独立启动记录；该缓存不随包
分发，也不能提交到项目。新机器、清空缓存或新工作树需重新安装。

## 实际客户端范围

三款实际客户端均连接隔离空白工程；本地确定性模型只生成工具调用指令，
MCP 发现、元数据、目录、调度和 Godot 操作由真正客户端完成。未使用模拟 MCP
客户端替代，未访问付费模型或读取用户凭证。CLI 验收不能证明桌面聊天 UI、
模型自主规划、跨回合或真实子代理并行行为；这些仍未验收。

| 客户端 | 实测启动方式 | 真实业务结果 |
| --- | --- | --- |
| Codex CLI 0.178.0 | 独立 CODEX_HOME；`--no-daemon --enable mcp_2026_07_28 --disable mcp_lazy_stdio_startup exec --trust --ephemeral --json --ignore-rules` | 绑定、读树、唯一节点、保存、关闭、重开回读、释放，8 工具成功 |
| OpenCode CLI v2.7.0 | 独立 serve 和本地端口；等待 MCP connected，再运行 `run --auto --format json --archived --model local/deterministic` | 绑定、读树、唯一节点、保存、force_reload 重开回读、释放，7 工具成功 |
| Harness Desktop 0.4.0-rc.2 随包官方 CLI | 独立 DSH_HOME 和所有用户目录；`dsh headless --patch <隔离覆盖> --json --approval-policy never`；复用安装器生成的官方 dsh-mcp-client / ProjectHub 入口 | projects 核对项目、显式绑定、读树、唯一节点、保存、关闭、重开回读、释放，9 工具成功 |

Harness 没有启动 Electron 桌面实例，不宣称解决桌面 userData / 单实例锁的隔离。
测试将 desktop.py 在独立 profile 中生成的 ProjectHub entry 用作官方 CLI overlay，
保持显式 project 和 binding_id 分流；结束后无绑定、托管编辑器或模型服务残留。

Codex 的新版协议 feature 默认关闭，必须显式启用。首次目录异步加载时，
确定性模型不能先于工具加载而结束会话。Codex 的一次只读 resources/list 预热
收到 -32601（未实现），与八项业务成功分开记录。OpenCode 单次 standalone
目录检查曾过早结束，改用持久服务等待实际 connected；未通过自动回退解决。

## 逐段协议和副作用

客户端入口使用逐字节透传的 stdio 观察器，只记录方向、方法、版本和结果字段；
不修改协议、不注入身份。Router→Attach 和 Attach→HTTP 使用候选包的 opt-in
`GODOT_AI_PROTOCOL_TRACE`。该变量本身不记录真实客户端入口，不能把测试包装器
的 client-router 记录当实际客户端取证。所有观察到的请求均为 2026-07-28，
没有 initialize、旧会话建立或降级。

| r13 证据 | 客户端入口 | Router→Attach | Attach→HTTP |
| --- | --- | --- | --- |
| Codex | 11 请求（含 discover、目录和一次只读资源预热） | 23 | 55 |
| OpenCode | 11 请求、21 双向事件 | 48 | 114 |
| Harness | 13 请求（含 discover、订阅和两次目录） | 24 | 57 |

r14 新空白工程复验：Codex 仍为入口 11 / Router→Attach 23 / Attach→HTTP 55；
OpenCode 入口 11 请求 / 21 事件；Harness 入口 13 / Router→Attach 25 /
Attach→HTTP 60，九项工具全部成功。后端内部读就绪的轮询次数可随时序变化。
Codex 标记 `CodexCLI_edd85aefe78b`、OpenCode 标记 `OpenCodeQA_r14_20261230A`、
Harness 标记 `HarnessUnique1798631555` 均在新场景中恰好一次并成功回读；
三客户端都释放至 remaining=0，托管编辑器结束，绑定表无残留。

三个流程分别保存唯一标记并从重开场景回读；磁盘每个标记仅一次，最后释放都返回
`bound:false, stopped:true, remaining:0`。OpenCode 首次业务成功后又为入口取证
重复流程，保留 A/B 两个不同标记，各一次；未重放同一个写请求。

## 实机发现与修复

- r12 discover 漏掉必填 `ttlMs` / `cacheScope`，Python SDK 默认值掩盖缺项，
  真实 Codex Rust SDK 拒绝连接且写入次数为零。公开 Router seam 先失败，再补
  `ttlMs:0, cacheScope:"private"`；r13 三客户端随后通过。
- 插件原有独立自启仍用 uvx 下载 PyPI 4.6.2。公开安装边界和真实 Godot 命令
  解析先失败，再改为本机安装记录；无记录时明确要求安装。另在候选 ZIP 空白
  工程中清除 GODOT_AI_VENV_PYTHON/PYTHONPATH，手工启动编辑器，确认启动的是
  独立 wheel 的 site-packages 后端并完成认证，无需 Router 预先启动后端。
- Harness 初次驱动漏传 scene_manage.close 的 path，返回明确 INVALID_PARAMS。
  该次不计通过；补齐公开参数后新工程重跑九项全部成功，原失败证据保留。

## 回归与发布判断

本票首轮完整非编辑器测试暴露启动函数参数改名破坏既有自更新测试准备器；
恢复原 `trace` 签名后，相关准备器、分辨策略和新增真实编辑器 seam 合计
121 项通过。原 uvx 安全策略测试只去掉已经删除的生产 uvx 分支要求，保留 attach
和 prewarm 的所有现存安全断言。新增需执行真实 Godot 版本探测的安装测试归入
editor 集合，避免非编辑器测试暗中依赖本机引擎。

Router 单测、增强版五组、非编辑器全量与编辑器全量分开记录。五组报告
`godot-enhanced-7nppcoqf/report.json` 为 completed=true、cleanup_errors=[]，
catalog/baseline/states/isolation/recovery 全部通过；其中模拟目录转发和七绑定
并发不冒充三款真实客户端。本票新增 seam 专项和全量结果见本次交付记录。

最终源码回归（Windows / 同一 Godot 4.8）：

| 检查 | 结果 |
| --- | --- |
| Router 单测 | 62 通过 |
| 相关准备器、uv 策略和真实安装 seam | 121 通过 |
| 启动 trace 类型错误专项最终重跑 | 2 通过，无 SCRIPT ERROR |
| 全量非编辑器 | 3528 通过、75 跳过、116 未选，10 subtests，370.53 秒 |
| 全量编辑器 | 98 通过、3 失败、15 跳过、3603 未选，831.49 秒 |
| 增强版五组 | 全通过，completed=true、cleanup_errors=[] |
| 最小真实 Godot test_run 链 | 1 项通过，completed=true、cleanup_errors=[] |

编辑器的三个失败正是下方 #11 已知项；另有两条原有子进程 GBK 解码警告，
所在测试通过。保留原断言和跳过条件，没有把套件标成全绿。全量日志为本次
临时区的 `pytest-noneditor-verified.log` / `pytest-editor-final.log`，长期资产目录
保留源码后续验证副本；普通 CLI、模拟客户端与完整编辑器覆盖仍分别统计。

#11 全量编辑器报告仍有三个 Godot 4.8 场景继承缓存前置断言失败：两个
`test_inheritance_preserves_scene_pinned_edit_after_save_all` 和
`test_inheritance_refuses_global_and_unrelated_scene_edits`。原断言未改，独立
无插件 Godot probe 同样返回 cached_base=true；因此不宣称整个编辑器套件全绿。
未覆盖 GUI、更多客户端生命周期和安装矩阵，见[测试清单](README.md)。

候选仅供维护者判断发布；本票未执行对外发布。
