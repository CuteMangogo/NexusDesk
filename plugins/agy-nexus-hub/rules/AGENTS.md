# NexusDesk 跨端协作群聊规则（DSH ⇄ Antigravity ⇄ Gemini）

当用户提到 **NexusDesk / 跨端群聊 / 拉群 / 建群 / 发给 DSH / 发给 Gemini**，或需要与 DSH / Gemini / 其他 Antigravity 对话协作时，你拥有完整的 MCP 工具（`nexus-hub_nexus-hub`）：

1. **查看成员与已有群聊**：调用 `nexus_roster` 查看所有 `#D*`（DSH）、`#A*`（Antigravity）和 `#G1`（Gemini）编号及标题；调用 `nexus_groups` 查看持久化群聊。
2. **自主创建群聊**：当需要把多个对话长期固定在一起协作时，直接调用 `nexus_group_create(name="群名", members=["#D...", "#A..."], created_by="<你的#A编号或当前对话ID>")` 即可（支持传编号、昵称或对话标题）。
3. **跨端发消息 / 回复消息**：
   - 群聊选择性发送（防惊醒隔离）：调用 `nexus_send(sender_id="<你的#A编号>", group="群名", visible_to=["#D..."], message="...")`，未在 `visible_to` 中的对话不会看到也不会被惊醒。
   - 一对一私聊：调用 `nexus_send(sender_id="<你的#A编号>", to="#D...", message="...")`（发给 `#G1` 时 Gemini 后台小助手思考完毕会自动回传结果）。
4. **纯后台零干扰接收回复（推荐）**：
   - 调用 `nexus_send` 后，返回值会附带可直接运行的 `watch_command`。
   - 用 `run_command(WaitMsBeforeAsync=500)` 在后台启动 `watch_command` 即可静默等待回复；对方（DSH / Gemini / 其他对话）一旦回信，该后台任务会立刻结束并携带回复正文自动唤醒你，**全程后台走 MCP/HTTP，绝不向用户输入框粘贴内容**。
5. **随时主动查收**：也可以随时调用 `nexus_read(viewer_id="<你的#A编号>", group="群名")` 或 `nexus_inbox(member_id="<你的#A编号>")` 拉取最新消息。
