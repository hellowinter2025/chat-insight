# QCE（QQ Chat Exporter）集成说明

> **第三方项目说明**：**QQ Chat Exporter（QCE）** 是由 shuakami 开发的 QQ 聊天记录导出工具，基于 NapCatQQ（QQ NT）实现，采用 GPL-3.0 许可。
> - 项目仓库：<https://github.com/shuakami/qq-chat-exporter> · 发布下载：<https://github.com/shuakami/qq-chat-exporter/releases> · 使用手册：<https://github.com/shuakami/qq-chat-exporter/wiki/使用手册>
> - 本项目**不包含、不修改、不再分发** QCE 或 NapCatQQ；三者没有隶属或合作关系，仅在同一台电脑上通过 QCE 的本地 HTTP API / 本地桥接或读取其导出文件互操作。
> - 本项目已适配 **QCE v6.4.x（Windows Framework 模式，QQ NT）**；如 QCE 更新导致接口变化，请以 QCE 官方文档为准。

本项目内置对 **QQ Chat Exporter（QCE）v6.4.x**（Framework / NapCat 模式；已验证 v6.4.4）的直连集成，无需每次手动导出 JSON 再导入。QCE 为第三方独立项目，不随本仓库分发。

> **让 AI Agent 帮你配置**：打开本应用的「导入与同步」页（网页版为「数据同步与导入」），在 QCE 卡片点击 **复制 Agent 提示词**（或展开查看全文），把整段提示词粘贴给能执行本机命令的 AI Agent（WorkBuddy、Claude Code、Cursor 等）。提示词已包含项目与配置文件的绝对路径、当前检测状态、QCE Releases 下载地址（<https://github.com/shuakami/qq-chat-exporter/releases>）、需要写入的 `config.json` 字段（`paths.qce_dir`）、端口（40653 / 40654）与 Token 位置（`%USERPROFILE%\.qq-chat-exporter\security.json`），以及 `python cli.py sync qce` 验证步骤，Agent 会据此完成安装引导、路径写入与连通验证。

## 一键使用流程

1. 打开「数据导入」页面的 **QQ · QCE 直连** 面板。
2. 点击 **「启动 QCE（自动重启 QQ）」**：
   - 如桌面 QQ 正在运行，会请求确认后自动退出并重新以注入模式启动 `QQ.exe`（自动加载 NapCat + QCE 插件）。
   - QQ 通常会自动登录原账号；若首次需要扫码/确认登录，请在 QQ 窗口完成。
3. 点击 **「刷新状态」**，看到 `QCE 已连接 · NapCat 在线` 即可。
4. 点击 **「同步全部」**、**「仅好友」**、**「仅群聊」**，或先点 **「加载好友与群聊」** 勾选部分会话同步。
   - **增量开关默认不勾选**：默认拉取所选会话在本机的全部缓存消息并按 `msgId` 自动去重；手动勾选「增量模式」后仅从本地最后时间回溯 3 天（`overlap_days`）拉取新消息。
   - 自己在 QQ 发出的消息通过比对 NapCat `selfInfo.uin / uid` 自动识别为 `sender_id='self'`。

## 账号安全与媒体下载策略（重要）

