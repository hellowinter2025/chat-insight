# Chat Insight 架构设计文档

> 桌面架构、交互和验证细节见 [Windows 客户端评审](WINDOWS.md)，命令行见 [CLI](CLI.md)。
> 面向读者：维护者、贡献者、二次开发者
> 配套文档：[README.md](../README.md)、[MOECT_INTEGRATION.md](../MOECT_INTEGRATION.md)、[QCE_INTEGRATION.md](../QCE_INTEGRATION.md)、[EXPORT_JSON_USAGE.md](../EXPORT_JSON_USAGE.md)

---

## 1. 项目定位

Chat Insight 是一个**本地优先**的聊天记录分析工作台：把 QQ 与微信（含私聊、群聊）的本地聊天记录同步进 SQLite，进行统计、年度报告、双人关系分析、群聊年度报告（含多群合并）、词云原句检索，并把报告渲染成可直接分享的精美图片（朋友圈九图、全维度套图、群聊长图）。

设计原则：

| 原则 | 说明 |
|---|---|
| 本地优先 | 所有数据、索引、缓存、导出产物都在本机；无云端账号体系，无遥测 |
| 零外网静态依赖 | 前端 Bootstrap / Bootstrap Icons / Chart.js / html2canvas / JSZip 均内置在 `static/vendor/` |
| 增量与去重 | 每条消息带平台 `source_id`（Moect `server_id/message_id`、QCE `msgId`），`(platform, source_id)` 唯一索引保证重复同步不产生重复数据 |
| 免手动导出 | 微信经 Moect MCP 直连快照、QQ 经 QCE 本地桥接直接读取本机缓存，无需反复导出 JSON |
| 不下载媒体 | 只读取文本与元数据，不下载图片/语音/视频/文件；头像按需缓存缩略图 |
| 数据与代码分离 | 数据库、导出、备份、日志、个人配置均在 `.gitignore` 排除，仓库只含源码与文档 |

### 1.1 第三方导出工具与集成边界

Chat Insight 只负责聊天记录的本地入库、统计分析与报告导出，**不包含任何聊天记录读取、解密或导出实现**。数据接入依赖两个独立的第三方开源工具（GPL-3.0，不随本仓库分发）：

| 用途 | 第三方工具 | 作者 / 仓库 | 本项目对接方式 |
|---|---|---|---|
| 微信 4.x | **Moect**（Windows 微信聊天记录导出 / 备份 / 离线归档，提供 `MoectMCP.exe`） | mofan6 · <https://github.com/mofan6/Moect> | 本地 stdio MCP 调用（读微信快照），或解析批量导出 JSON 目录 |
| QQ（QQ NT） | **QQ Chat Exporter（QCE）**（基于 NapCatQQ 的导出工具） | shuakami · <https://github.com/shuakami/qq-chat-exporter> | 本机 HTTP API（40653）+ 插件本地桥接（40654，只读本机缓存），或解析导出 JSON 目录 |

- 本项目仅通过本机进程接口（stdio / 本地 HTTP）和用户导出的本地文件与二者互操作，不复制、不修改、不再分发其代码或二进制；许可与声明见 `THIRD_PARTY_NOTICES.md`。
- 安装位置由 `processors/integrations.py` 统一检测（配置 → 环境变量 → Windows 卸载注册表 → 常见目录），导入页「第三方导出工具集成」卡片提供自动检测、测试连接与下载/文档入口。
- 第三方界面与许可清单见 `THIRD_PARTY_NOTICES.md`。

---

## 2. 技术栈

| 层次 | 选型 |
|---|---|
| 后端 | Python 3.10+、Flask 3.x，入口为 `web/app.py` |
| 数据存储 | SQLite（WAL 模式、表达式/覆盖索引、`sqlite3` 直连） |
| 文本分析 | jieba 分词（独立进程池 Worker）、正则清洗、自定义词云统计 |
| Windows | .NET 10 WPF，系统 Fluent 主题，WebView2 报告视图 |
| AI 分析 | OpenAI 兼容 Chat Completions 接口（默认 NVIDIA 托管端点，可配置 Base URL / 模型 / API Key） |
| 前端 | 原生 ES2017+ JavaScript（无打包步骤）、Jinja2 模板、Bootstrap 5.3.3、Bootstrap Icons 1.11.3、Chart.js、html2canvas、JSZip |
| 图片导出 | 浏览器 Canvas 原生绘制（1080px 宽基准）+ 前端编码 JPG/PNG + 后端 Base64 落盘到本地目录 |
| 外部集成（第三方，不随仓库分发） | 微信：Moect 2.x（`MoectMCP.exe` stdio JSON-RPC）；QQ：QQ Chat Exporter（QCE）v6.4.x（本机 HTTP API + 本地桥接端口） |

---

## 3. 总体架构

### 3.1 分层视图

```mermaid
flowchart TB
    subgraph L1["接入层 · 浏览器"]
        UI["Jinja2 页面模板<br/>仪表板 / 导入 / 报告中心 / 报告查看 / 配置 / 日志"]
        JS["原生 JS 模块<br/>app.js · report_center.js · report_export*.js"]
    end

    subgraph L2["Web 层 · Flask"]
        APP["web/app.py<br/>页面路由 + REST API + TTL 缓存"]
        AIB["web/ai_routes.py<br/>Blueprint /ai"]
    end

    subgraph L3["业务层"]
        IMP["数据接入<br/>parsers/* · processors/moect_sync · qce_sync · qq_group_repair"]
        ANA["分析引擎<br/>analyzers/* · reports/generator · group/duo generators"]
        REP["报告与检索<br/>reports/storage · word_context · generator"]
        EXP["导出与运维<br/>chat_exporter · database_admin · config_manager · avatar_service"]
    end

    subgraph L4["数据层"]
        DB[("SQLite<br/>chat_analyzer.db (WAL)")]
        FS[("本地文件系统<br/>data/ 日志/备份/导出图片")]
    end

    EXT1["Moect MCP<br/>MoectMCP.exe"]:::ext
    EXT2["QCE / QQ NT 本机缓存<br/>NapCat 桥接"]:::ext
    EXT3["AI Chat Completions<br/>OpenAI 兼容端点"]:::ext

    UI --> JS --> APP
    JS --> AIB
    APP --> IMP
    APP --> ANA
    APP --> REP
    APP --> EXP
    AIB --> ANA
    IMP --> EXT1
    IMP --> EXT2
    IMP --> DB
    ANA --> DB
    REP --> DB
    EXP --> DB
    ANA --> EXT3
    EXP --> FS
    classDef ext fill:#f5f5f5,stroke:#999,stroke-dasharray:4 3;
```

### 3.2 一条数据的完整旅程

```mermaid
sequenceDiagram
    autonumber
    participant C as 浏览器
    participant F as Flask (web/app.py)
    participant S as 同步引擎<br/>moect_sync / qce_sync
    participant P as 解析器 / 归一化
    participant D as SQLite
    participant G as 报告生成器
    participant E as 导出模块 (Canvas)
    participant FS as 本地导出目录

    C->>F: 触发同步（/api/moect/sync 或 /api/qce/sync）
    F->>S: 启动后台任务（进度写入 progress）
    S->>P: 拉取原始消息（Moect MCP / QCE 本地桥接）
    P->>D: 批量 INSERT OR IGNORE（source_id 唯一索引去重）
    S-->>C: 轮询进度 /api/import/progress/<task_id>
    C->>F: 生成报告（/api/reports/generate、/api/group/report、/api/duo/report）
    F->>G: 读取消息 → 统计/排行/词云/高光/AI
    G->>D: 写入 reports（report_data JSON）
    F-->>C: 返回 report_id，新标签页打开 /report-view/<id>
    C->>F: GET /api/reports/<id> → 渲染网页报告
    C->>E: 打开导出弹窗 → Canvas 绘制卡片/长图
    E->>F: POST /api/group|personal/report/export-images（base64）
    F->>FS: 写入 导出图片/群聊年报|个人年报/<名称>_<起>_<止>_<随机后缀>/
```

---

## 4. 目录结构

