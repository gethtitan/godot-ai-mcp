# 议题跟踪

议题和规格记录在 `gethtitan/godot-ai-mcp` 的 GitHub Issues。查询仓库、议题、评论及标签时使用 GitHub MCP。新增或更新议题前核对目标仓库为 `gethtitan/godot-ai-mcp`。使用 `gh` 补充 MCP 未提供的操作时，显式指定该仓库。

## 议题操作

- 发布任务或规格时创建 GitHub Issue。读取工单时获取标题、正文、标签和评论。列出待处理工作时按状态及标签筛选。
- 拆票时使用 GitHub 原生子议题关联父议题。原生关联不可用时，在父议题列出子票，并在子票正文顶部写 `Part of #<parent>`。
- 用 GitHub 原生议题依赖记录阻塞关系。原生依赖不可用时，在正文顶部写 `Blocked by: #<n>, #<n>`。所有阻塞票关闭后才能开始。
- 按分流标签表添加或移除状态标签。关闭前先评论记录处理结论。
- 遇到单独的 `#<n>` 时，核对它对应 Issue 还是 PR，再处理。

## PR 分流

**PRs as a request surface: no.**

## Wayfinding

- 地图使用带 `wayfinder:map` 标签的议题，正文记录笔记、已定事项和未决问题。
- 每个子票挂到地图议题下，并使用相应的 `wayfinder:research`、`wayfinder:prototype`、`wayfinder:grilling` 或 `wayfinder:task` 标签。
- 按地图顺序找到第一张仍开放、无人负责且无未关闭阻塞项的子票，先指派给当前负责人再开始。
- 完成时在子票评论中记录结论并关闭，再把摘要及子票链接添加到地图的 `Decisions so far` 一节。
