using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;

namespace ChatInsight;

public partial class MainWindow
{
    async Task<JsonNode> ReadStats()
    {
        var stats = await api.Call("stats/basic");
        first = DateTime.TryParse(S(stats, "first_date"), out var a) ? a : null;
        last = DateTime.TryParse(S(stats, "last_date"), out var b) ? b : null;
        return stats;
    }

    async Task Overview()
    {
        var stats = await ReadStats();
        if (N(stats, "total_messages") == 0)
        {
            Add(Card(Text("从第一份聊天记录开始", 21, true),
                Hint("选择 QQ Chat Exporter 或 Moect 导出的 JSON 文件夹，也可以连接本机工具同步。"),
                Row(ActionButton("导入聊天记录", () => Navigate(Page.Import), true))),
                Card(Text("导入后可以做什么？", 16, true),
                Hint("查看活跃时段、生成个人或双人报告，也可以选择多个群聊合并统计。报告保存在本机。"),
                Row(ActionButton("查看历史报告", () => Navigate(Page.History)))));
            return;
        }
        Commands.Children.Add(ActionButton("生成报告", () => Navigate(Page.Reports), true));
        var metrics = new UniformGrid { Columns = 3, Margin = new Thickness(0, 0, -12, 0) };
        foreach (var (label, key) in new[] { ("消息总数", "total_messages"), ("会话数", "total_users"), ("活跃天数", "active_days") })
        {
            var box = Card(Hint(label), Text($"{N(stats, key):N0}", 30, true));
            box.Margin = new Thickness(0, 0, 12, 12);
            metrics.Children.Add(box);
        }
        Add(Hint($"全部记录　{Day(first)} 至 {Day(last)}　·　含私聊和群聊"), metrics);
        var hours = Items(await api.Call("stats/hourly-pattern")).ToList();
        var peak = hours.MaxBy(h => N(h, "message_count"))!;
        var maximum = Math.Max(1, N(peak, "message_count"));
        var chart = new UniformGrid { Columns = 24, Margin = new Thickness(0, 12, 0, 0) };
        foreach (var item in hours)
        {
            int count = N(item, "message_count"), hour = N(item, "hour");
            var column = new Border
            {
                Height = Math.Max(2, 116.0 * count / maximum), CornerRadius = new CornerRadius(3, 3, 0, 0),
                VerticalAlignment = VerticalAlignment.Bottom, Opacity = count == maximum ? 1 : count == 0 ? .12 : .56,
                Background = SystemColors.AccentColorBrush, Margin = new Thickness(3, 0, 3, 6)
            };
            var label = Text(hour % 3 == 0 || hour == 23 ? $"{hour:00}" : "", 12);
            label.HorizontalAlignment = HorizontalAlignment.Center;
            var cell = Stack(new Grid { Height = 124, Children = { column } }, label);
            cell.ToolTip = $"{hour:00}:00 – {hour:00}:59　{count:N0} 条";
            chart.Children.Add(Named(cell, cell.ToolTip.ToString()!));
        }
        Add(Card(Text("消息时段", 17, true),
            Hint($"最活跃的是 {N(peak, "hour"):00} 时，共 {maximum:N0} 条消息"), chart));
        var ranking = Stack(Text("最常聊天的会话", 17, true));
        foreach (var item in Items(await api.Call("stats/ranking?limit=5")))
        {
            var line = new DockPanel { Margin = new Thickness(0, 10, 0, 5) };
            var count = Text($"{N(item, "message_count"):N0} 条　·　活跃 {N(item, "active_days")} 天");
            DockPanel.SetDock(count, Dock.Right);
            line.Children.Add(count);
            line.Children.Add(Text($"{N(item, "rank")}　 {S(item, "real_name")}"));
            ranking.Children.Add(line);
        }
        Add(Card(ranking));
        if (first == null || last == null || first > last) return;
        var year = Choice("统计年份", Enumerable.Range(first!.Value.Year, last!.Value.Year - first.Value.Year + 1)
            .Reverse().Select(y => y.ToString()).ToArray());
        var total = Hint("");
        async Task Annual()
        {
            var a = await api.Call($"stats/annual?year={year.SelectedItem}");
            total.Text = $"{N(a, "total_messages"):N0} 条消息　·　{N(a, "active_users")} 个会话　·　活跃 {N(a, "active_days")} 天";
        }
        year.SelectionChanged += async (_, _) => await Execute(Annual);
        Add(Card(Text("年度统计", 17, true), Row(year, total)));
        await Annual();
    }