```text
ChatInsight/
├── desktop/                    # WPF 原生窗口、页面及 HTTP 客户端（App.xaml.cs 负责单实例互斥）
├── desktop_server.py           # 本机随机端口与会话请求头
├── cli.py                      # 命令行入口
├── tests/                      # 离线回归与浏览器、桌面测试
├── main.py                     # 单进程入口：加载配置 → 初始化数据库/预热 → 启动 Flask
├── requirements.txt            # Python 依赖
├── start.bat / start-web.bat / start.sh / start_system.bat  # 一键启动脚本
├── README.md                   # 项目说明（公开仓库首页）
├── docs/ARCHITECTURE.md        # 本文件：系统架构
├── MOECT_INTEGRATION.md        # 微信 Moect 接入说明
├── QCE_INTEGRATION.md          # QQ Chat Exporter（QCE）接入说明
├── THIRD_PARTY_NOTICES.md      # 第三方工具、前端库与依赖的许可清单
├── EXPORT_JSON_USAGE.md        # 按联系人导出 JSON 的字段规范
├── core/                       # 基础设施：配置、SQLite、日志、通用工具
│   ├── config.py               # 配置加载（config.json + 默认值合并）
│   ├── cache.py / sqlite_options.py  # 查询缓存和 SQLite 页缓存预算
│   ├── database.py             # 建表、索引、连接工厂（WAL/PRAGMA）
│   ├── logger.py               # 导入/运行日志（logs/）
│   └── utils.py                # 编码检测、文件哈希、时间/文本工具
├── parsers/                    # 数据源适配与解析
│   ├── wechat_parser.py        # 微信入口（委托 Moect 导出解析）
│   ├── moect_parser.py         # Moect 2.x 导出目录解析
│   ├── moect_mcp.py            # MoectMCP.exe stdio JSON-RPC 客户端 + 安装位置检测
│   ├── moect_dedup.py          # 旧格式（无 source_id）微信消息孪生行吸收
│   ├── qce_client.py           # QCE HTTP 客户端 + 本地桥接 + 启动辅助 + 安装位置检测
│   ├── qq_parser.py            # QQ JSON 解析、消息归一化、批量入库
│   └── qq_remark_parser.py     # QQ 备注名真实姓名解析（规则 + 学习）
├── processors/                 # 数据加工与后台任务
│   ├── moect_sync.py           # 微信 Moect 直连同步引擎
│   ├── qce_sync.py             # QQ QCE 直连同步引擎（仅本机缓存）
│   ├── integrations.py         # 第三方导出工具集成：元数据、自动检测、状态汇总、连通性测试
│   ├── qq_group_repair.py      # QQ 群归属修复 / 全量补导工具
│   ├── stream_processor.py     # 流式文件分析器与通用进度跟踪
│   ├── name_resolver.py        # QQ 备注姓名解析器
│   ├── avatar_service.py       # 头像解析、联网下载、磁盘缓存与群成员头像令牌
│   ├── incremental_updater.py  # 增量更新与数据备份
│   ├── statistics.py           # 轻量统计处理器（排行、年度、时段、热力）
│   ├── config_manager.py       # 用户/导入历史/配置持久化
│   ├── database_admin.py       # 数据库表浏览与行级增删改
│   └── chat_exporter.py        # 按联系人/群聚合导出 JSON（schema v2.0）
├── analyzers/                  # 分析器（报告数值计算）
│   ├── keyword_utils.py        # 词云清洗、抽取、分组统计
│   ├── ai_analyzer.py          # NVIDIA/AI 分析器与 AI 配置管理
│   ├── personal_analyzer.py / enhanced_personal_analyzer.py  # 个人深度分析
│   ├── duo_analyzer.py / enhanced_duo_analyzer.py            # 双人分析
│   ├── dual_ranking_analyzer.py / chat_type_analyzer.py      # 排行与私聊/群聊口径
│   ├── duo_report_generator.py     # 双人报告生成器（/api/duo/*）
│   └── group_report_generator.py   # 群聊年度报告生成器（单群/多群合并）
├── reports/                    # 统一报告与存储
│   ├── models.py               # 报告数据模型定义
│   ├── generator.py            # 个人/双人统一生成流水线（进度、并发、口径过滤）
│   ├── images.py / render.py   # 图片校验、落盘和无界面导出
│   ├── storage.py              # reports / report_exports 表读写与列表
│   └── word_context.py         # 词云词 → 原句检索（跨群合并标注所属群）
├── utils/                      # 运行时辅助
│   ├── config.py               # 兼容旧导入，转发至 core.config
│   ├── memory_manager.py       # 内存上限控制
│   ├── progress_tracker.py     # 任务进度（轮询，单调不回退 + 终态保护）
│   ├── thread_pool.py          # 线程池
│   ├── text_clean.py           # 词云文本清洗与确定性抽样（主进程/分词子进程共用）
│   ├── keyword_worker.py       # jieba 分词子进程 Worker（清洗 + 分词分片）
│   ├── report_accumulators.py  # 基础统计/时间分布可合并累加器（读取子进程与分析阶段共用）
│   ├── message_scan.py         # 消息并行扫描（主键分区两阶段 + 常驻进程池，口径判定唯一实现）
│   └── person_identity.py      # 同一人跨平台（QQ + 微信）账号归并：展示名与展示 uid 映射
├── web/
│   ├── app.py                  # Flask 应用、页面路由、全部 REST API
│   └── ai_routes.py            # AI 配置/测试/模板/状态蓝图
├── templates/                  # Jinja2 页面模板（base + 各功能页 + 独立报告页）
├── static/
│   ├── css/custom.css          # 主题样式（浅色/深色、组件、报告、导出弹窗）
│   ├── js/                     # 前端逻辑（见 §11）
│   ├── images/                 # 应用图标与 favicon
│   └── vendor/                 # 本地化的第三方前端库
├── data/                       # 运行时缓存（头像、用户映射）——不入库
├── exports/                    # JSON 导出默认目录——不入库
├── logs/                       # 运行/报告日志——不入库
└── backups/                    # 数据库与报告备份——不入库
```

> 运行时数据目录（`data/`、`exports/`、`logs/`、`backups/`、根目录数据库、`config.json`、`ai_config.json`、`导出图片/` 等）默认不进入 Git，详见 §13。

---

## 5. 启动与运行时

### 5.1 启动链路（`main.py`）

1. 设置 stdout/stderr 为 UTF-8，并把项目根目录加入 `sys.path`。
2. `from web.app import app, init_app` 导入 Flask 应用；`from core.config import config` 读取 `config.json`（与内置默认值深度合并）。
3. `init_app()`：
   - `core.database.init_db()`：建表、补列、重建/创建索引、设置 WAL 等 PRAGMA（幂等，进程内仅执行一次）。
   - 启动两个 **daemon 预热线程**（不阻塞首屏）：
     - 5 秒后：`backfill_user_avatar_urls()` + `prewarm_avatar_cache(workers=8)`；
     - 3 秒后：`warmup_self_sender_ids()`（首次扫描 QQ 私聊 `json_extract` 约 3s）、`warmup_scan_pool()`（12 进程消息扫描池）、`warmup_keyword_pool()`（jieba 分词池）依次预热；桌面桥接进程 `desktop_server.py` 也做同样的预热。
4. `app.run(host, port, debug, threaded=True)` 启动 Flask 开发服务器（默认 `127.0.0.1:5000`）。

**单实例约束**　网页版启动前先以 `logs/chatinsight_<port>.lock`（写入持有者 PID）获取排他锁，并检查端口：若已有存活的 Chat Insight 实例占用同一端口则直接打开其页面并以 0 退出；若端口被其它程序占用则报错退出；旧版本实例（无锁文件）通过探测 `/api/integrations/status` 识别。桌面端由 `desktop/App.xaml.cs` 持有 `Local\ChatInsight.Desktop.SingleInstance` 命名互斥量，重复启动时唤醒并前置已有主窗口后退出，从而保证前台窗口与它的私有 `desktop_server.py` 桥接进程都只有一个；`--render` 无界面渲染进程不参与该互斥量，可按需并发。

### 5.2 运行时缓存与失效

查询结果使用 `core/cache.py`。Web 响应上限为 128 项，采用单调时钟和 LRU 淘汰。头像目录和本人标识分别使用单项缓存。每个缓存用一条长连接检查 SQLite `PRAGMA data_version`，其他进程或连接提交的数据变动会让下次读取重新计算。查询期间如果发生清空，旧结果不会写回新一代缓存。手动刷新、导入和同步也会主动清空响应缓存。

### 5.3 SQLite 连接策略

| PRAGMA | 值 | 目的 |
|---|---|---|
| `journal_mode` | `WAL` | 读写并发，页面查询不被同步写阻塞 |
| `synchronous` | `NORMAL` | 兼顾性能与安全 |
| `busy_timeout` | 30000 ms | 长事务/批量写入时等待而非报错 |
| `cache_size` | 默认 `-16384`（16 MiB）；报告读取按内存自适应 128 MiB ~ 1 GiB | 通过 database.cache_kib 调整主要读写连接的建议页缓存 |
| `mmap_size` | 默认 1 GiB；报告读取按内存自适应 512 MiB ~ 2 GiB | 加速只读扫描 |
| `temp_store` | `MEMORY` | 临时表/排序走内存 |
| `wal_autocheckpoint` | 20000 页 | 控制 WAL 体积 |

业务代码统一通过 `core.database.db_manager.get_connection()` 或 `web.app.db_connect()` 创建连接；每个请求/任务短连接，不跨线程共享。

---

## 6. 数据层设计

### 6.1 核心表

```sql
-- 用户/会话（私聊对象、群聊会话、平台账号）
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,            -- 'wechat' | 'qq'
    identifier TEXT NOT NULL,          -- wxid / 群 room id / QQ 号 / 群号
    real_name TEXT NOT NULL,           -- 显示名（联系人名或群名）
    nickname TEXT,                     -- 原昵称
    avatar_url TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(platform, identifier)
);

-- 消息主表（所有平台、所有会话统一存储）
CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,                   -- 所属会话（users.id）
    chat_type TEXT NOT NULL,           -- 'private' | 'group'
    chat_name TEXT,
    sender_id TEXT NOT NULL,           -- 'self' | 对方 wxid | QQ uin | 群内成员 id
    message TEXT,
    timestamp DATETIME NOT NULL,       -- 本地自然时间 'YYYY-MM-DD HH:MM:SS'
    message_type TEXT,                 -- text/image/emoji/voice/video/file/link/quote/reply/...
    platform TEXT NOT NULL,
    raw_data TEXT,                     -- 原始消息 JSON（保留发送者名/群名片/原平台元数据）
    imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    source_id TEXT,                    -- 原平台消息 ID（去重）
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- 导入历史（文件/直连批次）
CREATE TABLE import_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_name TEXT,
    import_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    message_count INTEGER,
    status TEXT DEFAULT 'success'
);

-- 群成员昵称映射（QQ 群名片 / 原昵称，QQ 群修复/入库时维护）
CREATE TABLE qq_member_names (
    group_code TEXT NOT NULL DEFAULT '',
    uin TEXT NOT NULL,
    group_card TEXT NOT NULL DEFAULT '',
    nick TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (group_code, uin)
);
```

