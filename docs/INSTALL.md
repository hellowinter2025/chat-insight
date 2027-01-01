# Chat Insight for Windows 11

安装完成后，从开始菜单打开 Chat Insight。首次使用请在“导入与同步”中选择 QQ Chat Exporter 或 Moect 导出的 JSON 文件夹。

- 当前用户安装，默认程序目录为 `%LOCALAPPDATA%\Programs\Chat Insight`。
- 数据、配置、日志、头像和默认导出文件位于 `%LOCALAPPDATA%\ChatInsight`。在设置页可打开。卸载和升级会保留此目录。
- 已内置 x64 Python、.NET 桌面运行时及 WebView2。通过已有文件导入无需安装其他软件。直连 QQ 或微信需另行安装对应工具。可选的 AI 点评和远程上传会联系用户配置的服务。
- 安装目录内的 `chat-insight.cmd` 可以在任意工作目录调用，输入文件、导出路径和 `--db` 以调用时的工作目录为准。直接使用 `render` 默认使用内置 WebView2，无需安装浏览器自动化工具。请在已登录的 Windows 桌面会话中运行。
- 源码版的数据不会被自动复制或覆盖。也可以用 `ChatInsight.exe --db "D:\聊天数据\chat_analyzer.db"` 打开已有数据库。首次使用旧库前请备份。
- 如需卸载，打开 Windows 设置中的“应用 → 安装的应用”，选择 Chat Insight。
