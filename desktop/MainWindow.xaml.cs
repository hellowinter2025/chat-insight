using System.IO;
using System.Net.Http;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using Microsoft.Web.WebView2.Core;
using Microsoft.Win32;

namespace ChatInsight;

public partial class MainWindow : Window
{
    enum Page { Home, Import, Reports, History, Export, People, Data, Logs, Settings }
    record Destination(string Name, string Icon)
    {
        public override string ToString() => Name;
    }
    static readonly Destination[] Pages = [
        new("聊天概览", "\uE80F"), new("导入与同步", "\uE896"), new("生成报告", "\uE9F9"),
        new("历史报告", "\uE81C"), new("导出聊天记录", "\uEDE1"), new("联系人", "\uE716"),
        new("数据库", "\uE8F1"), new("运行日志", "\uE9D5"), new("设置", "\uE713")
    ];
    readonly Backend api = new();
    bool busy, navigating, closed;
    DateTime? first, last;
    int historyPage, dataPage;
    string dataTable = "chat_messages", dataSearch = "", historyKind = "";
    string? database;
    CancellationTokenSource pageCancel = new();

    public MainWindow()
    {
        InitializeComponent();
        Navigation.ItemsSource = Pages;
        var args = Environment.GetCommandLineArgs();
        if (Argument("--render") != null)
        {
            ShowInTaskbar = false;
            WindowStartupLocation = WindowStartupLocation.Manual;
            Left = -20000;
            Width = 1420;
            Height = 950;
        }
        if (Array.IndexOf(args, "--db") is int i && i >= 0 && i + 1 < args.Length)
            database = args[i + 1];
    }

    async void OnLoaded(object sender, RoutedEventArgs e)
    {
        if (Argument("--render") is string rid)
        {
            await RunRenderer(rid);
            Close();
            return;
        }
        await Execute(async () =>
        {
            await api.Start(database);
            await Navigate(Page.Home);
        }, "正在打开本地数据库…");
        CheckWindow();
    }

    partial void CheckWindow();

    void OnClosed(object? sender, EventArgs e)
    {
        closed = true;
        logTimer.Stop();
        pageCancel.Cancel();
        pageCancel.Dispose();
        Viewer.Dispose();
        api.Dispose();
    }

    void OnResize(object sender, SizeChangedEventArgs e)
    {
        if (Navigation == null) return;
        Navigation.Tag = ActualWidth < 1008 ? "compact" : "full";
        Sidebar.Width = new GridLength(ActualWidth < 1008 ? 74 : 208);
    }

    async void OnNavigate(object sender, SelectionChangedEventArgs e)
    {
        if (!navigating && Navigation.SelectedIndex >= 0)
            await Execute(() => Navigate((Page)Navigation.SelectedIndex));
    }

    async Task Execute(Func<Task> work, string message = "正在读取…")
    {
        if (busy || closed) return;
        busy = true;
        Navigation.IsEnabled = Body.IsEnabled = Commands.IsEnabled = false;
        ShowProgress(message, 0);
        try
        {
            await work();
            if (Progress.Visibility == Visibility.Visible) Status("数据保存在本机");
        }
        catch (Exception ex)
        {
            if (!closed) Status("操作未完成　" + ex.Message);
        }
        finally
        {
            busy = false;
            Navigation.IsEnabled = Body.IsEnabled = Commands.IsEnabled = true;
        }
    }

    void Status(string text)
    {
        Feedback.Text = text;
        Progress.Visibility = Visibility.Hidden;
    }

    void ShowProgress(string text, int percent)
    {
        Feedback.Text = text;
        Progress.Visibility = Visibility.Visible;
        Progress.IsIndeterminate = percent <= 0;
        Progress.Value = Math.Clamp(percent, 0, 100);
    }