报告相关表（`reports/storage.py` 管理）：

```sql
CREATE TABLE reports (
    id TEXT PRIMARY KEY,               -- UUID
    report_type TEXT NOT NULL,         -- 'personal' | 'duo' | 'group'
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    generated_at TIMESTAMP NOT NULL,
    report_data TEXT NOT NULL,         -- 完整报告 JSON（前端渲染与导出都以此为准）
    status TEXT DEFAULT 'completed',
    ai_enabled BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE report_exports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id TEXT NOT NULL,
    export_type TEXT NOT NULL,
    export_path TEXT,
    exported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (report_id) REFERENCES reports(id)
);
```

### 6.2 索引与查询优化

| 索引 | 用途 |
|---|---|
| `idx_messages_platform_source (platform, source_id) WHERE source_id IS NOT NULL` | 唯一去重（多来源同步/重复导入） |
| `idx_messages_user_ts (user_id, timestamp)` | 按会话/时间段扫描与用户排行 |
| `idx_messages_platform_chat_user (platform, chat_type, user_id)` | 平台 + 会话类型聚合 |
| `idx_messages_user_day (user_id, substr(timestamp,1,10), platform)` | 日期去重、年度统计（index-only） |
| `idx_messages_hour_expr (CAST(substr(timestamp,12,2) AS INTEGER))` | 24 小时分布（index-only） |
| `idx_messages_weekday_cov (strftime('%w', timestamp), timestamp)` | 星期分布、热力日历 |
| `idx_messages_ts_user (timestamp, user_id)` / `idx_messages_date_expr` | 时间区间过滤 |
| `idx_messages_legacy_wechat` / `idx_messages_legacy_qq` | 旧格式无 `source_id` 孪生行快速定位 |

### 6.3 去重与消息标识

- **主键去重键**：`(platform, source_id)` 唯一索引 + `INSERT OR IGNORE`。
  - 微信（Moect）：`source_id = server_id / message_id`。
  - QQ（QCE）：`source_id = msgId`（群消息拼接会话标识）。
- **旧库兼容**：升级时自动 `ALTER TABLE chat_messages ADD COLUMN source_id TEXT`；历史无 `source_id` 的微信行由 `parsers/moect_dedup.py` 在导入时吸收合并（保留新行、删除孪生旧行），避免同一消息双份。
- **自己发送的识别**：
  - 微信：`sender_id='self'`，或原始字段 `isSend` / `sender_display_name`。
  - QQ：与登录账号 UIN/UID 比对（`selfInfo`、私聊记录中的本人 sender 集合），归一为 `sender_id='self'`。

---

## 7. 数据接入层

### 7.1 微信 · Moect（第三方工具，本项目仅对接）

Moect 为 mofan6 的独立开源项目（GPL-3.0，<https://github.com/mofan6/Moect>），不随本仓库分发。本项目支持两条路径，共用 `(platform, source_id)` 去重：

| 路径 | 入口 | 实现 |
|---|---|---|
| A. 直连同步（推荐） | 导入页「微信 · Moect 直连」面板 | `processors/moect_sync.py` + `parsers/moect_mcp.py` |
| B. 导出目录导入 | `/api/import/wechat` | `parsers/moect_parser.py`（`WeChatParser` 为其别名入口） |

**A. MCP 直连**

- `MoectMCPClient`：纯标准库 stdio JSON-RPC 客户端。`find_mcp_exe()` / `moect_detection()` 定位 `MoectMCP.exe` 的顺序：`config.paths.moect_mcp`（支持填安装目录）→ 环境变量 `MOECT_MCP_EXE` → `PATH` → Windows 卸载注册表（`DisplayName`/`Publisher` 含 Moect）→ `Program Files` / `%LOCALAPPDATA%` / `%LOCALAPPDATA%\Programs` / 各盘符 `Program Files`、`Apps`、`Program` 下的 `Moect` → 数据目录 `%LOCALAPPDATA%\Moect`；导出目录读取 Moect 自身 `config.json` 的 `export_dir`，回退 `文档\Moect\exports`。
- 调用工具：`history_status`（快照来源/版本/完整性）、`list_conversations`（会话列表）、`read_messages`（分页，每页最多 50 条，时间倒序）、`search_history` / `analyze_history`、`refresh_history`（请求 Moect 刷新快照）。
- `MoectSyncEngine`：按会话分页从新到旧回溯；遇到本地已存在的 `message_id` 立即停止（增量）；会话最后一条时间不晚于本地时整会话跳过；默认 4 线程并发（每个线程独立 MCP 进程），写入数据库时串行加锁并合并提交；窗口切片（`_sync_session_windows`）避免单会话过大。
- 不下载任何媒体，只读取文本与元数据。

**B. 导出目录解析（`MoectExportParser`）**

```text
批量导出_YYYY-MM-DD_HH-MM-SS/
  0001 会话名/
    会话名_<hash>.json      # {"metadata": {...}, "messages": [...], "count": N}
    会话名_<hash>_assets/   # 头像与媒体资源（本系统不下载媒体）
```

- `metadata.session` 含 `@chatroom` → `chat_type='group'`；`metadata.name` 写入 `users.real_name`（群聊加「群聊」前缀语义）与 `chat_name`。
- `kind` → `message_type` 归一化：`text / image / emoji / voice / video / file / quote / link / appmsg / miniprogram / chatrecord / card / location / hongbao / voip / live / system / other`。
- `is_sender=true` → `sender_id='self'`；否则私聊取对方 wxid，群聊取发送者 wxid。
- 原始消息完整保留到 `raw_data`（去掉体积最大的 `avatar_url`，补充 `isSend`、`senderDisplayName` 兼容字段）。
- 写入 `import_history`，重复导入自动跳过。

### 7.2 QQ · QQ Chat Exporter（QCE，第三方工具，本项目仅对接）

QCE 为 shuakami 的独立开源项目（GPL-3.0，基于 NapCatQQ，<https://github.com/shuakami/qq-chat-exporter>），验证版本 v6.4.4（Windows Framework 模式），不随本仓库分发。

- **定位与启动**：`resolve_qce_dir_info()` / `qce_detection()` 按「显式配置 → 环境变量 `QCE_HOME`/`QCE_DIR` → 注册表卸载项 → 配置目录上级 `QCE*` → 常见位置扫描（Program Files、`%LOCALAPPDATA%`、文档/桌面/下载、应用目录上层相邻目录、盘符根目录名称含 qce/chat-exporter/napcat 且含启动器的目录）」定位安装目录；`parsers/qce_client.py` 的 `launch_qce()` 可结束正在运行的桌面 QQ 并以注入模式重启（自动加载 NapCat + QCE 插件），或由用户在 QCE 控制台手动操作。
- **鉴权**：读取 `%USERPROFILE%\.qq-chat-exporter\security.json` 中的 `accessToken`（可用 `QCE_CONFIG_DIR` 重定向，或配置 `paths.qce_token`）；服务端口默认 `40653`（`paths.qce_port` / `QCE_SERVER_PORT`）。本机请求设置 `trust_env=False` 绕过系统代理。
- **本地优先策略**：
  - `QCEClient`：QCE HTTP API（好友/群分页、会话列表）。
  - `QCEBridgeClient`：调用 QCE 自带的本地桥接（默认 `127.0.0.1:40654`），直接访问 QQ NT 内核 `MsgService.queryMsgsWithFilterEx` 查询**本机 SQLite 消息库**（不可用时回退 `MsgService.getMsgs`，同为本地查询），并严格按 `[start_ms, end_ms]` 过滤。**不调用**会向云端补拉的 `/api/messages/fetch`；桥接不可用直接报错中止。
  - 媒体：只提取文本与元素类型，不触发资源下载；头像仅保存 `qlogo.cn` URL 字符串，由前端按需加载。
- **`QCESyncEngine`**：`list_sessions()` 列表；`sync(session_keys, chat_types, incremental, overlap_days, workers)` 多线程同步；默认全量本地窗口，勾选「增量模式」时从本地上次时间回溯 3 天（`overlap_days`）；按 `msgId` 去重。
- **解析与入库（`parsers/qq_parser.py`）**：
  - `normalize_qq_raw_message` 统一兼容 QCE `RawMessage` 与导出 `CleanMessage`；拆分群成员字段：`group_card`（群名片）、`nick`（原昵称）、`remark`（好友备注，仅作参考，展示时绝不优先）。
  - `QQMessageStore`：WAL + 批量 `INSERT OR IGNORE`；用户标识（`users` 的 `(platform, identifier)`）保持不变，避免外键断裂；群成员昵称写入 `qq_member_names`。
  - 群号来源：文件名 `group_<群名>_<群号>_<日期>.json` 或原始会话元数据；不使用群名中的数字（如「2028届」）或发送者 UIN 充当群号。
  - 系统消息发送者归一为 `'系统'`。
- **手动导出导入**：`/api/import/qq` 接收 QQ 导出文件夹；兼容 QCE 分块导出（`manifest + chunks`）与 `CleanMessage` 格式。
- **QQ 群数据修复工具（`processors/qq_group_repair.py`）**：一次性/幂等脚本，用于修复历史群归属错乱：扫描导出文件 → 按群号归并规范群会话 → 重建 `qq_member_names` → 事务原子替换群消息 → 清理孤儿群 `users` 行（不误删私聊联系人）。

