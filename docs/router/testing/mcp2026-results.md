# MCP 2026-07-28 结果完整性专项

对应议题 [#7](https://github.com/gethtitan/godot-ai-mcp/issues/7)。使用独立临时工程，
不操作日常游戏工程或开发槽位的场景。

## 自动化边界

- `tests/router/test_result_integrity.py` 通过两个真实 stdio 子进程边界，核对协议错误的
  `code`、`message`、`data` 保持不变；同时证明验收客户端会拒绝缺失 `resultType` 的结果和
  只有 PNG 签名而无法解码的截图。截图反例需要开发依赖 Pillow。
- `script/test-enhanced.py` 的 `catalog` 分开报告目录对照、记录型后端与协议错误。
  每个可转发工具分别检查普通结构化结果、混合内容成功结果和混合内容工具错误。
  混合内容包含文本、图像、嵌套结构化数据和结果元数据；核对参数、会话注入与单次执行。
- `baseline` 创建两个带随机唯一后缀的节点，分别经直连和 Router 保存；核对磁盘文件，
  关闭场景，经直连重开，再通过两条入口核对完整节点集合。
- `states` 覆盖无场景与运行中的写保护、重新打开、游戏状态、暂停恢复和停止。
  两条入口的游戏截图均进行完整像素解码，且实际格式必须匹配 MIME 类型。

运行方式与环境见 [测试入口](README.md)。源码测试需设置
`GODOT_AI_TEST_LOCAL_BACKEND=1`，使用已安装开发依赖的同一虚拟环境。

## 2026-12-30 实测

Windows / Godot `4.8.stable.official.6b1d9928d` / Python 3.14。

- 五组验收 `catalog`、`baseline`、`states`、`isolation`、`recovery` 全部通过，
  `completed: true`，`cleanup_errors: []`。47 个原生工具，46 个可转发工具；
  记录型检查覆盖 Router 与 ProjectHub。
- 补跑 `catalog`，直连 Attach、Router、ProjectHub 的未知方法均返回协议错误
  `-32601`，与 `isError: true` 的工具错误分离。
- `script/test-mcp2026.py` 通过；真实 `test_run` 为 1 通过、0 失败，三段协议证据均为
  `2026-07-28`，没有 `initialize`，回收无残留。
- 无头保存仍会出现直连与 Router 一致的 `Parameter "t" is null` 缩略图诊断。
  此现象已有独立测试清单记录；节点保存与关闭重开校验均通过。

这些结果由独立 stdio 测试客户端产生。Codex、OpenCode 和 Harness 桌面聊天客户端的
实际版本与调用验收不在本专项中宣称完成；图像解码也不等同于画面内容的人工验收。
