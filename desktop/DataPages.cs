using System.Data;
using System.IO;
using System.Windows.Threading;
using System.Net.Http;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using Microsoft.Win32;

namespace ChatInsight;

public partial class MainWindow
{
    DockPanel Browse(TextBox field, bool exe = false)
    {
        var browse = ActionButton("浏览…", () =>
        {
            if (exe)
            {
                var dialog = new OpenFileDialog { Filter = "Moect MCP|MoectMCP.exe|程序|*.exe" };
                if (dialog.ShowDialog(this) == true) field.Text = dialog.FileName;
            }
            else
            {
                var dialog = new OpenFolderDialog { Title = "选择文件夹" };
                if (dialog.ShowDialog(this) == true) field.Text = dialog.FolderName;
            }
            return Task.CompletedTask;
        });
        browse.VerticalAlignment = VerticalAlignment.Center;
        var panel = new DockPanel();
        DockPanel.SetDock(browse, Dock.Right);
        panel.Children.Add(browse);
        panel.Children.Add(field);
        return panel;
    }

    async Task Import()
    {
        var paths = await api.Call("desktop/paths");
        var platform = Choice("数据来源", ["QQ · QCE", "微信 · Moect"]);
        bool QQ() => platform.SelectedIndex == 0;
        var folder = Field("JSON 文件夹", S(paths, "qq_data"));
        var sessions = Selector("同步会话", true);
        var incremental = new CheckBox { Content = "只同步新增记录", IsChecked = true };
        var scope = Choice("同步范围", ["全部会话", "指定会话", "只同步好友", "只同步群聊"]);
        var selected = Hint("");
        var filter = Field("搜索名称或账号");
        var kind = Choice("会话类型", ["全部类型", "好友", "群聊"]);
        var source = Hint("点击“检查状态”可查看本机工具与在线账号。");
        JsonNode? toolData = null;
        string ToolUrl(string id, string key)
        {
            var value = toolData?[id]?[key]?.ToString();
            if (!string.IsNullOrEmpty(value)) return value;
            return id == "moect"
                ? (key == "releases" ? "https://github.com/mofan6/Moect/releases" : "https://github.com/mofan6/Moect")
                : (key == "releases" ? "https://github.com/shuakami/qq-chat-exporter/releases" : "https://github.com/shuakami/qq-chat-exporter");
        }
        string ToolPrompt(string id) => toolData?[id]?["prompt"]?.ToString() ?? "";
        void OpenExternal(string url)
        {
            if (string.IsNullOrWhiteSpace(url)) { Status("尚未获取到链接，请稍候重试。"); return; }
            try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(url) { UseShellExecute = true }); }
            catch (Exception ex) { Status("无法打开浏览器：" + ex.Message); }
        }
        var copyHint = Hint("");
        void CopyToolPrompt(string id)
        {
            var text = ToolPrompt(id);
            if (string.IsNullOrWhiteSpace(text)) { copyHint.Text = "尚未获取到提示词，请稍候重试。"; return; }
            try
            {
                for (int attempt = 0; ; attempt++)
                {
                    try { System.Windows.Clipboard.SetText(text); break; }
                    catch (System.Runtime.InteropServices.COMException) when (attempt < 3) { System.Threading.Thread.Sleep(80); }
                }
            }
            catch (Exception ex) { copyHint.Text = "复制到剪贴板失败：" + ex.Message; return; }
            var name = id == "qce" ? "QQ Chat Exporter（QCE）" : "Moect";
            copyHint.Text = $"已复制 {name} 的 Agent 配置提示词 ✓ 粘贴给能执行本机命令的 AI Agent 即可让它帮你配置。";
            Status($"已复制 {name} 的 Agent 配置提示词。");
        }
        var promptBox = Named(new TextBox
        {
            IsReadOnly = true, TextWrapping = TextWrapping.Wrap, AcceptsReturn = true,
            FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 12,
            MinHeight = 120, MaxHeight = 240, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            Visibility = Visibility.Collapsed, Margin = new Thickness(0, 6, 0, 6)
        }, "Agent 配置提示词");
        var batches = Selector("Moect 导出批次");
        var batchArea = Stack(Hint("选择一批已有记录，可将其路径填入上方文件夹。"), batches);
        batchArea.Visibility = Visibility.Collapsed;
        batches.SelectionChanged += (_, _) => { if (batches.SelectedItem is Option b) folder.Text = S(b.Data, "path"); };
        var picked = new HashSet<Option>();
        bool filtering = false;
        void Count() => selected.Text = $"已选择 {picked.Count} 个会话，当前显示 {sessions.Items.Count} 个。";
        sessions.SelectionChanged += (_, e) =>
        {
            if (filtering) return;
            foreach (Option opt in e.AddedItems) picked.Add(opt);
            foreach (Option opt in e.RemovedItems) picked.Remove(opt);
            Count();
        };
        void Filter()
        {
            if (sessions.ItemsSource == null) return;
            filtering = true;
            try
            {
                sessions.Items.Filter = item => item is Option o &&
                    (kind.SelectedIndex == 0 || (kind.SelectedIndex == 2) == (S(o.Data, QQ() ? "kind" : "category") == "group")) &&
                    o.Caption.Contains(filter.Text.Trim(), StringComparison.OrdinalIgnoreCase);
                sessions.UnselectAll();
                foreach (Option o in sessions.Items) if (picked.Contains(o)) sessions.SelectedItems.Add(o);
            }
            finally { filtering = false; }
            Count();
        }
        kind.SelectionChanged += (_, _) => Filter();
        filter.TextChanged += (_, _) => Filter();
        async Task Sessions()
        {
            picked.Clear();
            sessions.ItemsSource = null;
            Count();
            var result = await api.Call(QQ() ? "qce/sessions?force=1" : "moect/conversations");
            sessions.ItemsSource = Options(result[QQ() ? "sessions" : "conversations"]!, x =>
                $"{S(x,"name")}　·　{S(x, QQ() ? "identifier" : "session_id")}　·　{(S(x,QQ() ? "kind" : "category") == "group" ? "群聊" : "好友")}　·　本机 {N(x,"local_messages"):N0} 条　{S(x,"local_last")}");
            Filter();
        }
        var sessionPanel = Stack(Hint("搜索会话，筛选时保留已选择的项目。"), filter, Row(kind,
            ActionButton("重新读取", Sessions),
            ActionButton("全选可见项", () => { sessions.SelectAll(); return Task.CompletedTask; }),
            ActionButton("全部取消", () => { picked.Clear(); sessions.UnselectAll(); Count(); return Task.CompletedTask; })),
            sessions, selected);
        sessionPanel.Visibility = Visibility.Collapsed;
        scope.SelectionChanged += async (_, _) =>
        {
            sessionPanel.Visibility = scope.SelectedIndex == 1 ? Visibility.Visible : Visibility.Collapsed;
            if (scope.SelectedIndex == 1) await Execute(Sessions, "正在读取会话…");
        };
        async Task Probe()
        {
            var info = await api.Call(QQ() ? "qce/status" : "moect/status");
            if (QQ())
            {
                string State(string key) => info[key]?.GetValue<bool>() == true ? "是" : "否";
                source.Text = $"服务运行 {State("running")}　登录 {State("online")}　桥接就绪 {State("bridge_ok")}　令牌已配置 {State("token_found")}\n" +
                    $"账号 {info["self_info"]?["nick"]}　端口 {info["port"]}　已导入 {info["local"]?["qq_messages"]} 条　{info["auth_error"] ?? info["error"]}";
            }
            else source.Text = $"快照来源 {info["snapshot"]?["source"]}　更新于 {info["snapshot"]?["imported_at"]}　已导入 {info["local"]?["wechat_messages"]} 条\n{info["error"]}";
        }
        var launch = ActionButton("启动 QCE", async () =>
        {
            JsonNode run;
            try { run = await api.Call("qce/launch", new { kill_qq = false }); }
            catch (Backend.QqRunningException)
            {
                if (MessageBox.Show(this, "QQ 仍在运行。启动 QCE 需要关闭并重新打开 QQ，未保存的内容可能丢失。继续吗？",
                    "重启 QQ", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes) return;
                run = await api.Call("qce/launch", new { kill_qq = true });
            }
            Status(S(run, "message"));
            source.Text = "请完成登录，然后点击“检查状态”确认桥接已就绪。";
        });
        var refresh = ActionButton("刷新微信快照", async () =>
        {
            await api.Call("moect/refresh", new { timeout = 45 });
            await api.Call("refresh");
            await Probe();
            if (scope.SelectedIndex == 1) await Sessions();
            Status("快照已刷新。");
        }, false, "请在 Moect 窗口中确认刷新…");
        var scan = ActionButton("扫描微信批次", async () =>
        {
            var found = await api.Call("moect/export-folders?root=" + Uri.EscapeDataString(
                string.IsNullOrEmpty(S(paths,"moect_export")) ? folder.Text.Trim() : S(paths,"moect_export")));
            batches.ItemsSource = Options(found["folders"]!, x => $"{S(x,"name")}　{N(x,"session_count")} 个会话　{S(x,"exported_at")}　{S(x,"path")}");
            batchArea.Visibility = batches.Items.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
            Status(batches.Items.Count > 0 ? "请选择批次，然后点击“开始导入”。" : "没有找到导出批次。请检查设置中的微信批次根目录。");
        });
        scan.Visibility = refresh.Visibility = Visibility.Collapsed;
        platform.SelectionChanged += (_, _) =>
        {
            folder.Text = S(paths, QQ() ? "qq_data" : "wechat_data");
            picked.Clear();
            sessions.ItemsSource = null;
            scope.ItemsSource = QQ() ? new[] {"全部会话", "指定会话", "只同步好友", "只同步群聊"} : ["全部会话", "指定会话"];
            scope.SelectedIndex = kind.SelectedIndex = 0;
            filter.Clear();
            batchArea.Visibility = Visibility.Collapsed;
            scan.Visibility = refresh.Visibility = QQ() ? Visibility.Collapsed : Visibility.Visible;
            launch.Visibility = QQ() ? Visibility.Visible : Visibility.Collapsed;
            promptBox.Text = ToolPrompt(QQ() ? "qce" : "moect");
            source.Text = QQ() ? "使用 QCE 连接本机 QQ。仅同步已缓存的消息。" : "连接 Moect 读取已有微信快照，刷新可能需要在 Moect 中确认。";
        };
        async Task Load(bool sync)
        {
            bool some = scope.SelectedIndex == 1;
            var keys = picked.Select(x => S(x.Data, QQ() ? "key" : "session_id")).ToArray();
            if (sync && some && keys.Length == 0) throw new ArgumentException("请先选择会话。");
            if (!sync && !System.IO.Directory.Exists(folder.Text.Trim())) throw new ArgumentException("请选择存在的文件夹。");
            var start = sync ? await api.Call(QQ() ? "qce/sync" : "moect/sync", new
            {
                incremental = incremental.IsChecked == true, scope = new[] {"all","selected","friends","groups"}[scope.SelectedIndex],
                session_ids = some ? keys : null, session_keys = some ? keys : null
            }) : await api.Call(QQ() ? "import/qq" : "import/wechat", new { folder_path = folder.Text.Trim() });
            var done = await api.Wait("import", start, ShowProgress);
            var errors = N(done, "failed_files") + N(done, "errors");
            await Navigate(Page.Home);
            Status($"新增 {N(done, "total_messages"):N0} 条消息" + (errors > 0 ? $"，有 {errors} 项失败，请检查日志。" : "。"));
        }
        var toolInfo = Hint("正在检测 Moect 与 QQ Chat Exporter（QCE）的安装位置…");
        var toolBrief = Hint("正在检测第三方工具…");
        async Task LoadTools()
        {
            var status = await api.Call("integrations/status");
            var tools = status["platforms"]!;
            toolData = tools;
            var lines = new List<string>();
            var brief = new List<string>();
            foreach (var (id, title) in new[] { ("moect", "微信 · Moect"), ("qce", "QQ · QCE") })
            {
                var item = tools[id]!;
                bool installed = item["installed"]?.GetValue<bool>() == true;
                string where = S(item, "active_path");
                string how = S(item, "source") switch {
                    "configured" => "已配置", "config" => "配置文件", "env" => "环境变量",
                    "registry" => "注册表", "detected" => "自动检测", "missing" => "未找到", _ => ""
                };
                lines.Add($"{title}：{(installed ? "已安装" : "未安装")}　{(where == "" ? "（未填写路径）" : where)}{(how == "" ? "" : $"　[{how}]")}");
                if (item["issues"] is JsonArray problems)
                    foreach (var problem in problems) lines.Add($"　· {problem}");
                brief.Add($"{(id == "moect" ? "Moect" : "QCE")}：{(installed ? "已检测到" : "未找到")}");
            }
            toolInfo.Text = string.Join("\n", lines);
            toolBrief.Text = $"第三方导出工具 · {string.Join("　", brief)}（点击「展开指引」查看路径、下载与 Agent 配置提示词）";
            promptBox.Text = ToolPrompt(QQ() ? "qce" : "moect");
        }
        var toolsBody = Stack(
            Hint("Chat Insight 不含聊天记录读取或导出实现：微信使用 Moect（github.com/mofan6/Moect），QQ 使用 QQ Chat Exporter（QCE，github.com/shuakami/qq-chat-exporter），均为独立第三方开源工具，需自行下载安装；本项目只通过本机接口或导出文件与它们对接。"),
            toolInfo,
            Row(ActionButton("自动检测并填入配置", async () =>
            {
                var info = await api.Call("integrations/detect", new { apply = true });
                var changes = info["applied"]!.AsObject().Select(kv => $"{kv.Key} = {kv.Value}").ToArray();
                await Navigate(Page.Import);
                Status(changes.Length > 0 ? "已自动检测并写入配置：" + string.Join("；", changes) : "已检测安装位置，当前配置有效，无需改动。");
            }, true, "正在检测 Moect 与 QCE 的安装位置…"),
                ActionButton("重新检测", LoadTools)),
            Row(ActionButton("下载 Moect（Releases）", () => { OpenExternal(ToolUrl("moect", "releases")); return Task.CompletedTask; }),
                ActionButton("下载 QCE（Releases）", () => { OpenExternal(ToolUrl("qce", "releases")); return Task.CompletedTask; })),
            Row(ActionButton("复制 Moect 提示词", () => { CopyToolPrompt("moect"); return Task.CompletedTask; }),
                ActionButton("复制 QCE 提示词", () => { CopyToolPrompt("qce"); return Task.CompletedTask; }),
                ActionButton("显示 / 隐藏提示词", () =>
                {
                    promptBox.Visibility = promptBox.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
                    return Task.CompletedTask;
                })),
            promptBox,
            copyHint,
            Hint("不会配置？点「复制 … 提示词」，把整段提示词粘贴给能执行本机命令的 AI Agent（WorkBuddy、Claude Code、Cursor 等），它会按你的实际路径完成检测、写配置与连通验证；下载请点上方对应的 Releases 按钮。使用顺序：安装 Moect / QCE → 自动检测并填入配置 → 在下方「连接本机工具」中测试连接并启动。"));
        toolsBody.Visibility = Visibility.Collapsed;
        Button guideToggle = null!;
        guideToggle = ActionButton("展开指引", () =>
        {
            bool open = toolsBody.Visibility != Visibility.Visible;
            toolsBody.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
            guideToggle.Content = open ? "收起指引" : "展开指引";
            return Task.CompletedTask;
        });
        var toolCard = Card(Row(Text("第三方导出工具与配置", 17, true), guideToggle), toolBrief, toolsBody);
        Add(toolCard, Row(Text("数据来源"), platform),
            Card(Text("从文件夹导入", 17, true), Hint("选择包含聊天 JSON 的导出目录。重复消息会按来源标识跳过。"),
                 Browse(folder), Row(ActionButton("开始导入", () => Load(false), true, "正在导入…"), scan), batchArea),
            Card(Text("连接本机工具", 17, true), source, Row(launch, refresh, ActionButton("检查状态", Probe),
                ActionButton("测试连接", async () =>
                {
                    var result = await api.Call("integrations/test", new { platform = QQ() ? "qce" : "moect" });
                    var advice = S(result, "hint");
                    Status(S(result, "message") + (advice == "" ? "" : "　" + advice));
                }), ActionButton("配置工具", () => Navigate(Page.Settings))),
                Row(scope, incremental), sessionPanel, Row(ActionButton("开始同步", () => Load(true), true))));
        await LoadTools();
        var history = await api.Call("import/history");
        if (history.AsArray().Count > 0)
        {
            var list = Selector("导入历史");
            list.ItemsSource = Options(history, item =>
                 $"{S(item,"import_time")}　{Platform(item)}　{S(item, "file_name")}　·　新增 {N(item, "message_count"):N0} 条　{S(item,"status")}");
            Add(Card(Text("最近导入", 17, true), list));
        }
    }

    readonly HashSet<string> rememberedGroups = new();
    async Task Export()
    {
        var mode = Choice("导出范围", ["指定联系人", "指定群聊", "全部私聊"]);
        var platform = Choice("平台", ["全部平台", "QQ", "微信"]);
        string PlatformFilter() => new[] {"","qq","wechat"}[platform.SelectedIndex];
        var min = Field("消息门槛", "0");
        min.Width = 90;
        var filter = Field("按名称查找");
        var list = Selector("导出对象");
        var output = Field("保存目录", Path.Combine(api.DataFolder,"exports"));
        var note = Hint("");
        var total = Hint("");
        var result = Hint("");
        var remote = new CheckBox { Content = "导出后将聊天原文压缩上传到远程 AI 服务" };
        var url = Field("上传地址");
        var token = Named(new PasswordBox { MinHeight = 34 }, "上传令牌");
        var upload = Stack(Hint("接口地址"), url, Hint("上传令牌（仅本次使用）"), token);
        upload.Visibility = Visibility.Collapsed;
        remote.Checked += (_, _) => upload.Visibility = Visibility.Visible;
        remote.Unchecked += (_, _) => { upload.Visibility = Visibility.Collapsed; token.Clear(); };
        bool groups = false, updating = false;
        Option[] choices = [];
        int threshold = 0;
        void Count()
        {
            total.Text = groups ? $"当前可见 {list.Items.Count} 个群，已选 {choices.Count(x => rememberedGroups.Contains(S(x.Data,"group_key")))} 个" :
                mode.SelectedIndex == 2 ? $"将导出符合条件的全部 {choices.Length} 个联系人" : $"找到 {list.Items.Count} 个联系人";
        }
        void Filter()
        {
            updating = true;
            try
            {
                list.ItemsSource = choices.Where(o => o.Caption.Contains(filter.Text.Trim(), StringComparison.OrdinalIgnoreCase)).ToArray();
                if (groups)
                    foreach (Option option in list.Items)
                        if (rememberedGroups.Contains(S(option.Data,"group_key"))) list.SelectedItems.Add(option);
            }
            finally { updating = false; }
            Count();
        }
        list.SelectionChanged += (_, ev) =>
        {
            if (!groups || updating) return;
            foreach (Option o in ev.AddedItems) rememberedGroups.Add(S(o.Data,"group_key"));
            foreach (Option o in ev.RemovedItems) rememberedGroups.Remove(S(o.Data,"group_key"));
            Count();
        };
        var all = Row(ActionButton("全选当前结果", () => { list.SelectAll(); return Task.CompletedTask; }),
            ActionButton("清空选择", () => { rememberedGroups.Clear(); list.UnselectAll(); Count(); return Task.CompletedTask; }));
        async Task Change()
        {
            choices = [];
            Filter();
            groups = mode.SelectedIndex == 1;
            filter.Clear();
            filter.Visibility = mode.SelectedIndex == 2 ? Visibility.Collapsed : Visibility.Visible;
            all.Visibility = groups ? Visibility.Visible : Visibility.Collapsed;
            note.Text = groups ? "按平台和群名汇总，消息数至少达到门槛。可多选，筛选时保留选项。" :
                "至少一个平台的私聊消息数须超过门槛。相同实名会合并到同一个文件。";
            list.SelectionMode = groups ? SelectionMode.Multiple : SelectionMode.Single;
            if (!int.TryParse(min.Text, out threshold) || threshold < 0) throw new ArgumentException("门槛应为非负整数。");
            var data = await api.Call((groups ? "export/group-candidates" : "export/candidates") +
                $"?platform={PlatformFilter()}&min_messages={threshold}");
            choices = Options(data[groups ? "groups" : "candidates"]!, x => groups ?
                $"{S(x,"display_name")}　·　{Platform(x)}　{N(x,"message_count"):N0} 条　{N(x,"sender_count")} 人　{S(x,"first_message_at")} 至 {S(x,"last_message_at")}" :
                $"{S(x,"display_name")}　·　{N(x,"total_messages"):N0} 条　{string.Join("　", Items(x["platforms"]!).Select(p => $"{Platform(p)} {N(p,"message_count"):N0}"))}");
            Filter();
        }
        async Task Save()
        {
            if (!int.TryParse(min.Text, out int current) || current != threshold) throw new ArgumentException("请先应用当前门槛。");
            if (choices.Length == 0) throw new ArgumentException("当前条件下没有可导出的会话。");
            var keys = choices.Select(x => S(x.Data,"group_key")).Where(rememberedGroups.Contains).ToArray();
            var person = mode.SelectedIndex == 0 ? S(Selected(list), "person_key") : null;
            if (groups && keys.Length == 0) throw new ArgumentException("请先选择群聊。");
            if (string.IsNullOrWhiteSpace(output.Text)) throw new ArgumentException("请先选择保存目录。");
            bool enabled = remote.IsChecked == true;
            if (enabled)
            {
                if (!Uri.TryCreate(url.Text.Trim(), UriKind.Absolute, out var to) ||
                    !(to.Scheme == "https" || to.IsLoopback && to.Scheme == "http") || string.IsNullOrWhiteSpace(token.Password))
                    throw new ArgumentException("需要 HTTPS 接口和上传令牌。本机服务也支持 HTTP。");
                var target = groups ? $"{keys.Length} 个群聊" : person ?? $"{choices.Length} 个联系人";
                if (MessageBox.Show(this, $"将把 {target} 的聊天原文和身份信息发送到 {to.Authority}。确认上传？",
                    "确认发送原文", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes) return;
            }
            var task = await api.Call("export/json", new {
                output_dir = output.Text.Trim(), min_messages = threshold, platform = PlatformFilter(),
                export_mode = groups ? "group" : "private", group_keys = keys, person_key = person,
                remote_ai = enabled ? new { enabled, url = url.Text.Trim(), token = token.Password } : null
            });
            remote.IsChecked = false;
            var done = (await api.Wait("export", task, ShowProgress))["result"]!;
            var summary = done["file_path"] != null ? $"已保存至 {done["file_path"]}" :
                $"已导出 {N(done,"file_count")} 个文件至 {done["export_dir"]}";
            if (done["remote_ai"] is JsonNode info)
                summary += $"\n上传成功 {info["uploaded_count"]}/{info["file_count"]}　" +
                    string.Join("\n", Items(info["uploads"]!).Select(x => $"{x["file_name"]}　{x["task_id"] ?? x["message"] ?? x["status"]}"));
            if (done["missing_group_keys"] is JsonArray missing && missing.Count > 0) summary += $"\n有 {missing.Count} 个群无法导出。";
            result.Text = summary;
            Status(summary.Split('\n')[0]);
        }
        filter.TextChanged += (_, _) => Filter();
        mode.SelectionChanged += async (_, _) => await Execute(Change);
        platform.SelectionChanged += async (_, _) => await Execute(Change);
        Add(Card(Text("聊天原文 JSON", 17, true), Row(mode, platform, Text("门槛"), min, ActionButton("应用", Change)), note,
            filter, all, total, list),
            Card(Text("保存目录", 17, true), Hint("文件包含聊天原文和身份信息。同名文件可能被覆盖，请使用空文件夹。"),
                 Browse(output), remote, upload, Row(ActionButton("导出 JSON", Save, true)), result));
        await Change();
    }

    // 用户实名配置页见 PeoplePage.cs。

    async Task Settings()
    {
        var paths = await api.Call("desktop/paths");
        var wx = Field("微信导出目录", S(paths, "wechat_data"));
        var qq = Field("QQ 导出目录", S(paths, "qq_data"));
        var moect = Field("MoectMCP.exe", S(paths, "moect_mcp"));
        var qce = Field("QCE 安装目录", S(paths, "qce_dir"));
        var wxExports = Field("微信批次根目录", S(paths, "moect_export"));
        var clear = new CheckBox { Content = "清除已保存的 QCE 令牌，恢复自动读取" };
        var port = Field("QCE 端口", S(paths, "qce_port"));
        var token = Named(new PasswordBox { MinHeight = 34 }, "QCE 令牌");
        var ai = (await api.Call("ai/config"))["config"]!;
        var model = Field("模型", S(ai, "model"));
        var url = Field("API 地址", S(ai, "base_url"));
        var key = Named(new PasswordBox { MinHeight = 34 }, "API Key");
        var state = Hint("检测工具不会启动 QQ 或微信。");
        Add(Card(Text("本机环境", 17, true), Hint($"程序数据目录　{api.DataFolder}"), state,
            Row(ActionButton("打开数据目录", () => { OpenFolder(api.DataFolder); return Task.CompletedTask; }),
                ActionButton("检查工具安装", async () =>
                {
                    var tools = (await api.Call("integrations/status"))["platforms"]!;
                    state.Text = string.Join("\n", new[] {"qce", "moect"}.Select(k => $"{k.ToUpperInvariant()}　" +
                        (tools[k]?["issues"] is JsonArray problems && problems.Count > 0 ? string.Join("　", problems) : "没有发现配置问题")));
                }))),
            Card(Text("导入与同步", 17, true), Hint("QQ 导出目录"), Browse(qq), Hint("微信导出目录"), Browse(wx),
            Hint("微信批次根目录"), Browse(wxExports),
            Hint("MoectMCP.exe"), Browse(moect, true), Hint("QCE 安装目录"), Browse(qce),
            Hint("QCE 端口"), port, Hint("QCE 令牌（留空保留原值）"), token, clear,
            Row(ActionButton("保存配置", async () =>
            {
                if (!int.TryParse(port.Text, out int value) || value is < 1 or > 65535)
                    throw new ArgumentException("端口范围为 1–65535。");
                var changes = new Dictionary<string, object> {
                    ["qq_data"] = qq.Text.Trim(), ["wechat_data"] = wx.Text.Trim(), ["moect_mcp"] = moect.Text.Trim(),
                    ["moect_export"] = wxExports.Text.Trim(), ["qce_dir"] = qce.Text.Trim(), ["qce_port"] = value
                };
                if (clear.IsChecked == true) changes["qce_token"] = "";
                else if (token.Password.Length > 0) changes["qce_token"] = token.Password;
                await api.Call("config/paths", changes);
                token.Clear();
                clear.IsChecked = false;
                Status("路径配置已保存。");
            }, true), ActionButton("自动检测工具", async () =>
            {
                var info = await api.Call("integrations/detect", new { apply = false });
                var found = info["detected"]!;
                if (found["moect"]?["exe"]?.ToString() is {Length: >0} path) moect.Text = path;
                if (found["moect"]?["export_dir"]?.ToString() is {Length: >0} wxPath) wxExports.Text = wxPath;
                if (found["qce"]?["dir"]?.ToString() is {Length: >0} dir) qce.Text = dir;
                Status("检测完成，请核对工具路径后保存。");
            }))),
            Card(Text("AI 点评", 17, true), Hint("仅在生成报告时主动勾选才会使用。密钥保存在本机 ai_config.json 中。"),
                Hint("API 地址"), url, Hint("模型"), model,
                Hint(ai["has_api_key"]?.GetValue<bool>() == true ? "API Key 已配置，留空沿用" : "API Key"), key,
                Row(ActionButton("保存 AI 配置", async () =>
                {
                    var result = await api.Call("ai/config", new { api_key = key.Password, model = model.Text, base_url = url.Text });
                    key.Clear();
                    Status(S(result, "message"));
                }))));
        var confirm = Field("输入确认清空");
        var cleanup = new Expander { Header = "清空聊天数据", Content = Stack(
            Hint("将永久删除当前数据库的聊天记录、用户和导入历史。保留已生成的报告、导出文件与配置。输入“确认清空”后才可执行。"),
            confirm, Row(ActionButton("清空当前数据库", async () =>
            {
                if (confirm.Text != "确认清空") throw new ArgumentException("请输入“确认清空”。");
                if (MessageBox.Show(this, "确定永久删除聊天记录、联系人和导入历史？", "清空数据",
                    MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes) return;
                await api.Call("cleanup", new {});
                rememberedGroups.Clear();
                dataPage = 0;
                await Navigate(Page.Home);
                Status("已清空原始数据，保留报告和导出文件。");
            }))) };
        Add(Card(cleanup));
    }

    DispatcherTimer logTimer = new();
    async Task Logs()
    {
        var files = Selector("日志文件");
        var contents = Field("日志内容");
        contents.IsReadOnly = true;
        contents.TextWrapping = TextWrapping.Wrap;
        contents.VerticalScrollBarVisibility = ScrollBarVisibility.Auto;
        contents.Height = 300;
        async Task Read()
        {
            if (files.SelectedItem != null)
            {
                if (Selected(files)["size"]!.GetValue<long>() > 10 * 1024 * 1024)
                {
                    contents.Text = "日志大于 10 MiB，请使用另存日志。";
                    return;
                }
                contents.Text = (await api.Call("logs/content/" + Uri.EscapeDataString(S(Selected(files), "name")))).ToString();
                contents.ScrollToEnd();
            }
        }
        async Task Refresh()
        {
            string previous = files.SelectedItem is Option o ? S(o.Data,"name") : "";
            var options = Options(await api.Call("logs/list"), x =>
                $"{S(x,"name")}　·　{S(x,"modified_time").Replace('T',' ').Split('.')[0]}　·　{S(x,"size")} 字节");
            files.ItemsSource = options;
            files.SelectedItem = options.FirstOrDefault(x => S(x.Data,"name") == previous) ?? options.FirstOrDefault();
            if (options.Length == 0) contents.Text = "暂无日志。";
            else await Read();
        }
        var auto = new CheckBox { Content = "每 30 秒刷新", IsChecked = true };
        logTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(30) };
        logTimer.Tick += async (_, _) => { if (auto.IsChecked == true) await Execute(Refresh); };
        files.SelectionChanged += async (_, _) => await Execute(Read);
        Add(Card(Text("运行日志", 17, true), Hint("日志中可能包含会话名和本地路径。"), files, Row(auto,
            ActionButton("另存日志", async () =>
            {
                var file = Path.GetFileName(S(Selected(files), "name"));
                var picker = new SaveFileDialog { Filter = "日志|*.log", FileName = file };
                if (picker.ShowDialog(this) == true)
                {
                    await Task.Run(() => File.Copy(Path.Combine(api.DataFolder,"logs",file), picker.FileName, true));
                    Status("日志已保存。");
                }
            })), contents));
        logTimer.Start();
        await Refresh();
    }

    string order = "id", direction = "DESC";
    int pageSize = 50;
    async Task Database()
    {
        string[] names = ["chat_messages", "users", "import_history"];
        var table = Choice("数据表", ["聊天记录", "用户信息", "导入历史"], Array.IndexOf(names, dataTable));
        var search = Field("关键词", dataSearch);
        search.Width = 210;
        var size = Choice("每页行数", ["25","50","100","200","500"], Array.IndexOf(new[] {25,50,100,200,500},pageSize));
        var sort = Choice("排序字段", ["ID"]);
        var dir = Choice("排序方向", ["降序","升序"], direction == "DESC" ? 0 : 1);
        var result = await api.Call($"database/{dataTable}/rows?page={dataPage + 1}&limit={pageSize}&order_by={order}&order_dir={direction}&search={Uri.EscapeDataString(dataSearch)}");
        var columns = Items(result["columns"]!).ToList();
        sort.ItemsSource = columns.Select(c => S(c, "label")).ToArray();
        sort.SelectedIndex = Math.Max(0, columns.FindIndex(c => S(c, "name") == order));
        async Task Query(int page)
        {
            bool switched = dataTable != names[table.SelectedIndex];
            order = switched ? "id" : S(columns[sort.SelectedIndex], "name");
            direction = dir.SelectedIndex == 0 ? "DESC" : "ASC";
            pageSize = int.Parse((string)size.SelectedItem);
            dataTable = names[table.SelectedIndex];
            dataSearch = search.Text;
            dataPage = page;
            await Navigate(Page.Data);
        }
        var data = new DataTable();
        var cols = columns;
        foreach (var c in cols) data.Columns.Add(S(c, "label"));
        foreach (var item in Items(result["rows"]!))
            data.Rows.Add(cols.Select(c => S(item, S(c, "name"))).ToArray());
        var grid = Named(new DataGrid
        {
            IsReadOnly = true, AutoGenerateColumns = true, ItemsSource = data.DefaultView,
            Height = 330, RowHeight = 34, MaxColumnWidth = 280, SelectionMode = DataGridSelectionMode.Single
        }, "数据预览");
        var pager = result["pagination"]!;
        var editor = Stack();
        async Task Detail()
        {
            if (grid.SelectedItem is not DataRowView view) throw new ArgumentException("请选择一行。");
            var route = $"database/{dataTable}/rows/{view[0]}";
            var row = (await api.Call(route))["row"]!;
            var fields = new Dictionary<string, TextBox>();
            editor.Children.Clear();
            editor.Children.Add(Text($"记录 #{view[0]}", 17, true));
            foreach (var col in cols.Where(c => c["editable"]!.GetValue<bool>()))
            {
                var key = S(col, "name");
                var box = Field(S(col, "label"), S(row, key));
                fields.Add(key, box);
                editor.Children.Add(Hint(S(col, "label")));
                editor.Children.Add(box);
            }
            editor.Children.Add(Row(ActionButton("保存修改", async () =>
            {
                var changes = fields.Where(kv => kv.Value.Text != S(row, kv.Key)).ToDictionary(kv => kv.Key, kv => kv.Value.Text);
                await api.Call(route, new { changes }, HttpMethod.Put);
                await Query(dataPage);
                Status("记录已更新。");
            }, true), ActionButton("删除记录", async () =>
            {
                if (MessageBox.Show(this, $"确定删除记录 #{view[0]}？此操作无法撤销。", "删除记录",
                    MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes) return;
                await api.Call(route, null, HttpMethod.Delete);
                await Query(dataPage > 0 && data.Rows.Count == 1 ? dataPage - 1 : dataPage);
                Status("已删除记录。");
            })));
            Scroller.ScrollToEnd();
        }
        Add(Card(Row(table, search, ActionButton("查询", () => Query(0), true)),
            Row(Text("排序"), sort, dir, Text("每页"), size),
            Hint($"共 {N(pager, "total"):N0} 条。表格中的长文本仅显示开头，选择一行查看完整内容。"), grid,
            Pagination(dataPage, dataPage + 1 < N(pager, "pages"), Query),
            Row(ActionButton("查看或编辑选中行", Detail)), editor));
    }
}
