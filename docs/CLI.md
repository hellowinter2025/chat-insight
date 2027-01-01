# Chat Insight 命令行

Windows 安装版直接调用安装目录的 `chat-insight.cmd`，跳过 Python 和浏览器依赖安装。参数中的相对路径以命令行当前目录为准。安装版使用内置 WebView2 渲染，请省略 `--channel`。默认数据目录和桌面客户端相同。见[安装使用](INSTALL.md)。

源码版在仓库根目录运行。Windows 包装脚本优先选择 `.venv\Scripts\python.exe`，相对路径以项目根目录为准。其他平台把示例中的 `.\chat-insight.cmd` 换成 `python cli.py`。除 `render` 外，命令通过 Flask 的进程内请求接口调用现有业务，无需启动桌面或网页服务。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\chat-insight.cmd --help
.\chat-insight.cmd stats
```

## 导入与同步

```powershell
.\chat-insight.cmd import qq "D:\聊天导出\QCE"
.\chat-insight.cmd import wechat "D:\聊天导出\Moect"
.\chat-insight.cmd sync qce
.\chat-insight.cmd sync moect --full
.\chat-insight.cmd --db .\sample.db stats
```

- 目录导入接受本机已导出的 JSON。直连同步依赖对应的第三方工具，默认增量，`--full` 重新扫描本机可用记录。
- `--db` 写在子命令之前，只影响这次调用。默认使用 `config.json` 的数据库，路径不存在时 SQLite 会在已有目录中新建文件。实验时每条命令都要指定同一数据库。
- 成功的业务结果为 UTF-8 JSON，诊断输出写入标准错误。退出码 0 表示命令成功，1 表示执行失败或导入、同步有失败项，2 表示参数解析失败。部分失败时成功的数据可能已经写入，检查 `failed_files` 或 `errors` 后可重试。

## 生成报告并保存

```powershell
$result = .\chat-insight.cmd report personal --start 2025-01-01 --end 2025-12-31 | ConvertFrom-Json
.\chat-insight.cmd reports --limit 10 --offset 0
.\chat-insight.cmd show $result.report_id -o .\年度统计.json
.\chat-insight.cmd candidates duo
.\chat-insight.cmd report duo --contact 12 --start 2025-01-01 --end 2025-12-31
.\chat-insight.cmd candidates group
.\chat-insight.cmd report group --groups 17 22 --ranking 10 --start 2025-01-01 --end 2025-12-31
```

编号仅为示例，用候选列表里的 `user_id` 替换。日期含首尾两天。群聊可选同平台 1–20 个群。个人和双人报告可加 `--ai`，会向已配置的服务发送统计摘要或私聊文本样本。默认关闭。报告在对应数据库的历史记录中可见，返回的 `path` 是页面相对路径。`show` 省略 `-o` 时输出完整报告，指定文件时拒绝覆盖。

### PDF 和图片

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-render.txt
.\chat-insight.cmd render $result.report_id --pdf .\年度报告.pdf
.\chat-insight.cmd render $result.report_id --images .\导出图片 --privacy mask
```

源码版在 Windows 默认调用已安装的 Edge。其他平台默认调用 Playwright Chromium，可执行 `python -m playwright install chromium` 并传入 `--channel chromium`。也支持 `--channel chrome`。命令临时启动只监听本机的带会话校验的服务，完成即退出。桌面客户端和安装版 CLI 使用 WebView2，无需安装 Playwright。

PDF 保存完整正文，保留真实信息，文件必须不存在。图片沿用默认卡片或五张群聊长图，在指定目录中新建子目录。图片参数 `mask` 默认隐藏成员昵称和头像，`initial` 用首字头像，`real` 使用真实显示名。群名、关键词、引文和自定义文本仍可能识别个人。发布前检查每张图。

## 另行导出聊天原文

```powershell
.\chat-insight.cmd candidates private-json
.\chat-insight.cmd export --person "小林" -o .\exports\个人
.\chat-insight.cmd export --all-private --over 200 --platform qq -o .\exports\QQ
.\chat-insight.cmd candidates group-json
.\chat-insight.cmd export --groups "qq::周末骑行社" "qq::山海读书会" -o .\exports\群聊
```

单人用 `person_key`，群聊用 `group_key`。批量私聊默认包含至少 1 条消息的人，`--over 200` 表示严格超过 200 条。聊天 JSON 含原文，相同实名的私聊按已有规则合并。同一平台同名群会按群名聚合。导出到空目录可避免同名文件被替换。详见 [JSON 字段说明](../EXPORT_JSON_USAGE.md)。

## 回归验证

在项目根目录运行。测试使用合成记录，真实服务不参与。浏览器测试及样本生成要求传入尚未存在的目录。

```powershell
$env:CHAT_INSIGHT_OFFLINE = "1"
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.render _work\review --channel msedge
dotnet build desktop -p:UiSmoke=true
.\desktop\bin\Debug\net10.0-windows\ChatInsight.exe --db _work\review\sample.db
```

等待测试窗口关闭，检查 `_work\review\smoke.txt` 末行为 `PASS`。只需要原生测试的合成库时，第二个 Python 测试命令可替换成 `python -m tests.sample _work\review`。用 `dotnet build desktop -c Release` 构建常规客户端，默认不包含测试代码。`CHAT_INSIGHT_OFFLINE=1` 只停用头像下载，不阻断用户主动请求的同步、AI 或远程上传。
