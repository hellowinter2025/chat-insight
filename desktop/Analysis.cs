using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Text.Json.Nodes;

namespace ChatInsight;

public partial class MainWindow
{
    // Use the system accent for magnitude, and include the count for keyboard and high contrast users.
    static StackPanel Bars(IEnumerable<(string Name, int Total)> values)
    {
        var panel = Stack();
        var rows = values.ToArray();
        double peak = Math.Max(1, rows.Select(v => v.Total).DefaultIfEmpty().Max());
        foreach (var (name, count) in rows)
        {
            var line = new DockPanel { Margin = new Thickness(0, 5, 0, 4) };
            var label = Text(name);
            label.Width = 118;
            label.TextWrapping = TextWrapping.NoWrap;
            label.TextTrimming = TextTrimming.CharacterEllipsis;
            label.ToolTip = name;
            var total = Text($"{count:N0}");
            total.TextAlignment = TextAlignment.Right;
            total.Width = 105;
            DockPanel.SetDock(total, Dock.Right);
            var area = new Grid { Height = 11 };
            area.ColumnDefinitions.Add(new() { Width = new GridLength(count / peak, GridUnitType.Star) });
            area.ColumnDefinitions.Add(new() { Width = new GridLength(1 - count / peak, GridUnitType.Star) });
            area.Children.Add(new Border { Background = SystemColors.AccentColorBrush, CornerRadius = new(3) });
            line.Children.Add(label);
            line.Children.Add(total);
            line.Children.Add(area);
            panel.Children.Add(line);
        }
        return panel;
    }

    static string MessageType(string type) => type switch {
        "text" => "文本", "image" => "图片", "video" => "视频", "voice" or "audio" => "语音", "file" => "文件",
        "link" => "链接", "system" => "系统消息", "face" or "emoji" => "表情", "reply" or "quote" => "引用回复",
        "sticker" => "贴纸", "location" => "位置", "forward" => "转发", "card" => "名片", _ => type
    };

    async Task Analysis()
    {
        if (N(await ReadStats(), "total_messages") == 0)
        {
            Add(Card(Text("还没有消息可供统计。"), Row(ActionButton("导入聊天记录", () => Navigate(Page.Import), true))));
            return;
        }
        var hours = Items(await api.Call("stats/hourly-pattern")).ToList();
        var weekly = Items(await api.Call("stats/weekly-pattern")).ToList();
        var day = weekly.MaxBy(x => N(x, "message_count"))!;
        var hour = hours.MaxBy(x => N(x, "message_count"))!;
        double night = hours.Where(x => N(x, "hour") is 23 or <= 5).Sum(x => (long)N(x, "message_count"));
        double ratio = night / Math.Max(1, hours.Sum(x => (long)N(x, "message_count")));
        Add(Hint("统计全部已导入的消息，包含大群中其他人的发言。深夜指 23:00 至次日 05:59。"),
            Card(Text($"最活跃时段　{N(hour, "hour"):00} 时　　 最活跃日　{S(day, "weekday_name")}　　 深夜占比　{ratio:P1}", 17, true)));
        var graph = Choice("统计维度", ["星期分布", "小时分布", "平台分布", "消息类型", "年度趋势", "会话排行"]);
        var year = Choice("统计年份", Enumerable.Range(first?.Year ?? DateTime.Today.Year,
            Math.Max(1, (last?.Year ?? DateTime.Today.Year) - (first?.Year ?? DateTime.Today.Year) + 1))
            .Reverse().Select(x => x.ToString()).ToArray());
        var max = Choice("会话数", ["10", "20", "50", "100", "500"], 1);
        var display = Stack();
        async Task Draw()
        {
            display.Children.Clear();
            year.Visibility = graph.SelectedIndex == 4 ? Visibility.Visible : Visibility.Collapsed;
            max.Visibility = graph.SelectedIndex == 5 ? Visibility.Visible : Visibility.Collapsed;
            switch (graph.SelectedIndex)
            {
                case 0: display.Children.Add(Bars(weekly.Select(x => (S(x,"weekday_name"), N(x,"message_count"))))); break;
                case 1: display.Children.Add(Bars(hours.Select(x => ($"{N(x, "hour"):00} 时", N(x, "message_count"))))); break;
                case 2: display.Children.Add(Bars(Items(await api.Call("stats/platform-distribution"))
                        .Select(x => (Platform(x), N(x, "count"))))); break;
                case 3: display.Children.Add(Bars(Items(await api.Call("stats/type-distribution"))
                        .Select(x => (MessageType(S(x, "type")), N(x, "count"))))); break;
                case 4:
                    var stats = await api.Call($"stats/annual?year={year.SelectedItem}");
                    var months = Items(stats["monthly_distribution"]!).ToDictionary(x => int.Parse(S(x,"month")), x => N(x,"message_count"));
                    display.Children.Add(Hint($"全年 {N(stats, "total_messages"):N0} 条消息，{N(stats, "active_users")} 个会话，活跃 {N(stats, "active_days")} 天。"));
                    display.Children.Add(Bars(Enumerable.Range(1,12).Select(m => ($"{m} 月", months.GetValueOrDefault(m)))));
                    break;
                case 5:
                    var list = Selector("会话排行");
                    list.MaxHeight = 360;
                    list.ItemsSource = Options(await api.Call($"stats/ranking?limit={max.SelectedItem}"), x =>
                        $"{N(x,"rank"),3}　{S(x,"real_name")}　·　{(S(x,"primary_platform") == "qq" ? "QQ" : "微信")}　{N(x,"message_count"):N0} 条　·　活跃 {N(x,"active_days")} 天，日均 {S(x,"avg_messages_per_day")} 条");
                    display.Children.Add(list);
                    break;
            }
        }
        foreach (var box in new[] { graph, year, max }) box.SelectionChanged += async (_, _) => await Execute(Draw);
        Add(Card(Row(graph, year, max), display));
        await Draw();
        var method = Choice("分词方式", ["Jieba 分词", "简单词频"]);
        var cloud = new WrapPanel();
        async Task Keywords()
        {
            var mode = method.SelectedIndex == 0 ? "jieba" : "simple";
            var words = Items(await api.Call($"stats/keywords?limit=50&method={mode}")).ToArray();
            cloud.Children.Clear();
            if (words.Length == 0) cloud.Children.Add(Hint("没有符合条件的文本。"));
            foreach (var word in words)
            {
                string weight = (word["count"] ?? word["weight"] ?? word["frequency"])?.ToString() ?? "";
                var label = Text($"{S(word,"word")}  {weight}", 14, true);
                cloud.Children.Add(new Border { Padding = new(12, 6, 12, 6), Margin = new(0, 6, 8, 0),
                    Background = SystemColors.AccentColorBrush, CornerRadius = new(6), Child = label });
                label.Foreground = SystemColors.AccentColorBrush.Color is { R: > 160 } or { G: > 146 }
                    ? Brushes.Black : Brushes.White;
            }
            Status($"已显示 {words.Length} 个高频词。");
        }
        Add(Card(Text("高频关键词", 17, true), Hint("只分析最近最多 12 万条纯文本消息。Jieba 最多取约 180 万字符，简单词频约 400 万字符。"),
            Row(method, ActionButton("统计关键词", Keywords, true, "正在统计关键词…")), cloud));
    }
}