### 7.3 第三方集成检测与引导（`processors/integrations.py`）

- 统一维护 Moect / QCE 的元数据（作者、仓库、下载与文档地址、许可、适配版本、对接说明、使用步骤）与状态汇总：`integration_status()` 返回两者的「配置路径 / 自动检测路径 / 来源（configured / detected / missing）/ 是否安装 / Token 状态 / 问题列表 / `prompt`（`agent_prompt()` 生成的 Agent 配置提示词，含项目目录、配置文件绝对路径、当前检测状态、Releases 下载地址、分步指令与约束）」。
- `detect_and_apply(platforms, apply, overwrite)`：重新扫描并可选写入 `config.json`（默认只填补空值或修正失效路径，不覆盖有效配置）。
- `test_integration(platform)`：Moect 启动一次 `MoectMCP.exe` 调 `history_status`；QCE 探测本机 HTTP 服务、NapCat 在线与 Token 状态，返回成功信息或修复提示。
- 对应接口：`GET /api/integrations/status`、`POST /api/integrations/detect`、`POST /api/integrations/test`；导入页顶部「第三方导出工具集成」卡片与配置页「数据与集成路径」自动检测按钮均调用这些接口。

### 7.4 进度与历史

- 导入/同步任务在内存 `progress` 字典登记任务，前端轮询 `GET /api/import/progress/<task_id>`。
- 每次导入/同步写入 `import_history`，页面展示最近批次与耗时。

---

## 8. 处理层（processors）

| 模块 | 职责 |
|---|---|
| `moect_sync.py` | 微信 Moect 直连同步引擎（见 §7.1） |
| `qce_sync.py` | QQ QCE 本地同步引擎（见 §7.2） |
| `integrations.py` | 第三方导出工具（Moect / QCE）集成：元数据、安装位置自动检测与写回配置、状态汇总、连通性测试（见 §7.3） |
| `qq_group_repair.py` | QQ 群归属修复、规范群重建、`qq_member_names` 维护 |
| `avatar_service.py` | 头像统一服务：微信本地头像 blob/URL 解析、QQ 头像 URL（`qlogo.cn`）、`users.avatar_url` 规范化、本地磁盘缓存（`data/avatar_cache/`、`data/qq_member_avatars/`）、报告头像令牌替换（`normalize_report_avatars`）、群成员头像令牌登记（`group_member_avatar_token` / `get_group_member_avatar`）、启动预热 |
| `name_resolver.py` | QQ 备注名解析：数字分割、姓氏匹配、分词、候选打分、手动纠错与反馈学习 |
| `stream_processor.py` | 文件结构探测、流式读取、耗时统计；`ProgressTracker` 通用进度封装 |
| `incremental_updater.py` | 增量更新判定、数据备份与恢复 |
| `statistics.py` | 轻量统计：消息排行、年度统计、小时/星期活跃、关键词、类型分布、增长趋势、热力图、用户报告 |
| `config_manager.py` | 用户信息（`users`）、导入历史、配置项的持久化封装 |
| `database_admin.py` | 数据库管理页后端：表清单、分页行查询、行更新/删除（白名单表名与列） |
| `chat_exporter.py` | 按联系人聚合跨平台私聊 JSON（schema v2.0，见 `EXPORT_JSON_USAGE.md`）；按群聚合导出；默认阈值 200 条；`index.json` 索引 |

---

## 9. 分析与报告层

报告体系分为三条产品线，最终都以一份 JSON 存入 `reports.report_data`，网页与图片导出都消费同一份 JSON。

```mermaid
flowchart LR
    A["report_center.js"] -->|个人| R1["/api/reports/generate"]
    A -->|双人| R2["/api/duo/report"]
    A -->|群聊 1..N 群| R3["/api/group/report"]
    R1 --> G1["UnifiedReportGenerator<br/>reports/generator.py"]
    R2 --> G2["DuoReportGenerator<br/>analyzers/duo_report_generator.py"]
    R3 --> G3["GroupReportGenerator<br/>analyzers/group_report_generator.py"]
    G1 --> DB[("reports 表")]
    G2 --> DB
    G3 --> DB
    DB --> V["/report-view/<id><br/>report_center.js 渲染"]
    DB --> E1["report_export.js<br/>九图 / 套图 / 双人"]
    DB --> E2["report_group_export.js<br/>群年报 5 张长图 / 整幅长图"]
```

### 9.1 统一个人/双人报告流水线（`reports/generator.py`）

- **入口**：`POST /api/reports/generate`（`type: personal`）；任务异步入线程池，返回 `task_id`，前端每 400ms 轮询 `/api/reports/progress/<task_id>`。
- **参数**：`start_date`、`end_date`、`ranking_limit`（1–100，默认 20）、`enable_ai`、`type`。
- **阶段**（括号内为 `ProgressTracker` 上报的进度区间，均带真实计数/阶段文案）：
  1. 校验参数 → `ProgressTracker` 建任务（0–1%）；
  2. 读取本人标识、群成员快照与消息总数（1–4%）；
  3. **并行加载**（`_load_personal_messages` → `utils/message_scan.py`，4–57%）：
     - 按主键 `id` 区间切成 `进程数 × 3` 个分片（16 逻辑核 → 12 进程 × 36 片），交给常驻 `spawn` 进程池；消息数 < 15 万时或并行异常时回退单进程（`_load_personal_messages_serial`，两者结果逐条一致）；
     - 第一阶段（4–8%）只读群聊 `user_id/sender_id` 得到各群去重发言人，全局判定大群（成员快照数或去重发言人数 > 80）；
     - 第二阶段（8–57%，按已完成分片的实际行数上报 `已读取 / 总数`）读取全字段，在子进程内完成「是否本人（微信 `raw_data` 的 `instr` 判定 + QQ 本人号）→ 字数 → 群聊水合统计 → 基础统计与时间分布累加」，只为计入主统计的消息返回紧凑元组（大群他人消息只计数不返回）；子连接遇 WAL `readonly/locked` 瞬态错误会退避重试；
     - 仍是不 JOIN `users`、不取回 `raw_data` 给主进程；报告主连接按物理内存自适应放大页缓存/mmap（32GB 机器 1GB / 2GB）；年度这类大跨度查询走 `NOT INDEXED` 全表顺序扫描（子进程共享 mmap 页）；
  4. **群聊口径**（在子进程内完成）：自己在群里发的消息**全部计入**；他人发送的消息：群成员数 ≤ 80 的小群计入，> 80 大群不计入总览与曲线；同时累计 `group_analysis` 水群统计（水群条数、大群/小群分布等）；
  5. 主进程合并分片结果（58–66%）：按时间稳定排序后构建计入统计的消息字典（带已计入条数），汇总水群统计；基础统计与时间分布已由子进程并行算完（`utils/report_accumulators.py` 的 `BasicAccumulator` / `TimeAccumulator`，与单进程分析函数共用同一实现，逐字段一致）；
  6. 并发执行剩余分析（66–92%）：社交关系（好友排行、月度挚友、回复比、平均回复时长、连续聊天天数、最长连发等）、深度统计（含词云清洗/分词，按分片上报子进度）；完成进度按剩余任务耗时权重加权，进度百分比单调递增；
  7. `_aggregate_results` 汇总为报告 JSON，写入 `reports` 表，`complete(task_id, report_id)`（92–100%）。
- **进度语义**：`ProgressTracker.update` 保证百分比只增不减（取 `max(当前, 新值)` 并钳制在 0–100），任务进入 `completed/failed/cancelled` 终态后拒绝任何后续覆盖，前端不会出现进度倒退或“完成后又回到处理中”。
- **同一人跨平台归并**（`utils/person_identity.py`）：同一个人可能同时有 QQ 与微信两条 `users` 记录，报告里按「人」而不是按账号统计。归并规则：
  - 以规范化（去首尾空白、压缩连续空白、转小写）的 `real_name` 与 `nickname` 作为身份 token，用并查集把共享任一 token 的账号合并为一组（例：微信实名「顾浚籍」与 QQ 实名/昵称「顾浚籍」合并）；
  - 群聊账号（`real_name` 以「群聊」开头）不参与归并；纯数字且长度 ≥ 5 的 token（QQ 号之类）不算身份；`identifier` 不作 token；
  - 单字昵称仅在整张 `users` 表中存在同字符串实名时才参与（用于「仲周文硕」这类微信实名 + 单字昵称的情况）；
  - 组内展示名优先选「不是组内任何账号昵称的实名」→ 任意实名 → 昵称 → `identifier` → `用户{uid}`；
  - 个人报告读取阶段用它替换每人的展示名，因此好友排行、占比榜单、月度挚友、深度统计时间线都按同一人聚合；合并后好友的头像与 `user_id` 取组内消息最多的账号；平台标签合并展示为 `QQ + 微信`；
  - 与本人自己的 QQ / 微信号相关的小号也按同一规则合并（例如「小号」组）。
