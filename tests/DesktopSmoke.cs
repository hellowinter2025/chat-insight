// Compiled only with -p:UiSmoke=true. Run against a tests.sample fixture.
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace ChatInsight;

public partial class MainWindow
{
    static IEnumerable<T> Descendants<T>(DependencyObject parent) where T : FrameworkElement
    {
        foreach (var child in LogicalTreeHelper.GetChildren(parent).OfType<DependencyObject>())
        {
            if (child is T t) yield return t;
            foreach (var next in Descendants<T>(child)) yield return next;
        }
    }

    async Task CheckReady()
    {
        for (int i = 0; i < 300 && busy; i++) await Task.Delay(100);
        await Task.Delay(180);
        if (busy || Feedback.Text.StartsWith("操作未完成")) throw new Exception(Feedback.Text);
    }

    static void Screenshot(Window window, string path)
    {
        var bitmap = new RenderTargetBitmap((int)window.ActualWidth, (int)window.ActualHeight, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(window);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using var stream = File.Create(path);
        encoder.Save(stream);
    }

    static T FindByName<T>(DependencyObject root, string name) where T: FrameworkElement =>
        Descendants<T>(root).First(c => AutomationProperties.GetName(c) == name);
    static void Click(DependencyObject root, string text) => Descendants<Button>(root)
        .First(b => b.Content?.ToString() == text).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));

    async Task CheckPopup(string title, string folder)
    {
        for (int i=0; i<120; i++)
        {
            await Task.Delay(100);
            if (OwnedWindows.OfType<Window>().FirstOrDefault(x => x.Title == title) is not Window w) continue;
            try
            {
                if (title == "导出报告图片")
                {
                    if (FindByName<ComboBox>(w,"图片主题").Items.Count < 11) throw new Exception("Missing themes");
                    if (FindByName<ComboBox>(w,"隐私").SelectedItem?.ToString() != "显示真实头像")
                        throw new Exception("Default privacy should be real avatar");
                    if (Descendants<Button>(w).Any(b => b.Content?.ToString() == "预览当前项"))
                        throw new Exception("Manual preview button should be removed");
                    int checks = Descendants<CheckBox>(w).Count(c => Equals(c.Content, "导出"));
                    if (checks < 1) throw new Exception("Expected card checkboxes in grid");
                    // 实时预览无需点击按钮，等待全部卡片缩略图自动绘制完成
                    for (int n=0;n<400 && Descendants<Image>(w).Count(im => im.Source != null) < checks;n++) await Task.Delay(100);
                    int loaded = Descendants<Image>(w).Count(im => im.Source != null);
                    if (loaded < checks) throw new Exception($"Live preview incomplete: {loaded}/{checks}");
                    File.AppendAllText(Path.Combine(folder, "smoke.txt"), $"导出预览 {loaded}/{checks} 张自动完成\n");
                    await Task.Delay(300);
                }
                await Task.Delay(200);
                Screenshot(w, Path.Combine(folder, title + ".png"));
                return;
            }
            finally { w.Close(); }
        }
        throw new Exception("Missing native dialog " + title);
    }

    async partial void CheckWindow()
    {
        if (database == null) return;
        var folder = Path.GetDirectoryName(Path.GetFullPath(database))!;
        if (!File.Exists(Path.Combine(folder, "ids.json"))) return;
        string result = Path.Combine(folder, "smoke.txt");
        try
        {
            File.WriteAllText(result, "Starting\n");
            await CheckReady();
            foreach (Page page in Enum.GetValues<Page>())
            {
                Navigation.SelectedIndex = (int)page;
                await CheckReady();
                if (Body.Children.Count == 0) throw new Exception("Empty page " + page);
                if (page == Page.Import)
                {
                    var sources = FindByName<ComboBox>(Body, "数据来源");
                    sources.SelectedIndex = 1;
                    if (FindByName<ComboBox>(Body, "同步范围").Items.Count != 2) throw new Exception("WeChat scopes");
                    sources.SelectedIndex = 0;
                    if (FindByName<ComboBox>(Body, "同步范围").Items.Count != 4) throw new Exception("QQ scopes");
                }
                if (page == Page.People)
                {
                    FindByName<TextBox>(Body,"QQ 备注").Text="张三2025";
                    Click(Body,"解析备注");
                    await CheckReady();
                    if (FindByName<TextBox>(Body,"实名").Text!="张三") throw new Exception("Failed to parse nickname");
                }
                if (page == Page.Export)
                {
                    FindByName<ComboBox>(Body,"导出范围").SelectedIndex=1;
                    await CheckReady();
                    var destinations = FindByName<ListBox>(Body,"导出对象");
                    if (destinations.Items.Count!=2) throw new Exception("Group choices missing");
                    Click(Body,"全选当前结果");
                    FindByName<TextBox>(Body,"按名称查找").Text="骑行";
                    if (destinations.Items.Count!=1) throw new Exception("Search");
                    FindByName<TextBox>(Body,"按名称查找").Clear();
                    if (destinations.SelectedItems.Count!=2) throw new Exception("Lost selection");
                    FindByName<TextBox>(Body,"保存目录").Text=Path.Combine(folder,"group-json");
                    Click(Body,"导出 JSON");
                    await CheckReady();
                    if (!Feedback.Text.Contains("2 个文件")) throw new Exception(Feedback.Text);
                }
                if (page == Page.Data)
                {
                    FindByName<ComboBox>(Body,"排序方向").SelectedIndex=1;
                    Click(Body,"查询");
                    await CheckReady();
                }
                if (page == Page.Reports)
                {
                    var type = Descendants<ComboBox>(Body).First(c => AutomationProperties.GetName(c) == "报告类型");
                    foreach (int i in new[]{ 1, 2 })
                    {
                        type.SelectedIndex = i;
                        await CheckReady();
                        var list = Descendants<ListBox>(Body).Single();
                        if (list.Items.Count != 2) throw new Exception("Missing report targets");
                        if (i == 2)
                        {
                            list.SelectAll();
                            if (list.SelectedItems.Count != 2) throw new Exception("Multi-select failed");
                            await Task.Delay(350);
                        }
                    }
                }
                Screenshot(this,Path.Combine(folder,page+".png"));
                File.AppendAllText(result, $"{page} OK\n");
                if (page == Page.Home) Width = 930;
            }
            Navigation.SelectedIndex = (int)Page.History;
            await CheckReady();
            var buttons = Descendants<Button>(Body).Where(b => b.Content?.ToString() == "查看报告").ToArray();
            if (buttons.Length != 4) throw new Exception("Unexpected history");
            for (int index = 0; index < buttons.Length; index++)
            {
                var button = Descendants<Button>(Body).Where(b => b.Content?.ToString() == "查看报告").ElementAt(index);
                button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                await CheckReady();
                for (int i = 0; i <= 100; i++)
                {
                    var ready = await Viewer.ExecuteScriptAsync("!!document.querySelector('.report-rendered canvas')");
                    if (ready == "true") break;
                    if (i == 100) throw new Exception("Missing chart " + await Viewer.ExecuteScriptAsync("document.body.innerText.slice(0,200)"));
                    await Task.Delay(100);
                }
                await Task.Delay(500);
                var id = await Viewer.ExecuteScriptAsync("window.REPORT_ID");
                using var output = File.Create(Path.Combine(folder, id.Trim('"') + ".png"));
                await Viewer.CoreWebView2!.CapturePreviewAsync(Microsoft.Web.WebView2.Core.CoreWebView2CapturePreviewImageFormat.Png, output);
                if (await Viewer.ExecuteScriptAsync("!!document.querySelector('#imgExportModal, #imgExportFab')") != "false")
                    throw new Exception("Web export UI was mounted");
                var catalog = await Catalog();
                var dialog = CheckPopup("导出报告图片",folder);
                Click(Commands,"导出图片");
                await dialog;
                await CheckReady();
                var doc = await api.Call("reports/" + reportId);
                var type = S(doc,"report_type");
                if (doc["group_info"]?["is_merged"]?.GetValue<bool>() == true) type = "merged";
                await SavePdf(Path.Combine(folder,type+"-native.pdf"));
                if (type == "personal")
                {
                    var detail = CheckPopup("当日统计",folder);
                    await Viewer.ExecuteScriptAsync("document.querySelector('.calendar-cell.has-data').click()");
                    await detail;
                    await CheckReady();
                }
                var wordWindow = CheckPopup("词云原句",folder);
                await Viewer.ExecuteScriptAsync("document.querySelector('.word-token[data-word]').click()");
                await wordWindow;
                await CheckReady();
                string[] modes = type switch {
                    "personal" => ["nine","full","blocks","long","sheet"],
                    "duo" => ["nine","sheet"],
                    "group" => ["poster","pages"],
                    _ => ["pages"]
                };
                foreach (var mode in modes)
                {
                    var options = new StyleOptions(mode,"editorial","png","1:1",1,"mask");
                    var pics = Pictures(catalog, mode);
                    if (mode == "blocks") pics = pics.Where(x=>x.Kind=="section").Take(2).ToArray();
                    if (mode == "full") options = options with { theme = "midnight", ratio = "3:4", format = "jpg" };
                    var files = await SavePictures(Path.Combine(folder,"output",type,mode),pics,options,mode=="blocks");
                    File.AppendAllText(result,$"{type}/{mode} {files.Length} OK\n");
                }
                File.AppendAllText(result, $"WebView2 {id} OK\n");
                Descendants<Button>(Commands).Single(b => b.Content?.ToString() == "返回").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                await CheckReady();
            }
            File.AppendAllText(result, "PASS\n");
        }
        catch (Exception ex) { File.AppendAllText(result, ex.ToString()); Environment.ExitCode = 1; }
        finally { Close(); }
    }
}
