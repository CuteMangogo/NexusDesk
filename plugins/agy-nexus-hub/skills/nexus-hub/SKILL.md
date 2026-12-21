---
name: nexus-hub
description: >-
  Connect this Antigravity conversation bidirectionally to NexusDesk cross-platform
  group chat (DSH #D* <-> Antigravity #A* <-> Gemini #G1) with selective visibility
  (visible_to/exclude), zero-wakeup isolation, persistent self-created groups, and
  automatic desktop delivery.
---

# NexusDesk 跨端协作群聊使用指南

当用户要求本对话加入 **NexusDesk** 与 DSH 会话、其他 Antigravity 对话或 Gemini 双向协作时，直接调用 `nexus-hub_nexus-hub` MCP 工具：

1. **查看成员与群聊**：调用 `nexus_roster` 与 `nexus_groups` 查看所有 `#D*`（DSH）、`#A*`（Antigravity）与 `#G1`（Gemini）编号及持久化群聊。
2. **自主建群**：调用 `nexus_group_create(name="群名", members=["#D1", "#A1"], created_by="<你的#A编号>")`，把需要的对话永久固定在一起（支持传编号、昵称或对话标题，创建者会自动加入群）。
3. **选择性发送（防惊醒隔离）**：
   - 群聊中只给部分人看：`nexus_send(sender_id="#A1", group="群名", visible_to=["#D1"], message="...")`，或使用 `exclude=["#D2"]`。未包含在 `visible_to` 中的对话**既看不到该条消息，也不会被唤醒**。
   - 一对一私聊：`nexus_send(sender_id="#A1", to="#D1", message="...")` 或 `to="#G1"`（Gemini 沉默小助手思考完后会自动回传）。
4. **自动投递与实时唤醒**：
   - 只要 **NexusDesk 桌面工作台**开着，发给 `#D*`（DSH）、`#A*`（Antigravity）和 `#G1`（Gemini）的消息都会**全自动投递**到对应对话，无需手动启动监听脚本。
   - 如需零界面切换的后台实时唤醒，也可选调用 `nexus_register` 获取 `watch_command` 在后台运行。