- **不拉云端漫游/云端缓存**：在线同步**不再调用** QCE `/api/messages/fetch`。该接口内部的 `getMsgsBySeqRange` 及群聊序列缺口修复（`repair_group_message_sequence`）会向腾讯服务器请求本机缺失的漫游消息。
- 同步改走 QCE 插件自带的本地桥接（`127.0.0.1:40654`，日志记录于 `logs/qce-runtime.log`），直接调用 QQ NT 内核 `MsgService.queryMsgsWithFilterEx` 查询**本机 SQLite 消息库**（不可用时回退同为本地查询的 `MsgService.getMsgs`），并严格在本地过滤 `[start_ms, end_ms]` 时间窗。本机没有的历史消息直接视为不存在，绝不向服务器补拉。桥接不可用时会直接报错中止，不会回退到云端接口。
- **媒体与头像策略（与手动导出“不下载图片和音频、仅头像”一致）**：
  - 微信（Moect MCP / JSON 导入）：只读取本地快照文本与元数据（`kind`/`text`/`time`/`message_id` 等），**不下载图片、语音、视频或任何媒体文件**；头像仅在本地导出 JSON 自带时记录其本地路径。
  - QQ（QCE 本地同步）：只读取内核消息结构提取文本与元素类型，**不触发 QCE 资源下载管线**，不下载图片、语音、视频、文件；仅将头像 URL（`qlogo.cn`）字符串存入用户表，前端展示时由浏览器按需加载头像缩略图。
  - 注意：在本页面点击「打开 QCE 控制台」后于 QCE 官方网页中发起的导出，资源下载仍遵循 QCE 网页自身的选项（可在导出设置中跳过 image/audio/video/file）。

## 备用方式：手动导出文件导入

也可以点击 **「打开 QCE 控制台」**（自动携带 `security.json` 中的 accessToken 登录），在 QCE 网页中选择会话导出 JSON，然后在导入页的 **本地导出文件夹导入** 卡片中填写导出目录导入。解析器同时支持 QCE 分块导出（manifest + chunks）与 `CleanMessage` 格式，不截断消息条数与文本长度。

## 路径与鉴权配置

- QCE 安装目录自动定位顺序：显式配置（`paths.qce_dir`）→ 环境变量 `QCE_HOME` / `QCE_DIR` → Windows 卸载注册表（`DisplayName`/`Publisher` 含 QQ Chat Exporter / NapCat / QCE 的项）→ 配置目录上级 `QCE*` 文件夹 → 常见位置扫描（`Program Files`、`%LOCALAPPDATA%`、文档 / 桌面 / 下载、应用所在目录的上层相邻目录，以及盘符根目录下名称含 `qce` / `chat-exporter` / `napcat` 且包含 `napimain.exe`、`launcher-user.bat` 或 `napiLoader.bat` 的目录）。可在「数据导入 → 第三方导出工具集成」卡片点击**自动检测并填入配置**，或在「配置管理 → 数据与集成路径」修改 `paths.qce_dir`。
- 默认服务端口：`40653`（`paths.qce_port` 或环境变量 `QCE_SERVER_PORT`）；插件本地桥接默认 `40654`。
- Token：自动读取 `%USERPROFILE%\.qq-chat-exporter\security.json` 的 `accessToken`；如自定义了 `QCE_CONFIG_DIR`，可在配置页手动填写 `paths.qce_token`。
- 本机客户端请求自动绕过系统代理（`trust_env=False`），避免本地回环请求被 `HTTP_PROXY` 转发。
- 一键检测与连通性测试接口：`GET /api/integrations/status`、`POST /api/integrations/detect`（`{"platform": "qce", "apply": true}`）、`POST /api/integrations/test`（`{"platform": "qce"}`）。

## 相关源码模块

- `parsers/qce_client.py`：HTTP 客户端（好友/群分页）、`QCEBridgeClient`（纯本机消息库过滤查询，分页去重与 `getMsgs` 兜底）、桥接端口自动发现、进程探测与 `napimain.exe` 无交互启动。
- `processors/qce_sync.py`：`QCESyncEngine` 多线程本地同步、默认非增量全量本地窗口 + 可选增量回溯窗口、本地同步进度标注。
- `parsers/qq_parser.py`：`QQMessageStore`（WAL + 批量 `INSERT OR IGNORE` + 用户标识不变保护）与 `normalize_qq_raw_message`（兼容 QCE RawMessage 与导出 CleanMessage）。
- `web/app.py`：`/api/qce/status`、`/api/qce/launch`、`/api/qce/sessions`、`/api/qce/sync`。