- **占比榜单口径**：`social_analysis` 含 `high_send_ratio`（我最主动：我方发送占比最高）与 `high_receive_ratio`（他最主动：对方发送占比最高），仅一对一私聊，默认只统计双方合计 > 150 条的好友，候选池最多 100 人；`low_send_ratio`（我最被动）同理；非真人系统联系人（文件传输、微信团队、服务通知、订阅号、QQ 邮箱提醒、群助手等）会被排除。
- **兼容**：旧的 `_load_messages` + `_apply_group_scope` 仍保留（供旧调用/脚本使用），其口径与新路径一致。
- **数据模型**：`reports/models.py`（`BasicStats`、`TimeDistribution`、`FriendRanking`、`SocialRelations`、`AIAnalysis`、`ReportMetadata`、`PersonalReport`、`DuoReport`、`ReportType`、`ReportStatus` 及转换器）。

### 9.2 总览统计（未入库的即时查询）

`analyzers/statistics_analyzer.py`（`ChatStatisticsAnalyzer`）供仪表板/统计页的即时查询：

- `get_basic_stats`、`get_hourly_distribution`、`get_daily_distribution`、`get_monthly_distribution`
- `get_friend_rankings`（总/发送/接收）、`get_average_message_length`、`get_daily/monthly_best_friends`、`get_hourly_top_friends`
- `get_response_ratio_rankings`、`get_average_response_time`、`get_keywords_analysis`（jieba / 简单两种模式）
- `generate_comprehensive_report`

`processors/statistics.py` 提供另一组轻量统计供 API 使用。两者都直接查询 SQLite（聚合下推 SQL，利用索引）。

- `get_friend_rankings`（总/发送/接收）与 `get_response_ratio_rankings` 先按 `user_id` 聚合，再按 `utils/person_identity.py` 的展示名把同一人的 QQ + 微信账号合并为一条，平台字段为 `qq+wechat` 形式；合并组的活跃天数按组内全部 `user_id` 重新 `COUNT(DISTINCT 日期)` 计算。
- 首页高频联系人接口 `GET /api/stats/ranking` 同样按展示名合并联系人（平台字段返回 `platforms` 数组，`primary_platform` 为消息最多的平台）；群聊账号按 `('g', uid)` 独立成行不跨平台合并，未知用户不合并。

### 9.3 双人关系报告（`DuoReportGenerator`）

- **入口**：`GET /api/duo/candidates`（选择聊天对象，可选「我」与某位好友）、`POST /api/duo/report`（`{user_id or contact id, start_date, end_date}`）。
  - 请求体带 `"async": true` 时进入后台线程并返回 `{"status":"started","task_id":...}`，进度由 `generate_duo_report(..., progress_callback)` 的真实阶段回调写入 `ProgressTracker`（读取双方记录 2% → 基础统计 24% → 时间分布 42% → 互动分析 55% → 词云 72% → 内容生成 92% → AI 94% → 保存 97%），前端轮询 `/api/reports/progress/<task_id>`；不带 `async` 时保持同步返回 `report_id`。
- **取数**：直接按 `user_id` 查询双方的私聊消息（`chat_type='private'`），不依赖统一流水线；`_speaker_side` 判断每条消息属于哪一方。
- **分析内容**：
  - `_generate_basic_stats`：消息数、字数、活跃天数、双方占比、连发、连续天数；
  - `_generate_time_distribution`：24 小时、星期、月度趋势；
  - `_generate_interaction_analysis` / `_analyze_conversation_flow`：回复率、平均回复时长、谁先开口、话题接力、连发；
  - `_generate_keywords_analysis`：词云；
  - `_analyze_relationship` + 可选 `_generate_ai_analysis`：关系画像与 AI 点评；
  - `monthly_mvp` 等月度亮点。
- **存储**：`report_type='duo'` 写入 `reports` 表；`participants` 保存双方信息。

### 9.4 群聊年度报告（`GroupReportGenerator`）

- **入口**：`GET /api/group/candidates`（群聊下拉：按消息量排序，返回群名、平台、消息数、成员数等）、`POST /api/group/report`；请求体带 `"async": true` 时走后台线程 + `ProgressTracker` 真实阶段进度（读取群信息 1% → 读取消息 4% → 解析发送者 22% → 汇总榜单 40% → 群昵称/头像 68% → 排行与月度 84% → 词云清洗（按分片 86→96%）→ 汇总 97% → 保存 99%），前端轮询 `/api/reports/progress/<task_id>`；不带 `async` 时保持同步返回 `report_id`。
- **参数**：`group_user_ids`（1–20 个群，兼容旧的 `group_user_id`），`start_date`、`end_date`、`ranking_limit`。

**单群模式**：统计该群期内消息。  
**多群合并模式**（`len(ids) > 1`，当作一个虚拟群）：

| 规则 | 说明 |
|---|---|
| 平台限制 | 仅允许同平台（微信群之间 / QQ 群之间），混选返回 400「暂不支持微信与 QQ 群聊跨平台合并」 |
| 数量上限 | 最多 20 个群，超出返回 400 |
| 排序 | 按期内消息量降序排列，仅用于来源展示顺序与跨群昵称/头像回退顺序，**不区分主副群** |
| 展示名 | 完整并列所有群名：2 个群 `A + B`；3 个及以上 `A、B、C…`（不加「等」） |
| 群名片/昵称 | 按展示顺序合并；同一成员在多个群的名片先到先得 |
| 同一人合并 | 同一微信 wxid / QQ 号跨群按同一个人累计：发言榜、字数、活跃天数、24 小时分布、连发、月度话事人、词云统一计算 |
| 成员数 | 微信取各群成员快照并集；潜水名单 = 快照并集 − 期内发言成员 |
| 标识 | `group_info.identifier = 'merged:<N>'`；`is_merged=true`、`merged_count`、`user_ids`、`merged_groups[]`（每群消息数/字数/发言人数/活跃天数/占比/成员数） |
| 口径文案 | `caliber_notes.merge` 新增；`scope` / `silent` 改写为合并口径；网页、长图、词云弹窗统一展示 |

**报告内容结构**（`report_data` 主要字段）：

| 字段 | 内容 |
|---|---|
| `group_info` | `id / name / identifier / platform / avatar_url / member_count / has_snapshot / is_merged / merged_count / merged_groups[] / user_ids` 等 |
| `basic_stats` | 总消息、总字数、发言人数、活跃天数、活跃日均、自然日均、深夜占比、图片/表情占比、Top10 集中度、系统消息数、成员数（快照或估算） |
| `time_analysis` | 24 小时分布、星期分布、逐月趋势、每日消息数（热力日历）、最长连发/连续活跃 |
| `member_rankings` | 发言条数榜、码字字数榜、全勤签到榜、深夜守夜榜、早起卷王榜、连发机关枪榜、斗图达人榜（含头像、群昵称、原昵称副行、占比等） |
| `monthly_mvp` | 每月话事人（当月发言第一 + 当月占比） |
| `type_dist` | 消息类型分布（`_canonical_group_mtype` 归并：`quote/reply→reply`、`face/emoji→emoji`、`record/voice→voice`、`type_*/unknown→other`，完整字典保证加总 = 总消息） |
| `highlights` | 高光时刻（最活跃日、最长文本、峰值小时等） |
| `vocabulary` | 词云关键词 |
| `silent_members` / `silent_count` | 潜水围观团（成员快照 − 期内发言；无快照时按估算口径） |
| `caliber_notes` | `scope/words/names/night/silent/merge` 口径说明，前端与长图页脚直接读取 |
| `parameters` | `start_date/end_date/ranking_limit/group_user_ids/merged/...` |

**昵称口径（关键）**：

- 微信：群名片（群昵称）> 微信原昵称；不修改、不加好友备注；群聊里本人显示**群内昵称**而非「我」。
- QQ：本群群名片（`qq_member_names.group_card` / `raw.group_card`）> QQ 原昵称（`nick`）> 群友尾号；**绝不使用好友备注 `remark`**。
- 系统消息发送者归一为「系统」。
- `_clean_qq_label` 清洗 `<$...>` 富文本标签、控制字符、BOM、零宽字符。

### 9.5 词云与关键词抽取

- `analyzers/keyword_utils.py`：
  - `clean_message_for_keywords`（实现位于 `utils/text_clean.py`，供子进程复用）：去 URL、表情符号、@、纯数字、标点等噪声；
  - `extract_keywords_from_texts` / `count_keywords_from_texts` / `extract_keywords_for_groups`（支持 `on_progress(fraction, message)` 进度回调）；
  - 大文本走 `_clean_tokenize_parallel`：切成 `_KW_WORKERS × 3` 个分片（本机 12 进程 × 36 片，至少 100 条/片）由常驻进程池动态调度，子进程内一次完成「清洗 → 抽样 → 分词 → 统计」，父进程合并计数并回调分片进度；分片粒度细于进程数可缓解按字符抽样导致的长尾（12 片 1.92s → 36 片 1.53s）；单进程/小数据自动回退；`_KW_WORKERS = min(12, max(2, cpu_count))`（16 逻辑核用 12 个分词进程，留 4 个给主进程/分析线程/系统）；
  - `clean_keyword_list` / `clean_report_wordclouds`：过滤无意义词与历史脏词；
  - `warmup_keyword_pool`：启动预热。
- `utils/keyword_worker.py`：仅依赖标准库 + jieba 的子进程 Worker，主进程通过常驻 `ProcessPoolExecutor` 分发「清洗 + 分词」分片，避免 GIL 阻塞 Flask 请求；文本超约 100 万字符时按字符位置确定性均匀抽样统计。
- 词云点击原句：`reports/word_context.py` 的 `find_word_sentences` 按报告时间范围、报告类型与范围（私聊/群聊、双人、单群/合并群）检索包含该词的消息原句，分页返回；合并群报告会返回每条原句所属群名。接口：`GET /api/reports/<id>/word-sentences`。

