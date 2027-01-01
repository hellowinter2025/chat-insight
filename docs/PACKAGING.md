# Windows 11 x64 独立安装包与验收记录

## 使用安装包

双击 `dist/ChatInsight-1.0.0-win11-x64-setup.exe`，按中文向导安装，完成后从开始菜单打开 Chat Insight。程序按当前用户安装，无需管理员身份。安装文件未做代码签名，Windows 可能提示发布者未知。请从可信来源获取文件，并在 PowerShell 中用 `Get-FileHash .\dist\*.exe -Algorithm SHA256` 与同目录的 `.sha256` 校对。

1.0.0 本次构建共 479,338,095 字节，SHA-256 为 `f4d326971918046b89bdfc06521bc12edc74a321a7c0d5071e4a195e607a2dc9`。重新编译后请使用新生成的校验文件。

安装和本地文件分析无需下载运行环境。默认安装目录为 `%LOCALAPPDATA%\Programs\Chat Insight`，数据库、配置及日志位于 `%LOCALAPPDATA%\ChatInsight`，卸载时保留。用 `--db` 打开旧数据库前请备份。另见[首次使用](INSTALL.md)、[命令行](CLI.md)、[界面与数据设计](WINDOWS.md)。

## 安装内容与维护

| 组件 | 版本与用途 |
| --- | --- |
| WPF | .NET Windows Desktop 10.0.16，win-x64 自包含发布。管理操作和对话框由桌面程序提供。 |
| Python | [CPython 3.12.10 x64 嵌入式发行版](https://docs.python.org/3.12/using/windows.html#the-embeddable-package)，仅加载私有标准库、依赖及后端，运行导入、分析、存储和 CLI。 |
| WebView2 | SDK 1.0.4402.50 与 [Fixed Version Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) 159.0.4402.78 x64。显示报告内容，绘制图表、图片，生成 PDF。安装版 CLI 渲染也使用此组件，需要登录的桌面会话。 |
| 安装器 | [Inno Setup 6.4.3](https://www.nuget.org/packages/Tools.InnoSetup/6.4.3)，采用[简体中文翻译](https://github.com/kira-96/Inno-Setup-Chinese-Simplified-Translation)。固定 AppId 用于覆盖安装。 |

固定版 WebView2 随应用维护。发布新版本时应检查运行时更新，同步更新构建脚本中的下载地址、文件名、SHA-256 和许可文件路径。重新构建后复测安装及导出。QQ Chat Exporter 和 Moect 需由使用直连功能的人自行配备。已有 JSON 可直接导入。

## 从源码构建

在项目根目录使用 Windows x64、PowerShell 7、x64 Python 3.12 和支持 net10.0-windows 的 .NET SDK。以下操作需要能访问依赖源，或已准备好对应缓存。Python 依赖约束记录本次实际随包分发的版本。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt -c packaging\constraints.txt
.\.venv\Scripts\python.exe -m pip check
pwsh -File .\packaging\build.ps1
```

构建脚本校验下载文件，复用 `_work/deps`，向独立的 `_work/package-*` 目录发布。脚本 `packaging/stage.py` 按清单复制依赖及资源，检查数据库、私有配置、日志和密钥文件。发布构建关闭 UiSmoke。安装版无需开发用虚拟环境、Playwright 或系统 Python。使用 `-StageOnly` 可检查发布目录，完成相同参数的 NuGet 还原后可用 `-NoRestore`。

## 本次验收结果

在 Windows 11 x64 10.0.26300 上以普通用户安装到含中文和空格的独立路径。使用合成消息和独立用户目录。安装版自动化将子进程 PATH 限定为 System32，清空 PYTHONPATH，将 PYTHONHOME 和 DOTNET_ROOT 指向不存在的路径。实测加载的 coreclr.dll 和 WebView2 进程位于安装目录。

| 验证入口 | 结果 |
| --- | --- |
| 正式安装包 | 全新静默安装、开始菜单项、卸载项、空库首次启动、已有数据库启动和退出均通过。 |
| 安装版 UI Automation | 原生选择目录后导入 288 条 QQ 消息，解析备注、生成个人报告、预览图片、打开日志、保存路径配置。另以 292 条消息的库测试关键词统计、历史报告打开和返回。 |
| 安装版 CLI | 两次导入 QQ 和微信样本后仍为 292 条、97 个活跃日。个人、双人、单群和合并群报告 JSON 分别为 292、96、96、192 条。历史查询、两份私聊原文、拒绝覆盖、SQLite 完整性与外键检查均通过。 |
| 安装版导出 | 逐张解码 28 张图片并检查尺寸和像素变化。4 份 A4 PDF 分别为 10、3、7、7 页，逐页渲染并检查文本，抽查中文和图表，未发现网页管理控件混入。 |
| 同版覆盖及卸载 | 覆盖后数据仍可读取。卸载后安装目录、快捷方式和卸载项已移除。独立测试数据库和配置文件哈希保持一致。卸载日志中非空父目录被保留，安装器报告卸载成功，无需重启。 |
| 源码回归 | 24 项 Python 测试通过。桌面测试构建通过 10 个页面和 4 类报告，覆盖词云原句、当日统计、图片预览、深色 JPG、九图、整页、区块、海报及 ZIP 等。扩展导出检查 65 张图片，含 ZIP 内 2 张。 |

正式版验收使用独立测试进程，未在安装包中加入测试入口。上述结果来自当前主机，未在全新虚拟机中验证。QQ 与微信工具接口、外部 AI 和上传使用模拟服务，未登录真实账号、关闭实际 QQ 进程、发送个人数据或使用物理打印机。环境变量 CHAT_INSIGHT_OFFLINE=1 仅禁止头像下载。未覆盖所有 DPI、打印驱动、大型真实库和跨版本升级场景。

## 重复验收

请在独立的 Windows 测试账户安装此版本，使用已登录的桌面会话。以下命令假设选择默认安装位置。每次创建新测试目录，避免接触日常数据。源码版回归见 [CLI 测试步骤](CLI.md#回归验证)。

```powershell
$app = Join-Path $env:LOCALAPPDATA 'Programs\Chat Insight'
$run = Join-Path $PWD ('_work\verify-' + [guid]::NewGuid().ToString('N'))
$samples = Join-Path $run '验收数据'
$env:CHAT_INSIGHT_OFFLINE = '1'
.\.venv\Scripts\python.exe -m tests.installed_cli $app $samples
dotnet build tests/Installed -c Release
$test = '.\tests\Installed\bin\Release\net10.0-windows\Installed.exe'
& $test $app "$run\空数据" empty
& $test $app "$samples\模拟数据" populated
& $test $app "$run\交互测试" import $samples
```

检查每次调用退出码和 PASS 标记。程序退出后记录测试库和配置的 SHA-256，覆盖安装并重新打开报告。关闭应用，从 Windows 设置卸载，检查程序、开始菜单及卸载项已移除，复核保留的数据和配置。
