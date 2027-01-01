using System.IO;
using System.Net.Http;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;

namespace ChatInsight;

public partial class MainWindow
{
    sealed class UserRowState
    {
        public int Id;
        public JsonNode User = null!;
        public string Original = "";
        public TextBox Input = null!;
        public TextBlock Status = null!;
        public DispatcherTimer Timer = null!;
    }

    static readonly Brush WeChatAvatarBrush = AvatarBrush(0x10, 0xB9, 0x81);
    static readonly Brush QqAvatarBrush = AvatarBrush(0x0E, 0xA5, 0xE9);

    static Brush AvatarBrush(byte r, byte g, byte b)
    {
        var brush = new SolidColorBrush(Color.FromRgb(r, g, b));
        brush.Freeze();
        return brush;
    }

    static TextBlock CellText(string value, double size = 13.5)
    {
        var text = Text(value, size);
        text.TextWrapping = TextWrapping.NoWrap;
        text.TextTrimming = TextTrimming.CharacterEllipsis;
        text.ToolTip = value;
        return text;
    }

    // 与浏览器版「配置管理 → 用户实名配置」同一套表格：头像、标识符、昵称、消息数、行内自动保存的实名和状态。
    async Task People()
    {
        var users = Items(await api.Call("users")).ToList();
        var token = pageCancel.Token;

        var search = Field("搜索联系人");
        var onlyActive = Named(new CheckBox
        {
            Content = "仅显示 ≥200 条", IsChecked = true, VerticalAlignment = VerticalAlignment.Center
        }, "仅显示 ≥200 条");
        var showGroups = Named(new CheckBox
        {
            Content = "显示群聊", VerticalAlignment = VerticalAlignment.Center
        }, "显示群聊");
        var summary = Hint("");
        var rows = new StackPanel();
        var table = new ScrollViewer
        {
            Content = rows,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            MaxHeight = 620,
            Padding = new Thickness(0, 2, 6, 2)
        };

        const double platformWidth = 176, identifierWidth = 168, countWidth = 84, nameWidth = 206, statusWidth = 92;

        Grid RowGrid()
        {
            var grid = new Grid();
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(platformWidth) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(identifierWidth) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(countWidth) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(nameWidth) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(statusWidth) });
            return grid;
        }

        static void Place(Grid grid, int column, FrameworkElement element)
        {
            element.Margin = new Thickness(0, 0, 12, 0);
            element.VerticalAlignment = VerticalAlignment.Center;
            Grid.SetColumn(element, column);
            grid.Children.Add(element);
        }

        FrameworkElement Header()
        {
            var grid = RowGrid();
            grid.Margin = new Thickness(0, 0, 0, 6);
            var labels = new[] { "平台 / 头像", "标识符", "昵称", "消息数", "真实姓名（自动保存）", "状态" };
            for (int i = 0; i < labels.Length; i++)
            {
                var label = Text(labels[i], 12.5, true);
                label.Opacity = .7;
                label.TextWrapping = TextWrapping.NoWrap;
                if (i == 3) label.HorizontalAlignment = HorizontalAlignment.Right;
                Place(grid, i, label);
            }
            return grid;
        }

        var avatarCache = new Dictionary<int, BitmapImage?>();
        var avatarWaiters = new Dictionary<int, List<Grid>>();

        void ApplyAvatar(Grid host, BitmapImage image)
        {
            host.Children.Add(new Ellipse
            {
                Width = 34, Height = 34,
                Fill = new ImageBrush(image) { Stretch = Stretch.UniformToFill }
            });
        }

        async Task<BitmapImage?> FetchAvatar(int id, CancellationToken cancel)
        {
            var bytes = await api.Bytes($"api/users/{id}/avatar", cancel);
            if (bytes == null || bytes.Length < 16) return null;
            // 占位 SVG 不渲染，直接保留首字母头像。
            bool supported = bytes[0] == 0xFF || bytes[0] == 0x89 || bytes[0] == 0x47
                || (bytes[0] == 0x52 && bytes[1] == 0x49) || (bytes[0] == 0x42 && bytes[1] == 0x4D);
            if (!supported) return null;
            return await Task.Run(() =>
            {
                try
                {
                    using var stream = new MemoryStream(bytes);
                    var bitmap = new BitmapImage();
                    bitmap.BeginInit();
                    bitmap.CacheOption = BitmapCacheOption.OnLoad;
                    bitmap.StreamSource = stream;
                    bitmap.EndInit();
                    bitmap.Freeze();
                    return bitmap;
                }
                catch { return null; }
            }, cancel);
        }

        void RequestAvatar(int id, Grid host)
        {
            if (avatarCache.TryGetValue(id, out var cached))
            {
                if (cached != null) ApplyAvatar(host, cached);
                return;
            }
            if (avatarWaiters.TryGetValue(id, out var waiting)) { waiting.Add(host); return; }
            avatarWaiters[id] = [host];
            _ = Task.Run(async () =>
            {
                BitmapImage? image = null;
                try { image = await FetchAvatar(id, token); } catch { }
                await Dispatcher.InvokeAsync(() =>
                {
                    avatarCache[id] = image;
                    if (avatarWaiters.Remove(id, out var hosts) && image != null)
                        foreach (var h in hosts.ToArray())
                            if (h.Parent != null) ApplyAvatar(h, image);
                });
            });
        }

        static void SetStatus(UserRowState state, string text)
        {
            state.Status.Text = text;
            state.Status.Opacity = text == "自动保存" ? .66 : .92;
            state.Status.FontWeight = text.StartsWith("已保存") ? FontWeights.SemiBold : FontWeights.Normal;
        }

        async Task ResetLater(UserRowState state)
        {
            await Task.Delay(2000);
            if (closed) return;
            try
            {
                await Dispatcher.InvokeAsync(() =>
                {
                    if (state.Status.Text.StartsWith("已保存")) SetStatus(state, "自动保存");
                });
            }
            catch { }
        }

        async Task SaveRealName(UserRowState state, bool silent)
        {
            string value = state.Input.Text.Trim();
            if (value.Length == 0) { SetStatus(state, "不能为空"); return; }
            if (value == state.Original) { SetStatus(state, "自动保存"); return; }
            SetStatus(state, "保存中…");
            try
            {
                await api.Call($"users/{state.Id}", new { real_name = value }, HttpMethod.Put);
                state.Original = value;
                state.User["real_name"] = value;
                SetStatus(state, "已保存 ✓");
                if (!silent) Status("联系人实名已保存。");
                _ = ResetLater(state);
            }
            catch (Exception ex)
            {
                SetStatus(state, "保存失败");
                if (!silent) Status("实名保存失败：" + ex.Message);
            }
        }

        void OnNameChanged(UserRowState state)
        {
            state.Timer.Stop();
            string value = state.Input.Text.Trim();
            if (value.Length == 0) { SetStatus(state, "不能为空"); return; }
            if (value == state.Original) { SetStatus(state, "自动保存"); return; }
            SetStatus(state, "等待自动保存…");
            state.Timer.Start();
        }

        FrameworkElement BuildRow(JsonNode user)
        {
            int id = N(user, "id");
            string platform = S(user, "platform");
            bool isGroup = user["is_group_chat"]?.GetValue<bool>() == true;
            string nickname = S(user, "nickname");
            string realName = S(user, "real_name");
            string identifier = S(user, "identifier");
            int count = N(user, "message_count");

            var grid = RowGrid();
            var line = new Border
            {
                Child = grid,
                Padding = new Thickness(0, 5, 0, 5),
                BorderThickness = new Thickness(0, 0, 0, 1),
                Background = Brushes.Transparent
            };
            line.SetResourceReference(Border.BorderBrushProperty, "CardStrokeColorDefaultBrush");

            // 平台 / 头像
            var avatarHost = new Grid { Width = 34, Height = 34, Margin = new Thickness(0, 0, 10, 0), VerticalAlignment = VerticalAlignment.Center };
            avatarHost.Children.Add(new Ellipse { Width = 34, Height = 34, Fill = platform == "qq" ? QqAvatarBrush : WeChatAvatarBrush });
            string label = realName.Length > 0 ? realName : nickname;
            var initial = Text(label.Length > 0 ? label[..1] : "?", 14, true);
            initial.Foreground = Brushes.White;
            initial.TextWrapping = TextWrapping.NoWrap;
            initial.HorizontalAlignment = HorizontalAlignment.Center;
            initial.VerticalAlignment = VerticalAlignment.Center;
            avatarHost.Children.Add(initial);
            var identity = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            identity.Children.Add(Text(Platform(user), 13.5, true));
            var kindLabel = Text(isGroup ? "群聊 / 群组" : "个人会话", 12);
            kindLabel.Opacity = .68;
            identity.Children.Add(kindLabel);
            var platformCell = new StackPanel { Orientation = Orientation.Horizontal };
            platformCell.Children.Add(avatarHost);
            platformCell.Children.Add(identity);
            Place(grid, 0, platformCell);

            // 标识符、昵称、消息数
            var idText = CellText(identifier, 12.5);
            idText.FontFamily = new FontFamily("Cascadia Mono, Consolas");
            idText.Opacity = .78;
            Place(grid, 1, idText);
            Place(grid, 2, CellText(nickname.Length > 0 ? nickname : "-"));

            var countText = Text(count.ToString("N0"), 13);
            countText.HorizontalAlignment = HorizontalAlignment.Right;
            countText.TextWrapping = TextWrapping.NoWrap;
            Place(grid, 3, countText);

            // 真实姓名（行内自动保存）与状态
            var input = Named(new TextBox
            {
                Text = realName, MinHeight = 32, VerticalContentAlignment = VerticalAlignment.Center,
                Padding = new Thickness(8, 3, 8, 3)
            }, $"真实姓名 {nickname} {identifier}");
            var status = Text("自动保存", 12);
            status.Opacity = .66;
            status.TextWrapping = TextWrapping.NoWrap;
            Place(grid, 4, input);
            Place(grid, 5, status);

            var state = new UserRowState
            {
                Id = id, User = user, Original = realName, Input = input, Status = status,
                Timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(750) }
            };
            state.Timer.Tick += async (_, _) =>
            {
                state.Timer.Stop();
                await SaveRealName(state, true);
            };
            input.TextChanged += (_, _) => OnNameChanged(state);

            RequestAvatar(id, avatarHost);
            return line;
        }

        void Rebuild()
        {
            rows.Children.Clear();
            rows.Children.Add(Header());
            string query = search.Text.Trim();
            bool activeOnly = onlyActive.IsChecked == true;
            bool groups = showGroups.IsChecked == true;
            var filtered = users.Where(u =>
                (!activeOnly || N(u, "message_count") >= 200) &&
                (groups || u["is_group_chat"]?.GetValue<bool>() != true) &&
                (query.Length == 0 ||
                 $"{S(u, "real_name")} {S(u, "nickname")} {S(u, "identifier")}".Contains(query, StringComparison.OrdinalIgnoreCase)))
                .ToList();
            summary.Text = $"当前显示 {filtered.Count:N0} / {users.Count:N0} 个用户（群聊与实名会自动汇总到 JSON 导出）";
            if (filtered.Count == 0)
            {
                var empty = Hint("当前筛选条件下没有匹配的用户，试试调整上方的筛选开关或搜索词。");
                empty.HorizontalAlignment = HorizontalAlignment.Center;
                empty.Margin = new Thickness(0, 28, 0, 28);
                rows.Children.Add(empty);
                return;
            }
            foreach (var user in filtered) rows.Children.Add(BuildRow(user));
        }

        var remark = Field("QQ 备注");
        var parsedStatus = Hint("解析只提供建议，不会修改联系人。");
        var parsed = Named(new TextBox
        {
            IsReadOnly = true, Background = Brushes.Transparent, BorderThickness = new Thickness(0),
            Padding = new Thickness(0, 4, 0, 4), FontSize = 15, FontWeight = FontWeights.SemiBold
        }, "实名");

        Add(
            Card(Text("用户实名配置", 17, true),
                summary,
                Row(onlyActive, showGroups),
                Hint("搜索姓名、昵称或标识符"),
                search,
                table),
            Card(Text("QQ 备注名解析工具", 17, true),
                Hint("输入 QQ 备注名（如“班级-张三-广东”或“张三123456”）。"),
                remark,
                Row(ActionButton("解析备注", async () =>
                {
                    var record = (await api.Call("parse/qq-remark", new { remark = remark.Text.Trim() }))["result"]!;
                    var value = S(record, "real_name");
                    parsed.Text = value;
                    parsedStatus.Text = value == "" ? "暂未识别出姓名。" : "解析出的姓名";
                })),
                parsedStatus,
                parsed));

        search.TextChanged += (_, _) => Rebuild();
        onlyActive.Click += (_, _) => Rebuild();
        showGroups.Click += (_, _) => Rebuild();
        Rebuild();
    }
}