    record Option(JsonNode Data, string Caption)
    {
        public override string ToString() => Caption;
    }
    static Option[] Options(JsonNode items, Func<JsonNode, string> label) =>
        Items(items).Select(item => new Option(item, label(item))).ToArray();

    static ListBox Selector(string label, bool multiple = false) => Named(new ListBox
    {
        MinHeight = 78, MaxHeight = 210, SelectionMode = multiple ? SelectionMode.Multiple : SelectionMode.Single,
        DisplayMemberPath = "Caption", Margin = new Thickness(0, 4, 0, 6)
    }, label);

    static JsonNode Selected(ListBox list) => (list.SelectedItem as Option)?.Data
        ?? throw new ArgumentException("请先选择一个对象");
    static JsonNode[] SelectedMany(ListBox list) => list.SelectedItems.Cast<Option>().Select(x => x.Data).ToArray();

    async Task Reports()
    {
        await ReadStats();
        if (!last.HasValue)
        {
            Add(Card(Text("还没有可分析的消息", 17, true), Row(ActionButton("导入聊天记录", () => Navigate(Page.Import), true))));
            return;
        }
        var type = Choice("报告类型", ["个人报告", "双人报告", "群聊报告"]);
        var start = Named(new DatePicker { SelectedDate = new DateTime(last.Value.Year, 1, 1), Width = 160 }, "开始日期");
        var end = Named(new DatePicker { SelectedDate = last, Width = 160 }, "结束日期");
        var ai = new CheckBox { Content = "使用外部 AI 点评（会向配置的服务发送分析数据）", Margin = new Thickness(0, 8, 0, 10) };
        var limit = Named(new TextBox { Text = "20", MinHeight = 34, Width = 96, VerticalContentAlignment = VerticalAlignment.Center }, "排行人数");
        limit.PreviewTextInput += (_, e) =>
        {
            foreach (char c in e.Text) if (!char.IsDigit(c)) { e.Handled = true; return; }
        };
        var ranking = Row(Text("排行人数"), limit, Hint("默认 20，可输入 5–100 的整数（群聊 5–50）"));
        var targets = Selector("报告对象");
        var filter = Field("搜索名称或账号");
        var count = Hint("");
        var selectArea = Stack(Text("搜索名称或账号"), filter, targets, count);
        var explain = Hint("");
        var create = ActionButton("生成并查看", Generate, true, "正在生成报告…");
        var full = ActionButton("全部日期", () =>
        {
            start.SelectedDate = first;
            end.SelectedDate = last;
            return Task.CompletedTask;
        });
        Add(Card(Text("分析范围", 17, true), Row(type), explain,
                 Row(Stack(Hint("开始日期"), start), Stack(Hint("结束日期（含当天）"), end), full),
                 Hint($"本地记录覆盖 {Day(first)} 至 {Day(last)}"), selectArea),
            Card(Text("报告选项", 17, true), ranking, ai, Row(create)));
        async Task ChangeKind()
        {
            var kind = type.SelectedIndex;
            bool group = kind == 2;
            selectArea.Visibility = kind == 0 ? Visibility.Collapsed : Visibility.Visible;
            ranking.Visibility = kind == 1 ? Visibility.Collapsed : Visibility.Visible;
            ai.Visibility = group ? Visibility.Collapsed : Visibility.Visible;
            if (group) ai.IsChecked = false;
            ai.Content = kind == 1 ? "使用外部 AI 点评（会发送私聊文本样本）" : "使用外部 AI 点评（只发送统计摘要）";
            if (group && int.TryParse(limit.Text.Trim(), out var current) && current > 50) limit.Text = "50";
            explain.Text = kind switch {
                0 => "统计全部私聊、你发出的群消息，以及 80 人以内群聊中其他人的消息。",
                1 => "选择一位联系人，仅分析你们之间的私聊。",
                _ => "单击选择或取消群聊。选择同平台的 2–20 个群会合并统计，同一成员只计一次。"
            };
            filter.Clear();
            targets.ItemsSource = null;
            targets.SelectionMode = group ? SelectionMode.Multiple : SelectionMode.Single;
            create.IsEnabled = kind == 0;
            if (kind == 0) return;
            var choices = await api.Call((group ? "group" : "duo") + "/candidates");
            targets.ItemsSource = Options(choices["candidates"]!,
                x => $"{S(x, "name")}　·　{Platform(x)}　{S(x, "identifier")}　·　共 {N(x, "message_count"):N0} 条");
            count.Text = targets.Items.Count == 0 ? "找不到可用会话，请先导入记录。" : "尚未选择";
        }
        type.SelectionChanged += async (_, _) => await Execute(ChangeKind);
        filter.TextChanged += (_, _) =>
        {
            // Keep already selected groups visible across searches.
            var selected = targets.SelectedItems.Cast<Option>().ToHashSet();
            targets.Items.Filter = item => (type.SelectedIndex == 2 && selected.Contains((Option)item)) ||
                ((Option)item).Caption.Contains(filter.Text.Trim(), StringComparison.OrdinalIgnoreCase);
        };
        targets.SelectionChanged += (_, _) =>
        {
            count.Text = $"已选择 {targets.SelectedItems.Count} 项";
            create.IsEnabled = targets.SelectedItems.Count is > 0 and <= 20;
        };
        await ChangeKind();

        async Task Generate()
        {
            if (start.SelectedDate == null || end.SelectedDate == null || start.SelectedDate > end.SelectedDate)
                throw new ArgumentException("请检查日期范围，开始日期不能晚于结束日期。");
            if (!int.TryParse(limit.Text.Trim(), out var rankingLimit))
                throw new ArgumentException("排行人数请输入整数，例如 20。");
            bool groupReport = type.SelectedIndex == 2;
            if (rankingLimit < 5 || rankingLimit > (groupReport ? 50 : 100))
                throw new ArgumentException(groupReport ? "群聊报告的排行人数需在 5–50 之间。" : "排行人数需在 5–100 之间。");
            var payload = new Dictionary<string, object> {
                ["start_date"] = Day(start.SelectedDate), ["end_date"] = Day(end.SelectedDate),
                ["ranking_limit"] = rankingLimit, ["enable_ai"] = ai.IsChecked == true
            };
            string id;
            if (type.SelectedIndex == 0)
            {
                var queued = await api.Call("reports/generate", payload);
                id = S(await api.Wait("reports", queued, ShowProgress), "result");
            }
            else
            {
                bool group = type.SelectedIndex == 2;
                if (group)
                {
                    var chosen = SelectedMany(targets);
                    if (chosen.Select(Platform).Distinct().Count() > 1) throw new ArgumentException("请仅选择同一平台的群。");
                    payload["group_user_ids"] = chosen.Select(x => N(x, "user_id")).ToArray();
                }
                else payload["contact_id"] = N(Selected(targets), "user_id");
                id = S(await api.Call((group ? "group" : "duo") + "/report", payload), "report_id");
            }
            historyPage = 0;
            await OpenReport(id);
        }
    }

