# 长任务、进度与取消

`test_run` 的 300 秒执行预算仍由后端和插件共享。插件保留
`test_run_checkpoint`，长用例必须定期调用它来服务 WebSocket，避免单个测试
持续阻塞 Godot 主线程并饿死连接。MCP 每 5 秒的进度通知表示已等待的秒数，
不是已完成测试数，不会延长执行预算。

stdio 使用 `notifications/cancelled` 指定本连接发出的请求 ID；HTTP 关闭该
请求的 POST 响应流。取消、完成和连接断开均清理本地等待，迟到的进度不再
转发。其他并发请求保留自己的响应流和进度。取消通知不是编辑撤销命令：
Godot 中已经派发的测试或编辑可能继续执行。先检查编辑器和
`test_manage(op="results_get")`，不要盲目重试写入。

从安装本地源码依赖的槽位根目录运行：

```powershell
.venv\Scripts\python.exe -B -m unittest discover -s tests/router -p test_progress.py
.venv\Scripts\python.exe -B -m pytest tests/integration/test_long_call_progress.py -q
.venv\Scripts\python.exe -B script/test-mcp2026-long.py
.venv\Scripts\python.exe -B script/test-mcp2026-long.py --entry hub
```

前两项从 stdio 和真实 HTTP/TCP 公共边界验证目标取消、独立并发调用、
迟到进度、自然完成、未知取消、重复 ID 以及断开清理。记录型 HTTP 后端的
取消状态证明等待处理器已经结束，不代表真实 Godot 执行可以撤销。

最后一项启动独立 Godot 4.8 空白工程，执行 35 秒的 checkpoint 用例，经
Router（默认）或 ProjectHub（`--entry hub`）和 Attach 返回请求进度与最终统计，随后释放工作树绑定并检查会话
已清空。打印的 `long-report.json` 保留引擎版本、耗时、进度与最终结果；
`completed` 应为 `true`，`cleanup_errors` 应为空。它不替代三款真实桌面
客户端验收，也不证明 Godot 内部支持强制中断单项测试。