### 9.6 AI 分析

- `analyzers/ai_analyzer.py`：
  - `NVIDIAAnalyzer`：OpenAI 兼容 `/chat/completions` 请求；`analyze_personal_style`、`analyze_vocabulary_patterns`、`generate_comprehensive_evaluation`、`analyze_conversation_partner`、`batch_analyze_with_sampling`、`health_check`。
  - `AIConfigManager`：读写 `ai_config.json`（`api_key`、`model`、`base_url`），该文件不入库；接口 `GET/POST /api/ai/config`，密钥只回显「已配置/未配置」。
- `web/ai_routes.py`（Blueprint `/ai`）：AI 配置页、配置读写、连通性测试、提示词模板、最近分析记录。
- 报告的 AI 板块是可选开关：报告生成时 `enable_ai=false` 则跳过（群聊报告默认不启用 AI）。

### 9.7 存储与列表

`reports/storage.py`：

- `save_report(report_data, params)`、`get_report(report_id)`、`get_reports_list(report_type, limit, offset)`、`delete_report`、`update_report_status`；
- 列表接口用 `json_extract` 读取 `group_info.is_merged`、`merged_count` 等摘要字段，不反序列化整份 JSON；
- `record_export` / `get_export_history` 记录导出行为；`get_statistics` 汇总报告数量。

---

## 10. Web 层（Flask）

### 10.1 页面路由

| 路由 | 模板 | 说明 |
|---|---|---|
| `/` | `index.html` | 仪表板：基础统计、平台/类型分布、时段趋势、排行榜、年度概览 |
| `/import` | `import.html` | 数据同步与导入：第三方导出工具集成卡片（自动检测/测试连接/下载引导）/ Moect 直连 / QCE 直连 / 本地导出目录导入 / 导入历史 |
| `/report-center` | `report_center.html` | 报告中心：生成个人/双人/群聊报告（群聊可多选合并）、历史报告列表 |
| `/report-view/<report_id>` | `report_view.html` | 独立报告查看页（不继承后台侧栏，支持深浅色切换、打印/PDF、导出图片） |
| `/analytics` | `analytics.html` | 统计分析（时段、关键词、类型分布等图表） |
| `/annual` | `annual.html` | 年度报告（按年筛选 `?year=`） |
| `/config` | `config.html` | 用户实名配置、AI 配置、QQ 备注解析、路径配置（含 Moect/QCE 自动检测与状态提示）、危险操作 |
| `/export` | `export.html` | 按联系人/群导出 JSON（含可选远程 AI 上传） |
| `/database` | `database.html` | 数据库表浏览与行编辑 |
| `/logs` | `logs.html` | 运行日志与报告日志查看/下载 |
| `/ai/config` | `ai_config.html` | AI 配置独立页（Blueprint） |

### 10.2 REST API 一览

**基础与配置**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/test` | 连通性测试 |
| GET | `/api/refresh` | 刷新基础缓存 |
| POST | `/api/config/paths` | 保存路径配置（写入 `config.json`） |
| GET | `/api/integrations/status` | 第三方工具（Moect / QCE）安装与配置状态、检测路径、问题提示、元数据、`prompt`（可复制的 Agent 配置提示词） |
| POST | `/api/integrations/detect` | 重新自动检测安装位置；`{"platform": "moect|qce", "apply": true}` 可选写回配置 |
| POST | `/api/integrations/test` | 测试与 Moect MCP / QCE 服务的连接（`{"platform": "moect|qce"}`） |
| GET/POST | `/api/ai/config` | 读取/保存 AI 配置（模型、Base URL、API Key；Key 仅返回是否已配置） |
| POST | `/api/parse/qq-remark` | 解析 QQ 备注名 |
| GET/POST/PUT | `/api/reports` 相关 | 见下 |

**数据接入**

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/import/qq` | 从 QQ 本地导出目录导入 |
| POST | `/api/import/wechat` | 从 Moect 导出目录导入 |
| GET | `/api/import/progress/<task_id>` | 导入/同步进度 |
| GET | `/api/import/history` | 导入历史 |
| GET | `/api/moect/status` | Moect MCP 可用性、快照信息、导出批次 |
| GET | `/api/moect/conversations` | 快照会话列表 + 本地已导入条数 |
| POST | `/api/moect/sync` | 直连同步（`session_ids`、`incremental`、`workers`） |
| POST | `/api/moect/refresh` | 请求 Moect 刷新快照 |
| GET | `/api/moect/export-folders` | 可导入的导出批次列表 |
| GET | `/api/qce/status` | QCE 连接状态（`NapCat` 在线、本地桥接） |
| POST | `/api/qce/launch` | 启动 QCE / 重启 QQ 为注入模式 |
| GET | `/api/qce/sessions` | 好友与群聊会话列表 |
| POST | `/api/qce/sync` | 同步（全部/仅好友/仅群聊/勾选；增量开关） |

**统计与用户**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/stats/basic` | 基础统计 |
| GET | `/api/stats/ranking` | 好友排行榜（同一人 QQ/微信按展示名合并，`platforms` 返回平台列表；群聊账号独立成行） |
| GET | `/api/stats/type-distribution` | 消息类型分布 |
| GET | `/api/stats/platform-distribution` | 平台分布 |
| GET | `/api/stats/hourly-pattern` | 24 小时活跃 |
| GET | `/api/stats/weekly-pattern` | 星期活跃 |
| GET | `/api/stats/keywords` | 关键词 |
| GET | `/api/stats/annual` | 年度统计（`year`） |
| POST | `/api/stats/generate` | 传统统计报告快照 |
| GET | `/api/users` | 用户/会话列表（支持筛选参数） |
| PUT | `/api/users/<id>` | 保存真实姓名/显示名 |
| GET | `/api/users/<id>/avatar` | 用户头像（磁盘缓存/下载回退） |
| GET | `/api/group-member-avatar/<token>` | 报告内群成员头像（令牌化） |

**报告**

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/reports/generate` | 生成个人报告（`type` 可为 personal） |
| GET | `/api/reports/progress/<task_id>` | 报告生成进度 |
| GET | `/api/reports/<report_id>` | 读取报告 JSON（自动清洗词云、替换头像令牌） |
| GET | `/api/reports/<report_id>/word-sentences` | 词云词原句检索（分页） |
| GET | `/api/reports/list` | 报告列表（`type`、`limit`；含 `is_merged`/`merged_count` 摘要） |
| GET | `/api/duo/candidates` | 双人报告可选联系人 |
| POST | `/api/duo/report` | 生成双人报告并保存 |
| GET | `/api/group/candidates` | 群聊报告可选群（按消息量排序） |
| POST | `/api/group/report` | 生成单群/合并群聊报告并保存 |

**导出与运维**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/export/candidates` | JSON 导出候选联系人（按阈值过滤） |
| GET | `/api/export/group-candidates` | 群聊导出候选 |
| POST | `/api/export/json` | 批量/单人生成 JSON 文件；可选远程上传 |
| GET | `/api/export/progress/<task_id>` | JSON 导出进度 |
| POST | `/api/group/report/export-images` | 群聊年报长图（base64）写入 `导出图片/群聊年报/<名称>_<起>_<止>_<随机后缀>/` |
| POST | `/api/personal/report/export-images` | 个人/双人图片写入 `导出图片/个人年报/...`（支持分批追加、清理旧图） |
| POST | `/api/group/report/open-export-folder` | 在资源管理器打开导出目录（仅允许上述两个根目录内的路径） |
| GET | `/api/database/tables` | 数据库表清单 |
| GET/PUT/DELETE | `/api/database/<table>/rows...` | 行查询/更新/删除（表名与列白名单校验） |
| GET | `/api/logs/list`、`/api/logs/content/<file>`、`/api/logs/download/<file>` | 日志浏览与下载（防目录穿越） |
| POST | `/api/cleanup` | 清空业务数据（危险操作，二次确认） |

### 10.3 导出目录与安全校验

- 导出根目录：`Path(web/app.py).parent.parent.parent / '导出图片' / {'群聊年报','个人年报'}`，即项目上一级目录的 `导出图片/`。
- 文件夹名与文件名经过 `_safe_export_part`：剔除 `\/:*?"<>|` 与控制字符、截断 60 字符。
- `_write_export_images(..., clean=True)` 写图前先清理该子目录内旧的 jpg/png，避免再次导出张数变少时残留旧图。
- `open-export-folder` 严格校验目标路径必须落在两个允许根目录之内，否则返回 400。

---

## 11. 前端架构

### 11.1 页面模板

- `base.html`：侧栏导航（总览 / 数据管理 / 洞察分析 / 系统）、主题初始化（`localStorage['chatAnalyzer.theme']`）、本地 vendor 引入、Toast 容器；所有功能页继承它。
- `report_view.html`：独立报告页（无侧栏），仅引入 Bootstrap、Chart.js、`app.js`、`report_center.js`、导出模块，内联 `window.REPORT_ID`、`window.APP_CONFIG`。
- 其余模板为各功能页骨架，具体渲染由 JS 完成。

### 11.2 JavaScript 模块

