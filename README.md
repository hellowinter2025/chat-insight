# Chat Insight · 聊天记录分析工作台

本地优先的 QQ / 微信聊天记录分析系统：读取本机已导出的聊天记录（直连同步或导入导出目录），生成个人年度报告、双人关系报告、群聊年度报告（支持多群合并），并把报告导出成精美图片分享。

> 所有数据、索引、导出图片都保存在你的电脑上；仓库只含源码与文档，不包含任何真实聊天数据、账号、密钥，也不包含任何第三方导出工具。

![Tech](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Tech](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)
![Tech](https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

---

## 选择入口

- **Windows 11 离线安装版**　运行 `dist\ChatInsight-1.0.0-win11-x64-setup.exe`，按中文向导安装后从开始菜单启动。包含 x64 版 Python、.NET、WebView2 和命令行工具。安装和文件导入不依赖系统 Python、.NET 或网络。[安装和数据位置](docs/INSTALL.md) · [构建与验收](docs/PACKAGING.md)
- **Windows 源码版**　完成下方 Python 环境安装后，双击 [start-desktop.bat](start-desktop.bat)。首次编译需要 .NET 10 或更高版本 SDK 和 NuGet 访问权限。运行时需要 .NET 10 桌面运行时和 WebView2。更新客户端源码后运行 `dotnet build desktop -c Release`。
- **命令行**　在项目根目录运行 `.\chat-insight.cmd --help`，其他系统运行 `python cli.py --help`。正常命令无需事先启动服务器。[CLI 用法与测试](docs/CLI.md)
- **浏览器**　运行 `python main.py`。网页服务仍可单独使用。桌面上的统计、配置、导入导出和管理均为 WPF 原生界面。

[界面、文字、架构和数据库评审](docs/WINDOWS.md) 记录了设计依据、功能边界、已复现的问题及验证结果。

## 重要：本项目配合的两个第三方导出工具

**Chat Insight 本身不包含聊天记录读取、解密或导出实现。** 它只负责把本机已有的记录整理进 SQLite，并做统计分析与报告可视化。数据来源是同机运行的两个**独立第三方开源项目**，需要你自行下载安装：

| 用途 | 工具 | 说明 | 作者 / 仓库 | 许可 | 本项目如何对接 | 验证版本 |
|---|---|---|---|---|---|---|
| 微信 4.x | **Moect** | Windows 微信 4.x 聊天记录导出、备份与离线归档工具（提供 `MoectMCP.exe` 本地 MCP 服务与 JSON/HTML 等批量导出） | mofan6 · <https://github.com/mofan6/Moect> | GPL-3.0（主程序开源；部分进阶插件由作者单独提供） | ① 调用 `MoectMCP.exe` 的本地 stdio MCP 工具（`history_status` / `list_conversations` / `read_messages`）读取微信快照；② 解析 Moect 批量导出的 JSON 目录 | Moect 2.x（Windows 微信 4.x） |
| QQ（QQ NT） | **QQ Chat Exporter（QCE）** | 基于 NapCatQQ 的 QQ 聊天记录导出工具，支持 HTML / JSON / TXT / Excel 导出，提供本机 HTTP API 与插件本地桥接 | shuakami · <https://github.com/shuakami/qq-chat-exporter> | GPL-3.0（基于 NapCatQQ） | ① 调用本机 HTTP API（默认 `127.0.0.1:40653`）与插件内置本地桥接（默认 `127.0.0.1:40654`）只读本机已缓存消息；② 导入其导出的 JSON 目录（含分块 `manifest + chunks`） | QCE v6.4.x（Windows Framework 模式；验证 v6.4.4） |

**集成边界与声明**

- Moect 与 QQ Chat Exporter 均为各自作者的独立项目，与本项目**没有隶属、合作或赞助关系**；本项目不打包、不修改、不再分发它们的源码或二进制文件。
- 本项目只通过**本机进程间接口**（stdio / 本地 HTTP）与**用户导出的本地文件**与它们互操作，不复制其代码；两者遵循各自的 GPL-3.0 许可与使用条款，请自行阅读并遵守。
- 第三方工具的接口或导出格式可能随版本更新而变化；如遇不兼容请先参考对方文档，或在本项目提 Issue。
- 完整对接细节见 [MOECT_INTEGRATION.md](MOECT_INTEGRATION.md) 与 [QCE_INTEGRATION.md](QCE_INTEGRATION.md)；全部第三方组件与许可清单见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

**桌面配置**　“导入与同步”页的「第三方导出工具与配置」卡片默认只显示一行安装状态，详细指引收起，点击「展开指引」后才展开：可点「下载 Moect（Releases）/ 下载 QCE（Releases）」打开下载页，点「自动检测并填入配置」定位安装目录，点「复制 Moect / QCE 提示词」把含当前路径与 Releases 地址的提示词发给 AI Agent 代劳；也可在“设置”中手动核对路径后保存。随后在“连接本机工具”中测试连接。使用已有 JSON 时可以直接选文件夹导入。

**网页配置**　「数据同步与导入」页顶部的「第三方导出工具集成」卡片只显示标题与 Moect / QCE 两个状态徽标，详细指引默认收起；点击右侧「展开指引」后才会显示说明、**自动检测并填入配置**（支持环境变量、Windows 卸载注册表、Program Files / `%LOCALAPPDATA%` / 文档 / 桌面 / 下载等常见目录）、每张卡片的 **Releases 下载** 链接与可展开的 **Agent 配置提示词**（「复制 Agent 提示词」一键复制，粘贴给能执行本机命令的 AI Agent 即可代为安装、写配置与验证连通）。

---

## 功能特性

- **双平台接入**：微信经 Moect（`MoectMCP.exe` 直连快照增量同步 / 导出目录导入）；QQ 经 QQ Chat Exporter（QCE，本地桥接直读本机缓存，不拉云端漫游 / 导出 JSON 导入）
- **增量去重**：以平台 `source_id` 建唯一索引，重复同步、多来源写入不产生重复消息
- **报告中心**（三种报告，均支持网页查看与图片导出）：
  - **个人年度报告**：总览、年度日历、好友排行、24 小时节奏、季节趋势、聊天风格、词云、高光时刻、AI 点评
  - **双人关系报告**：两人互动对比、回复与连发、对话节奏、词云、月度亮点、AI 关系点评
  - **群聊年度报告**：群友荣耀榜（发言/码字/全勤/深夜/早起/连发/斗图）、每月话事人、时段与类型分布、热力日历、高光时刻、词云、潜水团；支持**选择多个群合并为一个虚拟群**统计
- **群聊合并规则**：同平台最多 20 个群；各群并列统计不分主副，展示名/封面/页脚完整列出所有群名（自适应字号排版，不加「等」）；同一微信/QQ 好友跨群按同一人合并；成员数取快照并集
- **词云原句检索**：点击任意词查看报告范围内包含它的所有原句，支持分页；合并群报告会标注原句所属群聊
- **精美图片导出**：11 套主题（9 浅色 + 2 深色）、朋友圈九图 / 全维度套图 / 双人专属卡片 / 群年报 5 张分段长图 / 整幅长图，三种昵称和头像展示模式，图片直接写入本地 `导出图片/` 目录
- **多群合并可视化**：网页报告新增「合并群聊构成」板块，长图封面与页脚自动标注合并口径
- **统计与配置**：仪表板图表、关键词分析、用户实名管理、QQ 备注名解析、数据库表浏览、运行日志
- **JSON 导出**：按联系人聚合跨平台私聊记录导出为结构化 JSON（[规范说明](EXPORT_JSON_USAGE.md)）
- **本地化**：前端依赖（Bootstrap / Bootstrap Icons / Chart.js / html2canvas / JSZip）已内置，无外网 CDN 依赖；支持浅色/深色主题

---

## 快速开始

### 1. 环境要求

- Python 3.10+（本次以 3.12 验证）
- Windows 10/11（使用 Moect / QCE 直连时；纯导入、分析、导出功能在 Linux / macOS 同样可用）
- 现代浏览器（Chrome / Edge 最新版）
- 按需安装上面的第三方导出工具：微信数据用 [Moect](https://github.com/mofan6/Moect/releases)，QQ 数据用 [QQ Chat Exporter](https://github.com/shuakami/qq-chat-exporter/releases)；只用其中一个平台时可只装对应工具

### 2. 安装与启动

```bash
git clone https://github.com/hellowinter2025/chat-insight.git ChatInsight
cd ChatInsight

python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

访问 <http://127.0.0.1:5000>。也可以直接运行 `start.bat`（Windows）或 `start.sh`（Linux / macOS）。

**单实例**　桌面端与网页服务都做了排他保护：重复双击 `start.bat` / `start-desktop.bat` 只会把已打开的桌面窗口恢复并前置，不会出现第二个窗口或第二套后台服务；重复运行 `python main.py`（或 `start-web.bat`）会探测到同端口已有 Chat Insight 实例，直接打开已有页面后退出，不再启动第二个 Flask 进程。

### 3. 配置

复制示例配置并按需修改（`config.json` 已被 `.gitignore` 忽略，不会提交）；也可以启动后在页面里配置，或直接点击自动检测自动填写：

```bash
cp config.example.json config.json
```

```jsonc
{
  "database": { "path": "chat_analyzer.db", "cache_kib": 16384, "max_connections": 20 },
  "memory":   { "max_heap_size": "8GB", "batch_size": 5000, "cache_size": 10000 },
  "parsing":  { "max_workers": 32, "chunk_size": 1000, "encoding_retry_count": 3 },
  "api":      { "host": "127.0.0.1", "port": 5000, "debug": false },
  "paths": {
    "wechat_data": "",         // 微信导出目录（可选）
    "qq_data": "",             // QQ 导出目录（可选）
    "moect_mcp": "",           // MoectMCP.exe 路径（留空自动检测）
    "moect_export": "",        // Moect 导出批次扫描目录（留空读取 Moect 自身配置）
    "qce_dir": "",             // QCE 安装目录（留空自动检测）
    "qce_port": 40653,
    "qce_token": ""            // 留空自动读取 %USERPROFILE%\.qq-chat-exporter\security.json
  }
}
```

AI 点评的 API Key 在页面「配置管理 → AI 深度分析配置」中填写，保存到 `ai_config.json`（同样不入库）。

---

## 使用指引

0. **准备第三方工具**：安装 Moect（微信）和/或 QQ Chat Exporter（QQ）。在「数据同步与导入」页顶部查看「第三方导出工具集成」卡片的状态徽标，需要配置时点「展开指引」→「自动检测并填入配置」→「测试连接」。
1. **导入数据**：打开「数据同步与导入」页
   - 微信：推荐「Moect 直连」增量同步；也可填写 Moect 批量导出目录导入（见 [MOECT_INTEGRATION.md](MOECT_INTEGRATION.md)）
   - QQ：使用「QCE 直连」同步本机缓存（见 [QCE_INTEGRATION.md](QCE_INTEGRATION.md)），或在「本地导出文件夹导入」中填写 QCE 导出目录
2. **配置实名**：在「配置管理」中为联系人设置真实姓名（用于跨平台合并身份与展示），支持 QQ 备注名解析
3. **生成报告**：在「报告中心」选择报告类型
   - 个人 / 双人：选择时间范围后生成，任务进度实时更新
   - 群聊：下拉可**多选**群（1 个为单群年报；2–20 个合并为一个虚拟群统计），生成后在新标签页查看
4. **查看与导出**：报告页右上角「导出群年报图片」或「导出图片 · 九图 / 全集」，在弹窗中选择主题、比例、隐私模式和要导出的卡片，生成后自动保存到本地 `导出图片/` 目录
5. **JSON 导出**：在「JSON 导出」页按联系人导出结构化聊天记录，详见 [EXPORT_JSON_USAGE.md](EXPORT_JSON_USAGE.md)

---

## 目录结构概览

```text
.
├── desktop/                # WPF 原生客户端和 WebView2 报告视图
├── packaging/              # 离线安装包、依赖校验与载荷组装
├── desktop_server.py       # 每个窗口独立的本机 HTTP 服务
├── cli.py                  # 无界面导入、统计、生成和导出
├── tests/                  # 合成数据、回归、打印和界面验证
├── main.py                 # 浏览器入口
├── core/                   # 配置、SQLite、日志、通用工具
├── parsers/                # Moect / QCE / QQ 解析与客户端
├── processors/             # 同步引擎、第三方集成检测、头像、名称解析、JSON 导出、数据库管理
├── analyzers/              # 统计与报告生成器（个人 / 双人 / 群聊）
├── reports/                # 统一报告流水线、存储、词云原句检索
├── web/                    # Flask 页面与 REST API（app.py、ai_routes.py）
├── templates/              # Jinja2 页面模板
├── static/                 # CSS / JS / 图标 / 本地 vendor 库
├── docs/ARCHITECTURE.md    # 完整架构设计文档
├── MOECT_INTEGRATION.md    # 微信 Moect 接入说明
├── QCE_INTEGRATION.md      # QQ Chat Exporter（QCE）接入说明
├── THIRD_PARTY_NOTICES.md  # 第三方项目与许可清单
└── EXPORT_JSON_USAGE.md    # JSON 导出格式说明
```

完整分层架构、数据表结构、模块职责、API 清单、前端导出管线与扩展指南见 **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**。

---

## 数据与隐私

- 默认在本机 SQLite 中处理记录。主动开启 AI 点评时，个人报告发送汇总数字，双人报告发送私聊文本样本。网页导出的远程 AI 上传也需要单独开启。头像服务可能联网请求缩略图。
- 同步过程**不下载**图片、语音、视频、文件等媒体内容，只读取文本与元数据；头像仅保存地址或在展示时按需缓存小图。
- 图片可隐藏成员昵称和头像。群名、关键词及原句仍可能识别个人，PDF 和 JSON 也会保留原始信息，分享前请检查。
- `.gitignore` 已排除全部运行期数据：`*.db*`、`data/`、`exports/`、`导出图片/`、`logs/`、`backups/`、`config.json`、`ai_config.json`、`*.log` 等。**请勿把数据库、配置或导出文件提交到公开仓库。**

---

## 许可证

本项目源码以 [MIT License](LICENSE) 发布。第三方工具与内置前端库的许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；其中 Moect 与 QQ Chat Exporter（QCE）不随本项目分发，遵循各自的 GPL-3.0 许可。
