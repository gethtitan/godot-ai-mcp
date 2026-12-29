# 第一阶段验收记录

Windows · Godot 4.8 stable (6b1d9928d) · Godot AI 4.6.2 · 本地增强版。复跑命令和后续计划见[专项测试清单](README.md)。

| 分组 | 观察结果 |
|---|---|
| `catalog` | 原生 47 个工具，两个入口各转发 46 个。全局 `session_activate` 按设计隐藏。逐项接口比较通过，两个入口共 92 次模拟后端转发验证通过。 |
| `baseline` | 在同一真实编辑器读取状态、场景树，两条路径各创建一个节点。补充复跑确认两条路径分别保存后都能从磁盘读到新增节点。 |
| `states` | 两种路径均能在无场景时打开场景，运行中读取游戏树、获取游戏图片并拒绝节点写入。手动停止和最后释放时自动停止均通过。 |
| `isolation` | 两个项目、四个编辑器、五个绑定。两轮共十次并发读取。两个同名槽位各写入不同的标记，逐个直连核对四棵树，未发现越界写入。 |
| `recovery` | 外部编辑器在释放后仍存活。注入进程异常退出后，路由重新连接新会话。托管重启更换 PID，最终会话、绑定和托管记录清零。 |

## 发现和处理

1. 已同步 `playing` 修复。绑定和缓存保留实际运行状态，运行中的合法请求到达原生后端。最后一个绑定释放时仅对托管编辑器请求停止游戏。停止被拒绝时保留绑定。
2. 新发现并修复 `no_scene`。修复前关闭最后一个场景后，路由调用 `scene_open` 在测试设置的 4 秒内未返回，取消后直连用时约 0.06 秒。修复后两条路径均通过。此处的 4 秒为探针取消阈值。
3. 待跟踪的共同现象。无头编辑器保存缩略图时，两条路径都记录 `ERROR: Parameter "t" is null.`，调用栈指向 dummy 渲染器的 `texture_2d_get`。两次磁盘写入均成功。当前测试报告保留两侧日志并比较差异，未判定此错误在所有场景下都无影响。此现象与 Autoload 撤销问题分开记录。

## 工具覆盖表

本表来自首次完整五组运行和补充的保存对照。**接口与模拟转发覆盖了全部 46 个可转发工具，实际成功调用过的原生工具共 12 个**。勾选表示至少一个操作真实返回成功，空白表示没有该路径的成功样本。Codex 和 Harness 列指对应的 stdio 入口。后续测试优先补齐空白行，再补同一工具下不同操作。错误路径单独断言，不计作成功调用。

| 原生工具 | 接口与模拟转发 | 直连 | Codex | Harness |
|---|---|---|---|---|
| `session_activate` | 按设计隐藏 |  |  |  |
| `session_manage` | 通过 | ✓ |  |  |
| `editor_state` | 通过 | ✓ | ✓ |  |
| `logs_read` | 通过 |  |  |  |
| `editor_screenshot` | 通过 | ✓ | ✓ |  |
| `editor_reload_plugin` | 通过 |  |  |  |
| `editor_manage` | 通过 | ✓ | ✓ |  |
| `scene_get_hierarchy` | 通过 | ✓ | ✓ | ✓ |
| `scene_open` | 通过 | ✓ | ✓ |  |
| `scene_save` | 通过 | ✓ | ✓ | ✓ |
| `scene_manage` | 通过 | ✓ | ✓ |  |
| `node_get_properties` | 通过 |  |  |  |
| `node_create` | 通过 | ✓ | ✓ | ✓ |
| `node_set_property` | 通过 |  |  |  |
| `node_find` | 通过 |  |  |  |
| `node_manage` | 通过 |  |  |  |
| `project_run` | 通过 | ✓ | ✓ |  |
| `project_manage` | 通过 |  | ✓ |  |
| `script_create` | 通过 |  |  |  |
| `script_patch` | 通过 |  |  |  |
| `script_attach` | 通过 |  |  |  |
| `script_manage` | 通过 |  |  |  |
| `resource_manage` | 通过 |  |  |  |
| `api_manage` | 通过 |  |  |  |
| `filesystem_manage` | 通过 |  |  |  |
| `client_manage` | 通过 |  |  |  |
| `signal_manage` | 通过 |  |  |  |
| `autoload_manage` | 通过 |  |  |  |
| `input_map_manage` | 通过 |  |  |  |
| `game_manage` | 通过 | ✓ | ✓ |  |
| `test_run` | 通过 |  |  |  |
| `test_manage` | 通过 |  |  |  |
| `batch_execute` | 通过 |  |  |  |
| `ui_manage` | 通过 |  |  |  |
| `theme_manage` | 通过 |  |  |  |
| `animation_create` | 通过 |  |  |  |
| `animation_manage` | 通过 |  |  |  |
| `material_manage` | 通过 |  |  |  |
| `particle_manage` | 通过 |  |  |  |
| `camera_manage` | 通过 |  |  |  |
| `audio_manage` | 通过 |  |  |  |
| `tilemap_manage` | 通过 |  |  |  |
| `tileset_manage` | 通过 |  |  |  |
| `gridmap_manage` | 通过 |  |  |  |
| `navigation_manage` | 通过 |  |  |  |
| `csg_manage` | 通过 |  |  |  |
| `custom_manage` | 通过 |  |  |  |