| 文件 | 职责 |
|---|---|
| `static/js/main.js` | 占位入口（兼容旧引用） |
| `static/js/app.js` | 全站基础框架：API 封装、Toast、侧栏与主题切换；按 `body[data-page]` 初始化各页面：仪表板图表、导入/同步面板（第三方导出工具集成卡片、Moect、QCE、本地导入）、配置管理（用户实名表、路径自动检测提示、AI、清空数据库）、JSON 导出、数据库管理、日志、统计分析 |
| `static/js/report_center.js` | 报告中心与报告查看页：报告类型切换、群聊多选（搜索、已选 chips、移除、清空、跨平台校验、最多 20 个）、日期/排行榜上限/AI 开关、任务进度轮询、历史报告列表与合并徽章；报告查看页：加载 `/api/reports/<id>` → 渲染顶部 Hero、口径总说明条、核心数据、图表（Chart.js）、排行榜、月度话事人、热力图、高光时刻、词云（点击打开原句弹窗）、合并群聊构成、潜水团、AI 点评等 |
| `static/js/report_export.js` | 导出图片中心（`window.ReportExporter`）：11 套主题（9 浅色 + 2 深色）、九图卡片绘制、比例 1:1 / 3:4、JPG/PNG、隐私模式（真实群昵称+头像 / 首字色块 / 完全脱敏）、自定义文案、区块/长图导出（html2canvas）、批量并发绘制（`EXPORT_CONCURRENCY = 8`）、导出弹窗（主题、设置、实时预览、保存到本地文件夹）；个人/双人走 `/api/personal/report/export-images`，群聊走 `report_group_export.js` 的 5 张长图流程 |
| `static/js/report_export_ext.js` | 扩展卡片与双人专属卡片：全维度套图目录（覆盖全部榜单、趋势、词云、句长明细）、扩展卡绘制器（双栏 Top N、平台/收发/周趋势、词云 Top10 等）、双人报告九图与明细表 |
| `static/js/report_group_export.js` | 群聊年报专用绘图模块（`window.ReportGroupExport.create(TOOLKIT)`）：`renderPages(data, T, meta)` 输出 5 张 1080px 宽分段长图（① 封面与核心数据 ② 群友荣耀榜上 ③ 荣耀榜下 + 每月话事人 ④ 时间节奏·类型分布·热力日历·高光 ⑤ 词云 + 潜水团 + 口径）；`renderLongPoster` 输出整幅连续长图；支持单群与多群合并（合并标题完整列出所有群名并按宽度自适应字号换行、封面/口径完整列出群聊清单、页脚完整群名自适应字号、合并口径行） |

### 11.3 报告查看页渲染

`report_center.js` 在 `/report-view/<id>` 下按 `report_type` 分派：

- 公共部分：顶部标题栏、`globalScopeBannerHtml`（统计口径总说明：scope / words / names / night / silent / merge）、导出按钮（群聊为「导出群年报图片」，个人/双人为「导出图片 · 九图/全集」）。
- 个人报告：总览卡、年度日历热力图、好友排行、24 小时节奏、季节/月份趋势、聊天风格、词云、高光时刻、AI 分析等。
- 双人报告：关系总览、双方对比、互动节奏、回复与连发、词云、月度亮点、AI 关系点评等。
- 群聊报告：群 Hero（合并时显示合并徽章、合并群头像胶囊列表）、核心数据、**合并群聊构成**（仅合并报告：每群消息数/发言人数/活跃天数/占比条，并列展示不分主副）、群友荣耀榜（发言/码字/全勤/深夜/早起/连发/斗图）、每月话事人、时段与类型分布（环图与导出共用 `buildPieEntries` 保证加总一致）、热力日历、高光时刻、词云、潜水围观团、口径说明。
- 所有图表与导出模块共享同一份计算逻辑（如类型分布归并、百分比、颜色映射），保证「网页所见 = 图片所得」。

### 11.4 图片导出管线

```mermaid
flowchart LR
    R["报告 JSON"] --> M["buildMeta()<br/>范围/隐私/主题/比例/文案"]
    M --> C1["九图 / 全维度套图<br/>report_export.js + _ext.js"]
    M --> C2["群年报 5 张分段长图<br/>report_group_export.js renderPages"]
    M --> C3["群年报整幅长图<br/>renderLongPoster（可选）"]
    C1 --> ENC["Canvas → JPEG/PNG（0.92）<br/>并发 8 张"]
    C2 --> ENC
    C3 --> ENC
    ENC --> P1["个人/双人：分批 POST<br/>/api/personal/report/export-images"]
    ENC --> P2["群聊：一次性 POST<br/>/api/group/report/export-images"]
    P1 --> D["导出图片/个人年报/<名>_<起>_<止>_<随机后缀>/"]
    P2 --> D2["导出图片/群聊年报/<群名>_<起>_<止>_<随机后缀>/"]
```

- 绘制全部在浏览器 Canvas 上进行（`devicePixelRatio` 适配，1080px 设计宽），不依赖后端图像库；后端只负责落盘。
- 隐私模式：`real`（真实群昵称 + 真实头像）、`initial`（首字色块）、`mask`（群友 A/B/C 代号），导出与网页预览共用 `personFor()` 规则。
- 导出结果在弹窗右侧直接展示缩略图、保存路径、打开文件夹按钮；点击缩略图有放大预览层（上一张/下一张/Esc 关闭）。

---

## 12. 配置说明

`config.json` 位于项目根目录（**不入库**，参考 `config.example.json`）。缺省字段由 `core/config.py` 合并默认值：

| 配置项 | 默认 | 说明 |
|---|---|---|
| `database.path` | `chat_analyzer.db` | SQLite 文件路径（相对项目根） |
| `database.max_connections` | `20` | 预留配置 |
| `memory.max_heap_size` | `8GB` | 内存管理目标上限 |
| `memory.batch_size` | `5000` | 批量写入/读取批大小 |
| `memory.cache_size` | `10000` | 缓存条目上限 |
| `parsing.max_workers` | CPU×4（上限 32） | 解析/同步并发线程 |
| `parsing.chunk_size` | `1000` | 分块大小 |
| `parsing.encoding_retry_count` | `3` | 编码探测重试 |
| `api.host` / `api.port` | `127.0.0.1` / `5000` | 监听地址与端口 |
| `api.debug` | `false` | Flask 调试模式 |
| `paths.wechat_data` | `''` | 微信导出目录（备用） |
| `paths.qq_data` | `''` | QQ 导出目录（备用） |
| `paths.moect_mcp` | `''` | `MoectMCP.exe` 路径 |
| `paths.moect_export` | `''` | Moect 导出批次扫描目录 |
| `paths.qce_dir` | `''` | QCE 安装目录（留空自动检测） |
| `paths.qce_port` | `40653` | QCE HTTP 服务端口 |
| `paths.qce_token` | `''` | QCE accessToken（留空自动读 `security.json`） |

常用环境变量：

| 变量 | 作用 |
|---|---|
| `MOECT_MCP_EXE` | 覆盖 `MoectMCP.exe` 路径 |
| `QCE_SERVER_PORT` | 覆盖 QCE HTTP 端口 |
| `QCE_CONFIG_DIR` | 覆盖 `security.json` 所在目录 |
| `QCE_BRIDGE_PORT` | 覆盖本地桥接端口（默认 40654） |

AI 配置保存在 `ai_config.json`（`api_key` / `model` / `base_url`），同样不入库；也可在页面「配置管理 → AI 深度分析配置」中修改。

---

## 13. 安全与隐私

1. **本地存储**：无账号系统、无上报；聊天记录、报告、图片全部留在本机。
2. **媒体最小化**：不下载聊天中的图片、语音、视频、文件；头像仅保存 URL 或缩略图缓存。
3. **脱敏能力**：
   - 群聊报告展示「群名片 > 原昵称」，群聊中本人也显示群昵称而非真名；
   - 导出图片提供三种隐私模式（真实群昵称+头像 / 首字色块 / 完全脱敏代号），可一键脱敏；
4. **公开仓库的数据隔离**：`.gitignore` 排除所有运行期数据：`*.db*`、`data/`、`exports/`、`导出图片/`、`logs/`、`backups/`、`config.json`、`ai_config.json`、`*.log`、`*.rar` 等；仓库中不含任何真实聊天记录、姓名、账号、路径、令牌。
5. **密钥安全**：AI Key、QCE Token、远程上传 Token 只保存在本机配置或浏览器输入框，`GET /api/ai/config` 只返回是否已配置；前后端代码中不硬编码任何密钥或个人路径。
6. **本地接口**：默认监听 `127.0.0.1:5000`，默认仅本机访问；如需公网访问请自行加反向代理与鉴权。危险操作（清空数据库）需前端二次确认。

---

## 14. 性能设计