    async Task History()
    {
        const int size = 12;
        string[] kinds = ["", "personal", "duo", "group"];
        var type = Choice("筛选报告", ["全部报告", "个人报告", "双人报告", "群聊报告"], Array.IndexOf(kinds, historyKind));
        type.SelectionChanged += async (_, _) => await Execute(async () =>
        {
            historyKind = kinds[type.SelectedIndex];
            historyPage = 0;
            await Navigate(Page.History);
        });
        Commands.Children.Insert(0, type);
        var rows = Items(await api.Call($"reports/list?limit={size+1}&offset={historyPage*size}" +
            (historyKind == "" ? "" : $"&type={historyKind}"))).ToArray();
        foreach (var item in rows.Take(size))
        {
            var line = new DockPanel();
            var view = ActionButton("查看报告", () => OpenReport(S(item, "id")));
            DockPanel.SetDock(view, Dock.Right);
            line.Children.Add(view);
            line.Children.Add(Stack(Text(Subject(item), 16, true),
                Hint($"{S(item, "start_date")} 至 {S(item, "end_date")}　·　生成于 {S(item, "generated_at").Replace('T', ' ').Split('.')[0]}")));
            Add(Card(line));
        }
        if (rows.Length == 0) Add(Card(Text("还没有此类报告"), Row(ActionButton("生成报告", () => Navigate(Page.Reports), true))));
        if (historyPage > 0 || rows.Length > size)
            Add(Pagination(historyPage, rows.Length > size, async n => { historyPage = n; await Navigate(Page.History); }));
    }

    WrapPanel Pagination(int page, bool more, Func<int, Task> jump)
    {
        var prev = ActionButton("上一页", () => jump(page - 1));
        var next = ActionButton("下一页", () => jump(page + 1));
        prev.IsEnabled = page > 0;
        next.IsEnabled = more;
        return Row(prev, Text($"第 {page + 1} 页"), next);
    }
}