    async Task Navigate(Page page)
    {
        logTimer.Stop();
        pageCancel.Cancel();
        pageCancel.Dispose();
        pageCancel = new CancellationTokenSource();
        navigating = true;
        Navigation.SelectedIndex = (int)page;
        navigating = false;
        Viewer.Visibility = Visibility.Collapsed;
        Scroller.Visibility = Visibility.Visible;
        Scroller.ScrollToTop();
        Body.Children.Clear();
        Heading.Text = Pages[(int)page].Name;
        Commands.Children.Clear();
        Commands.Children.Add(ActionButton("刷新", () => Navigate(page)));
        switch (page)
        {
            case Page.Home: await Overview(); break;
            case Page.Import: await Import(); break;
            case Page.Reports: await Reports(); break;
            case Page.History: await History(); break;
            case Page.Export: await Export(); break;
            case Page.People: await People(); break;
            case Page.Data: await Database(); break;
            case Page.Logs: await Logs(); break;
            case Page.Settings: await Settings(); break;
        }
    }

    // Each page uses the same spacing, text hierarchy, and system button styles.
    static T Named<T>(T control, string label) where T : FrameworkElement
    {
        AutomationProperties.SetName(control, label);
        return control;
    }
    static TextBlock Text(string label, double size = 14, bool bold = false) => new()
    {
        Text = label, FontSize = size, TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center,
        FontWeight = bold ? FontWeights.SemiBold : FontWeights.Normal
    };
    static TextBlock Hint(string label)
    {
        var t = Text(label, 13);
        t.Opacity = .76;
        t.Margin = new Thickness(0, 5, 0, 6);
        return t;
    }
    static StackPanel Stack(params UIElement[] elements)
    {
        var panel = new StackPanel();
        foreach (var child in elements) panel.Children.Add(child);
        return panel;
    }
    static WrapPanel Row(params FrameworkElement[] elements)
    {
        var row = new WrapPanel();
        foreach (var element in elements)
        {
            element.Margin = new Thickness(0, 6, 10, 6);
            element.VerticalAlignment = VerticalAlignment.Center;
            row.Children.Add(element);
        }
        return row;
    }
    Border Card(params UIElement[] elements) => new() { Style = (Style)FindResource("PanelCard"), Child = Stack(elements) };
    void Add(params UIElement[] elements)
    {
        foreach (var child in elements) Body.Children.Add(child);
    }
    Button ActionButton(string label, Func<Task> action, bool primary = false, string message = "正在处理…")
    {
        var button = new Button { Content = label, MinHeight = 34, Padding = new Thickness(16, 6, 16, 6),
                                  Margin = new Thickness(8, 0, 0, 0) };
        if (primary) button.SetResourceReference(StyleProperty, "AccentButtonStyle");
        button.Click += async (_, _) => await Execute(action, message);
        return button;
    }
    static TextBox Field(string name, string value = "") => Named(new TextBox
    {
        Text = value, MinHeight = 34, VerticalContentAlignment = VerticalAlignment.Center,
        Margin = new Thickness(0, 5, 0, 8)
    }, name);
    static ComboBox Choice(string label, string[] values, int index = 0) =>
        Named(new ComboBox { ItemsSource = values, SelectedIndex = index, MinWidth = 156, MinHeight = 34 }, label);

    static string S(JsonNode item, string key) => item[key]?.ToString() ?? "";
    static int N(JsonNode item, string key) => item[key]?.GetValue<int>() ?? 0;
    static string Platform(JsonNode item) => S(item, "platform") == "qq" ? "QQ" : "微信";
    static IEnumerable<JsonNode> Items(JsonNode node) => node.AsArray().OfType<JsonNode>();
    static string Day(DateTime? d) => d?.ToString("yyyy-MM-dd") ?? "";
    static string Kind(string kind) => kind switch { "duo" => "双人报告", "group" => "群聊报告", _ => "个人报告" };
    static string Subject(JsonNode item) =>
        $"{Kind(S(item, "report_type"))}　{item["group_name"] ?? item["contact_name"]}".Trim();