| 措施 | 收益 |
|---|---|
| SQLite WAL + `synchronous=NORMAL` + 大页缓存 + mmap | 同步写入与页面查询互不阻塞，百万级消息扫描流畅 |
| 覆盖索引 / 表达式索引（日期、小时、星期） | 年度统计、时段分布走 index-only scan |
| 进程内 TTL 响应缓存 + 写后统一失效 | 仪表板热查询毫秒级返回，写入后数据仍新鲜 |
| 批量 `INSERT OR IGNORE` + 单写锁合并提交 | 同步入库吞吐高，唯一索引兜底去重 |
| 多线程/多进程同步（Moect 4 线程、QCE 多线程） | 提升数据拉取并发度 |
| jieba 独立进程池 | 分词不阻塞 Flask 主线程与请求 |
| 头像异步下载、磁盘缓存、失败负缓存、并发限制 | 报告生成不因网络头像卡死 |
| 前端并发绘制 `EXPORT_CONCURRENCY = 8` | 9 图 / 32 张套图 / 5 张长图快速生成 |
| 长图分段（5 张） | 单张高度可控，适合微信发送与预览 |
| 报告读取不 JOIN `users`、不取 `raw_data`，微信本人判定下推 SQL（`instr`） | 年度个人报告 142 万行读取由 ~10s 降到 ~5.5s，且不解析 39 万条 `raw_data` |
| 读取 + 群聊口径 + 字典构建合并为 `_load_personal_messages` 单流程 | 省去旧 `_load_messages` + `_apply_group_scope` 的重复遍历（约省 3s） |
| 报告连接自适应大页缓存 + mmap（32GB 机器 1GB / 2GB）+ 大跨度 `NOT INDEXED` 全表扫描 + 仅统计本人消息日期 | 年度读取再省 ~1.5s；群聊全量消息不再做 `ts[:10]` 切片与日期集合写入 |
| 词云「清洗 + 分词」分片并行（常驻进程池，16 逻辑核用 12 进程，每进程 3 片动态调度） | 8 核下深度统计从 ~6.6s 降到 ~4.5s；12 进程较 8 进程词云阶段再降 ~0.9s（top 词 50 个中 48~50 个一致）；36 片较 12 片再降 ~0.4s |
| 个人报告读取按主键 id 等宽分区，12 进程并行扫描（`utils/message_scan.py`） | 阶段一 `scan_group_speakers` 取 `(user_id, sender_id)` 建集合判大群（约 0.3s，不做 SQL `GROUP BY`），阶段二 `scan_range` 18 参数读全字段、子进程内完成本人判定/字数/群聊口径/统计累加，只回传计入主统计的元组；142 万行读取 6.4s → 热态 ~1.8s、冷态 ~2.1s；WAL 并发 `readonly/locked` 用 `_with_retry` 退避重试 4 次，失败自动回退单进程 `_load_personal_messages_serial`；`PARALLEL_MIN_ROWS = 150_000` 以下不走并行 |
| 可合并累加器 `BasicAccumulator` / `TimeAccumulator`（`utils/report_accumulators.py`） | 基础统计与时间分布在读取子进程内顺手累加，主进程只合并 state；分析阶段不再起这两个线程（省去 0.45s + 0.52s GIL 争用），输出与原逐条实现逐字段一致 |
| 分析阶段 `precomputed` 直用 + 线程池只提交剩余任务，进度权重按剩余任务归一化 | 个人报告分析由 3.86s 降到 ~2.9s（仅社交关系 + 深度统计/词云），66–92% 进度按真实权重推进 |
| 头像目录按 `users` 表签名缓存（TTL 600s）而非 60s 纯时间缓存 | 报告聚合阶段头像目录只在用户表变化后重建（一次约 1s），不再每次空闲 60s 后重复重建 |
| 本人标识 `_self_sender_ids` 纯时间缓存 300s | 避免每次生成报告重复扫描百万行或断言 `data_version` 失效 |
| 内存上限：最长消息 Top10 用 `heapq` 代替全量排序 | 避免对 32 万条消息排序 |
| 报告生成全链路真实进度（个人 / 双人 / 群聊统一走 `ProgressTracker` + 前端轮询） | 消除假定时器造成的进度跳变、倒退与“卡在 90%” |

---

## 15. 扩展开发指南

### 15.1 新增数据源

1. 在 `parsers/` 实现解析器，输出统一消息模型字段（`platform/chat_type/chat_name/sender_id/message/timestamp/message_type/source_id/raw_data`）；
2. 在 `processors/` 实现同步引擎，写入时使用 `INSERT OR IGNORE` 并写入 `source_id` 去重；
3. 在 `web/app.py` 增加导入/同步路由与进度查询；
4. 若属于新平台，补齐 `users` 的 `platform` 常量、展示名解析与头像来源（`avatar_service.py`）。

### 15.2 新增报告类型

1. 在 `analyzers/` 新建生成器，返回报告 JSON，并存 `reports` 表（`report_type` 新值）；
2. `report_center.js` 增加类型选项、参数校验、生成调用、进度轮询与列表徽章；
3. `report_center.js` 渲染函数（网页版）与 `report_export*.js`（导出图）消费同一 JSON；
4. 新增口径说明统一写入 `caliber_notes`，由页面与导出页脚展示。

### 15.3 新增导出卡片或主题

- 主题：在 `report_export.js` 的 `THEMES` 中增加配色（浅色在前、深色在后），确保 `bg/card/title/text/sub/muted/accent/palette/heat` 等键完整；
- 卡片：`CARD_DEFS` 增加定义并在 `renderCards` 中实现绘制器；全套/扩展卡放入 `report_export_ext.js`；
- 群聊长图：在 `report_group_export.js` 的 `renderPages` 中追加页面 HTML 调用 `finishFlow(f, no, 口径, y)`，并同步 `totalPages`。

### 15.4 新增 API 路由

- 调用 `web/app.py` 中的 `cached_value(key, ttl, producer)` 包装只读热点；
- 写操作会自动触发缓存失效；
- 涉及文件路径的接口必须做 `_safe_export_part` / 白名单根目录校验。

---

## 16. 已知限制与常见问题

| 场景 | 说明 |
|---|---|
| 数据来源 | 微信依赖第三方工具 Moect 2.x（导出目录或 MCP 快照）；QQ 依赖第三方工具 QQ Chat Exporter（QCE）v6.4.x（NapCat 模式）或手动导出 JSON |
| 跨平台合并 | 仅支持同平台群聊合并，微信群与 QQ 群不能合并计算 |
| 成员数 | 微信群成员数来自 Moect 成员快照；无快照时按发言人数估算（`member_count_estimated=true`）并标注口径 |
| 潜水名单 | 基于当前成员快照与期内发言的差集，期内入群/退群会有少量误差 |
| 大文本 | 词云在文本超过约 100 万字符时均匀抽样统计，原句检索始终基于完整数据 |
| 运行环境 | 推荐 Windows 10/11（QCE/Moect 均为 Windows 桌面软件）；纯分析/导入导出功能跨平台可用 |
| 浏览器 | 推荐 Chrome / Edge 最新版（Canvas、大尺寸导出、文件下载） |
| 磁盘占用 | 报告 JSON 保存在 `reports.report_data`，图片导出写到 `导出图片/`，长期使用请定期清理 |
| 安全 | 服务无内置登录鉴权，不要直接暴露到公网 |

---

## 附录 A：报告 JSON 关键结构（示意）

```jsonc
{
  "report_type": "group",
  "generated_at": "2027-01-01T12:00:00",
  "start_date": "2026-01-01",
  "end_date": "2026-12-31",
  "parameters": { "start_date": "...", "end_date": "...", "ranking_limit": 20, "group_user_ids": [1, 2], "merged": true },
  "caliber_notes": {
    "scope": "由 2 个群聊合并统计（当作一个虚拟群）...",
    "words": "仅统计文本/引用/转发消息字符（含标点）...",
    "names": "群名卡片（群昵称） > 微信/QQ 原昵称，不使用好友备注...",
    "night": "深夜 23:00-06:00，早起 06:00-09:00...",
    "silent": "潜水人数 = 群成员快照并集 - 期内发言人数...",
    "merge": "将多个群聊合并为一个虚拟群：同一微信/QQ 好友跨群按同一人合并统计..."
  },
  "group_info": {
    "id": 1, "name": "示例群 A + 示例群 B", "identifier": "merged:2",
    "platform": "wechat", "is_merged": true, "merged_count": 2,
    "user_ids": [1, 2],
    "merged_groups": [
      { "user_id": 1, "name": "示例群 A", "message_count": 12000, "share_pct": 60.0, "speaker_count": 120 }
    ]
  },
  "basic_stats": { "total_messages": 20000, "total_words": 150000, "speaker_count": 180, "active_days": 300, "member_count": 300 },
  "time_analysis": { "hourly": [], "weekday": [], "monthly": [], "daily": [] },
  "member_rankings": {
    "by_messages": [{ "name": "小明", "count": 1000, "share_pct": 5.0, "avatar_url": "/api/group-member-avatar/xxx" }],
    "by_words": [], "by_active_days": [], "by_night": [], "by_morning": [], "by_burst": [], "sticker_top": []
  },
  "monthly_mvp": [{ "month": "2026-01", "name": "小明", "count": 200, "share_pct": 12.0 }],
  "type_dist": { "text": 18000, "image": 1200, "emoji": 500, "other": 300 },
  "highlights": { "peak_days": [], "longest_messages": [] },
  "vocabulary": { "keywords": [{ "word": "示例词", "weight": 300 }] },
  "silent_members": [{ "name": "潜水员", "avatar_url": "..." }],
  "silent_count": 42
}
```

个人/双人报告在各自结构中包含 `basic_stats / time_analysis / social_relations / ai_analysis / participants` 等字段，字段语义与群聊报告同源。

## 附录 B：开发约定

- **Python**：4 空格缩进、UTF-8、函数与变量蛇形命名；新代码尽量避免在模块导入时做重 IO（数据库初始化放在 `ensure_initialized`）。
- **JS**：无构建工具，IIFE 命名空间（`window.ChatAnalyzerApp`、`window.ReportExporter`、`window.ReportExportExt`、`window.ReportGroupExport`）；统一使用 `escapeHtml` / `escapeAttr` 防注入。
- **CSS**：主题变量（`--surface-*`、`--border`、`--primary` 等）同时支持 `data-bs-theme="dark"` 与 `data-theme="dark"`。
- **提交前自检**：运行 `python -m py_compile`、`node --check static/js/*.js`；确认不提交数据库、配置、日志、导出与任何真实聊天数据。
