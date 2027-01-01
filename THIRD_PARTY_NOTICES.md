# 第三方项目与许可声明（Third-Party Notices）

本项目（Chat Insight）以 MIT License 发布。以下列出本项目**需要用户自行安装的第三方导出工具**、**随仓库内置的第三方前端库**以及**Python 运行依赖**。各组件的版权与许可归其各自作者所有。

---

## 1. 需要单独安装的第三方导出工具（不随本项目分发）

本仓库**不包含**任何聊天记录读取、解密、导出代码。以下两个工具是独立的开源项目，需用户自行从其官方渠道下载安装；本项目仅在**同一台电脑上**通过它们的本地进程接口或用户导出的文件与之交互，未复制、修改或再分发其任何代码或二进制文件。

| 工具 | 用途 | 作者 | 官方仓库 | 许可 | 本项目验证版本 | 对接方式 |
|---|---|---|---|---|---|---|
| **Moect** | Windows 微信 4.x 聊天记录导出 / 备份 / 离线归档；提供 `MoectMCP.exe` 本地 MCP 服务与多种格式导出 | mofan6 | <https://github.com/mofan6/Moect> | GPL-3.0（主程序开源；部分进阶插件由作者单独提供） | Moect 2.x（Windows） | 调用 `MoectMCP.exe` 的 stdio JSON-RPC 工具读取快照；或解析其批量导出的 JSON 目录 |
| **QQ Chat Exporter（QCE）** | 基于 NapCatQQ（QQ NT）的 QQ 聊天记录导出工具；提供本机 HTTP API、插件本地桥接与 HTML/JSON/TXT/Excel 导出 | shuakami | <https://github.com/shuakami/qq-chat-exporter> | GPL-3.0（基于 NapCatQQ；NapCatQQ 的许可请见其仓库） | QCE v6.4.x（Windows Framework 模式） | 调用其本机 HTTP API（默认 `127.0.0.1:40653`）与插件本地桥接（默认 `127.0.0.1:40654`）读取本机缓存；或解析其导出的 JSON 目录 |

说明：

- 本项目与 Moect、QQ Chat Exporter 及 NapCatQQ 的作者**没有隶属、合作或赞助关系**。
- 两个工具均遵循各自的许可（GPL-3.0 等）与使用条款；使用前请阅读其文档并遵守当地法律法规，仅处理你本人有权访问的聊天记录。
- 第三方工具更新可能导致接口或导出格式变化，本项目不保证与所有历史/未来版本兼容；已验证版本见上表。
- 更多对接细节：[MOECT_INTEGRATION.md](MOECT_INTEGRATION.md)、[QCE_INTEGRATION.md](QCE_INTEGRATION.md)。

---

## 2. 随仓库内置的前端库（`static/vendor/`）

| 库 | 版本 | 许可 | 主页 |
|---|---|---|---|
| Bootstrap | 5.3.3 | MIT | <https://getbootstrap.com> |
| Bootstrap Icons | 1.11.x | MIT | <https://icons.getbootstrap.com> |
| Chart.js | 4.4.4 | MIT | <https://www.chartjs.org> |
| html2canvas | 1.4.1 | MIT | <https://html2canvas.hertzen.com> |
| JSZip | 3.10.1 | MIT 或 GPLv3（双许可，本项目按 MIT 使用） | <https://stuk.github.io/jszip> |

这些文件保留原始版权头，未做功能修改（仅本地引用）。

---

## 3. Python 运行依赖（`requirements.txt`，不随仓库打包）

| 包 | 许可（参考上游） |
|---|---|
| Flask | BSD-3-Clause |
| jieba | MIT |
| setuptools | MIT |
| psutil | BSD-3-Clause |
| requests | Apache-2.0 |

Windows 客户端依赖 .NET WPF 和 [Microsoft.Web.WebView2](https://www.nuget.org/packages/Microsoft.Web.WebView2/)，通过 SDK 和 NuGet 安装。命令行渲染可选用 Playwright，图片测试使用 Pillow。系统浏览器及 WebView2 运行时不随源码分发。

具体版本与许可全文以各包上游仓库/发行说明为准。

---

## 4. Windows 离线发行包

- 安装版包含 [CPython 3.12.10 embeddable x64](https://www.python.org/downloads/release/python-31210/) 与运行库，许可见安装目录的 `runtime/LICENSE.txt`、`runtime/packages/*.dist-info` 和 `jieba-license.txt`。
- 自包含版附带 .NET 10.0.16、Microsoft.WindowsDesktop.App、Microsoft.Web.WebView2 SDK 1.0.4402.50 和 [WebView2 Fixed Version Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) 159.0.4402.78。保留各自许可与第三方声明。WebView2 为微软组件，适用微软的 WebView2 分发及运行时许可。
- 安装向导由 [Inno Setup 6.4.3](https://jrsoftware.org/isinfo.php) 生成，使用 [简体中文翻译](https://github.com/kira-96/Inno-Setup-Chinese-Simplified-Translation)，许可见 `inno-license.txt` 和 `zh-license.txt`。
- 离线包不含 QQ、微信、QCE、Moect、Playwright 或测试数据库。

## 5. 许可说明

本项目自身源码（Python 后端、Jinja2 模板、除 `static/vendor/` 外的静态资源与文档）采用 [MIT License](LICENSE)。上述第三方组件不因本项目而被重新授权，使用时请遵守各自的许可协议。