    async Task OpenReport(string id)
    {
        if (!Guid.TryParse(id, out _)) throw new ArgumentException("报告编号无效");
        Scroller.Visibility = Visibility.Collapsed;
        Viewer.Visibility = Visibility.Visible;
        try
        {
            if (Viewer.CoreWebView2 == null)
            {
                var profile = Path.Combine(Backend.WorkDir, "WebView2");
                await Viewer.EnsureCoreWebView2Async(await CoreWebView2Environment.CreateAsync(Backend.Browser, profile));
                var core = Viewer.CoreWebView2!;
                bool Local(string url) => Uri.TryCreate(url, UriKind.Absolute, out var uri)
                    && uri.GetLeftPart(UriPartial.Authority) == api.Address.GetLeftPart(UriPartial.Authority);
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.Settings.AreDevToolsEnabled = false;
                core.Settings.AreBrowserAcceleratorKeysEnabled = false;
                core.WebMessageReceived += ReportInteraction;
                await core.AddScriptToExecuteOnDocumentCreatedAsync(
                    "if (!localStorage.getItem('chatAnalyzer.theme')) localStorage.setItem('chatAnalyzer.theme', matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');");
                core.NewWindowRequested += (_, e) => e.Handled = true;
                core.NavigationStarting += (_, e) =>
                {
                    if (!Local(e.Uri) || !new Uri(e.Uri).AbsolutePath.StartsWith("/report-view/")) e.Cancel = true;
                };
                core.AddWebResourceRequestedFilter(api.Address + "*", CoreWebView2WebResourceContext.All);
                core.WebResourceRequested += (_, e) =>
                {
                    if (Local(e.Request.Uri)) e.Request.Headers.SetHeader("X-Chat-Session", api.Token);
                };
                core.NavigationCompleted += (_, e) =>
                {
                    if (!e.IsSuccess) Status("报告加载失败，请返回历史报告重试。");
                };
            }
            reportId = id;
            Viewer.CoreWebView2!.Navigate($"{api.Address}report-view/{id}?embedded=1");
            await Ready();
        }
        catch
        {
            Viewer.Visibility = Visibility.Collapsed;
            Scroller.Visibility = Visibility.Visible;
            throw;
        }
        Heading.Text = "报告预览";
        Commands.Children.Clear();
        Commands.Children.Add(ActionButton("返回", () => Navigate((Page)Navigation.SelectedIndex)));
        Commands.Children.Add(ActionButton("明暗切换", () => Viewer.ExecuteScriptAsync("document.getElementById('rv-theme-btn').click()")));
        Commands.Children.Add(ActionButton("保存 JSON", async () =>
        {
            var dialog = new SaveFileDialog { Filter = "报告 JSON|*.json", FileName = $"报告_{id}.json" };
            if (dialog.ShowDialog(this) != true) return;
            var report = await api.Call($"reports/{id}");
            await File.WriteAllTextAsync(dialog.FileName, report.ToJsonString());
            Status($"已保存至 {dialog.FileName}");
        }));
        Commands.Children.Add(ActionButton("保存 PDF", async () =>
        {
            var dialog = new SaveFileDialog { Filter = "PDF|*.pdf", FileName = $"报告_{id}.pdf" };
            if (dialog.ShowDialog(this) == true)
            {
                await SavePdf(dialog.FileName);
                Status($"已保存至 {dialog.FileName}");
            }
        }));
        Commands.Children.Add(ActionButton("打印", () =>
        {
            Viewer.CoreWebView2.ShowPrintUI(CoreWebView2PrintDialogKind.System);
            return Task.CompletedTask;
        }));
        Commands.Children.Add(ActionButton("导出图片", ImageOptions, true));
        foreach (Button button in Commands.Children)
            button.Padding = new Thickness(11,6,11,6);
        Status("分享前请检查昵称和原句。PDF 和报告 JSON 包含未脱敏数据。");
    }
}
