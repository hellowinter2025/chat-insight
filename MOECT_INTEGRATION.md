# Moect 集成说明（微信 4.x 数据接入）

> **第三方项目说明**：**Moect** 是由 mofan6 开发的 Windows 微信 4.x 聊天记录导出 / 备份 / 离线归档工具，采用 GPL-3.0 许可（主程序开源，部分进阶插件由作者单独提供）。
> - 项目仓库：<https://github.com/mofan6/Moect> · 发布下载：<https://github.com/mofan6/Moect/releases> · 官网：<https://mofan6.github.io/moect/>
> - 本项目**不包含、不修改、不再分发** Moect；两者没有隶属或合作关系，仅在同一台电脑上通过其本地 MCP 接口或读取其导出文件互操作。
> - 本项目已适配 **Moect 2.x**（Windows 微信 4.x）；如 Moect 更新导致接口变化，请以 Moect 官方文档为准。

本项目微信数据来源为 Moect（支持微信 4.x）提供的两种接入方式，旧版 WeFlow / chatInfo 格式不再支持。

> **让 AI Agent 帮你配置**：打开本应用的「导入与同步」页（网页版为「数据同步与导入」），在 Moect 卡片点击 **复制 Agent 提示词**（或展开查看全文），把整段提示词粘贴给能执行本机命令的 AI Agent（WorkBuddy、Claude Code、Cursor 等）。提示词已包含项目与配置文件的绝对路径、当前检测状态、Moect Releases 下载地址（<https://github.com/mofan6/Moect/releases>）、需要写入的 `config.json` 字段（`paths.moect_mcp` / `paths.moect_export`）以及 `python cli.py sync moect` 验证步骤，Agent 会据此完成安装引导、路径写入与连通验证。

## 两种接入方式

| 方式 | 是否需要导出 | 数据完整度 | 适用场景 |
|---|---|---|---|
| **A. Moect 直连同步（推荐）** | 不需要，直接读本机 Moect 快照 | 文本级：时间、发送人、方向、类型、正文 | 日常增量更新、全量导入 |
| **B. 导入 Moect 导出目录** | 需要在 Moect 里批量导出 | 完整：含媒体资源路径、引用/转发明细、头像 | 需要完整附件信息时 |

两种方式共用同一个去重键：`chat_messages.source_id = 消息的 server_id / message_id`。
同一条消息无论从哪个来源写入，都只会保存一次（`INSERT OR IGNORE` + 唯一索引）。

## A. Moect 直连同步原理

Moect 安装目录自带 `MoectMCP.exe`，通过本地 stdio 暴露只读 MCP 工具：

- `history_status`：快照来源、版本、是否完整
- `list_conversations`：会话列表
- `read_messages`：按会话分页读取（每页最多 50 条，按时间倒序翻页）
- `search_history` / `analyze_history`：跨会话检索与统计
- `refresh_history`：请求 Moect 刷新快照（桌面连接需在 Moect 窗口中确认）

本项目的实现：

- `parsers/moect_mcp.py`：标准库实现的 MCP stdio 客户端（JSON-RPC），负责定位 `MoectMCP.exe` 并调用工具。
- `processors/moect_sync.py`：同步引擎。按会话从新到旧翻页，遇到本地已存在的 `message_id` 即停止；
  会话最后一条消息时间不晚于本地时整会话跳过。默认 4 个线程并发（每个线程一个 MCP 进程），
  写入 SQLite 时串行加锁。
- Web 接口与页面：`/import` 页面「微信数据 · Moect 直连」面板。

`MoectMCP.exe` 的查找顺序：
1. `config.json` 的 `paths.moect_mcp`（也可直接填写 Moect 安装目录）；
2. 环境变量 `MOECT_MCP_EXE`；
3. 系统 `PATH`；
4. Windows 卸载注册表（`DisplayName` / `Publisher` 含 `Moect` 的 `InstallLocation`、`DisplayIcon`、`UninstallString`）；
5. 常见安装目录：`Program Files` / `Program Files (x86)` / `%LOCALAPPDATA%` / `%LOCALAPPDATA%\Programs` 以及各盘符 `Program Files`、`Apps`、`Program` 下的 `Moect`；
6. Moect 数据目录 `%LOCALAPPDATA%\Moect`。

数据与导出目录：
- 数据目录：`%LOCALAPPDATA%\Moect`（读取其中的 `config.json`，用于头像缓存与导出批次扫描）；
- 导出目录：优先 `config.json` 的 `paths.moect_export`，否则读取 Moect 自己 `config.json` 的 `export_dir`，再回退到 `文档\Moect\exports`。

在页面「数据同步与导入 → 第三方导出工具集成」卡片中可一键**自动检测并填入配置**，也可点「测试连接」验证 MCP 是否可用。

## B. 导入 Moect 导出目录

Moect 批量导出的目录结构：

```
批量导出_YYYY-MM-DD_HH-MM-SS/
  index.html
  0001 会话名/
    会话名_<hash>.json          # {"metadata": {...}, "messages": [...], "count": N}
    会话名_<hash>_assets/       # 头像、媒体资源
```

`parsers/moect_parser.py` 解析规则：

- 会话标识：`metadata.session`（`xxx@chatroom` 判定为群聊，`chat_type='group'`）
- 会话名称：`metadata.name`，写入 `users.real_name`（群聊加「群聊」前缀）与 `chat_name`
- 消息类型：`kind` → `message_type`（text / image / emoji / voice / video / file / quote /
  link / appmsg / miniprogram / chatrecord / card / location / hongbao / voip / live / system / other）
- 发送者：`is_sender=true` → `sender_id='self'`；否则私聊为对方 wxid，群聊为发言人的 wxid
- 原始消息完整保存在 `raw_data`（去掉体积大的 `avatar_url`，并补充 `isSend`、`senderDisplayName` 以兼容导出与报告逻辑）
- 导入历史写入 `import_history`，重复导入自动跳过

`config.json` 中 `paths.moect_export` 指向 Moect 设置的导出目录（默认读取 `%LOCALAPPDATA%\Moect\config.json` 的 `export_dir`），
`/api/moect/status` 会自动列出该目录下可导入的导出批次。

## 相关 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/moect/status` | MCP 可用性、快照信息、导出批次、本地微信数据量 |
| GET | `/api/moect/conversations` | 快照会话列表 + 本地已导入消息数 |
| POST | `/api/moect/sync` | 同步会话，body：`{"session_ids": null, "incremental": true, "workers": 4}` |
| POST | `/api/moect/refresh` | 请求 Moect 刷新快照 |
| GET | `/api/moect/export-folders` | 扫描导出目录 |
| POST | `/api/import/wechat` | 导入 Moect 导出目录（body：`{"folder_path": "..."}`） |
| GET | `/api/import/progress/<task_id>` | 同步/导入进度 |
| GET | `/api/integrations/status` | 第三方工具安装/配置状态汇总（Moect 与 QCE 的检测结果、问题提示、官网/下载链接） |
| POST | `/api/integrations/detect` | 重新自动检测安装位置；`{"platform": "moect", "apply": true}` 将有效路径写回 `config.json` |
| POST | `/api/integrations/test` | 测试连接：`{"platform": "moect"}` 启动一次 MCP 查询并返回结果 |

## 数据库变更

`chat_messages` 新增列 `source_id TEXT`，并建立唯一索引：

```sql
CREATE UNIQUE INDEX idx_messages_platform_source
ON chat_messages(platform, source_id) WHERE source_id IS NOT NULL;
```

旧数据 `source_id` 为 NULL，不受唯一索引影响；`core/database.py` 启动时自动为旧库补列。
