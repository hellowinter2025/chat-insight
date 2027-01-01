using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media.Imaging;
using Microsoft.Web.WebView2.Core;
using Microsoft.Win32;

namespace ChatInsight;

public partial class MainWindow
{
    string reportId = "";

    static string? Argument(string key)
    {
        var args = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(args, key);
        return i > 0 && i+1 < args.Length ? args[i+1] : null;
    }

    async Task RunRenderer(string rid)
    {
        var result = Argument("--result");
        if (result == null || File.Exists(result)) { Environment.ExitCode = 1; return; }
        object response;
        try
        {
            await api.Start(database);
            await api.Call($"reports/{Guid.Parse(rid)}");
            await OpenReport(rid);
            if (Argument("--pdf") is string pdf)
            {
                await SavePdf(pdf, false);
                response = new { report_id = rid, file = pdf };
            }
            else
            {
                var catalog = await Catalog();
                var group = catalog["group"]!.GetValue<bool>();
                var mode = group ? "pages" : "nine";
                var opt = new StyleOptions(mode, "editorial", group ? "jpg" : "png", "1:1", 2, Argument("--privacy") ?? "mask");
                var files = await SavePictures(Argument("--images")!, Pictures(catalog,mode), opt, false);
                response = new { report_id = rid, files, count = files.Length };
            }
        }
        catch (Exception ex) { response = new { error = ex.Message }; Environment.ExitCode = 1; }
        try
        {
            await using var stream = new FileStream(result,FileMode.CreateNew,FileAccess.Write);
            await JsonSerializer.SerializeAsync(stream,response);
        }
        catch (IOException) { Environment.ExitCode = 1; }
    }
    static void OpenFolder(string path)
    {
        if (!Directory.Exists(path)) throw new DirectoryNotFoundException(path);
        Process.Start(new ProcessStartInfo(Path.GetFullPath(path)) { UseShellExecute = true });
    }

    Window Popup(string caption, FrameworkElement body, double width = 760, double height = 600)
    {
        body.Margin = new Thickness(20);
        var surface = new Border { Child = new ScrollViewer { Content = body, VerticalScrollBarVisibility = ScrollBarVisibility.Auto } };
        surface.SetResourceReference(Border.BackgroundProperty, "SolidBackgroundFillColorBaseBrush");
        return new Window {
            Owner = this, Title = caption, Icon = Icon, FontFamily = FontFamily, FontSize = 14,
            Width = Math.Min(SystemParameters.WorkArea.Width, width), Height = Math.Min(SystemParameters.WorkArea.Height, height),
            MinWidth = 550, MinHeight = 310, WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Content = surface
        };
    }

    static Button LocalButton(string text, Action onClick, bool primary = false)
    {
        var b = new Button { Content = text, MinHeight = 34, Padding = new Thickness(14, 5, 14, 5) };
        if (primary) b.SetResourceReference(StyleProperty, "AccentButtonStyle");
        b.Click += (_, _) => onClick();
        return b;
    }

    void ReportInteraction(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (closed || busy || Viewer.Visibility != Visibility.Visible ||
            e.Source != $"{api.Address}report-view/{reportId}?embedded=1") return;
        string message = e.WebMessageAsJson;
        // Leave the WebView2 callback before starting any modal WPF message loop.
        Dispatcher.InvokeAsync(() => Execute(async () =>
        {
            if (message.Length > 65536 || JsonNode.Parse(message) is not JsonObject obj) return;
            if (S(obj,"kind") == "day" && obj["item"] is JsonNode item)
            {
                var best = obj["best"];
                var count = N(item,"count");
                var share = count / Math.Max(1.0,N(obj,"total"));
                Popup("当日统计", Stack(Text(S(obj,"date"), 23, true),
                    Hint($"当日 {count:N0} 条，占报告消息的 {share:P1}"),
                    Text($"微信 {N(item,"wechat"):N0} 条　QQ {N(item,"qq"):N0} 条　字数 {N(item,"words"):N0}"),
                    Hint(best == null ? "当天没有可统计的私聊。" : $"最常联系　{best["friend_name"]}　{best["count"]} 条")), 570, 320).ShowDialog();
            }
            if (S(obj,"kind") != "word") return;
            var word = S(obj,"word");
            var group = S(obj,"group");
            var results = Stack();
            var label = Hint("按原文查找，出现次数可能与分词统计不同。");
            int page = 0;
            var prev = new Button { Content = "上一页" };
            var next = new Button { Content = "下一页" };
            async Task Load(int offset)
            {
                prev.IsEnabled = next.IsEnabled = false;
                try
                {
                    var data = await api.Call($"reports/{reportId}/word-sentences?word={Uri.EscapeDataString(word)}&group={Uri.EscapeDataString(group)}&limit=25&offset={offset * 25}");
                    page = offset;
                    label.Text = $"共 {N(data,"total"):N0} 条　·　第 {page+1} 页　·　按原文查找，与分词统计可能不同";
                    results.Children.Clear();
                    foreach (var line in Items(data["sentences"]!))
                        results.Children.Add(Card(Hint($"{line["timestamp"]}　{line["chat_name"]}　·　{line["sender_name"]}"), Text(S(line,"message"))));
                    next.IsEnabled = data["has_more"]?.GetValue<bool>() == true;
                }
                catch (Exception ex) { label.Text = ex.Message; next.IsEnabled = true; }
                prev.IsEnabled = page > 0;
            }
            prev.Click += async (_, _) => await Load(page-1);
            next.Click += async (_, _) => await Load(page+1);
            await Load(0);
            Popup("词云原句", Stack(Text(word,22,true), Row(prev,next,label), results)).ShowDialog();
        }));
    }

    async Task Ready()
    {
        var id = JsonSerializer.Serialize(reportId);
        for (int n = 0; n < 400; n++)
        {
            if (await Viewer.ExecuteScriptAsync($"!!(window.REPORT_ID==={id} && window.desktopRender && document.querySelector('.report-rendered canvas'))") == "true")
            {
                await Viewer.ExecuteScriptAsync("if(!desktopRender.ready) desktopRender.prepare()");
                for (int i = 0; i < 300; i++)
                {
                    if (await Viewer.ExecuteScriptAsync("!!desktopRender.ready") == "true") return;
                    await Task.Delay(100);
                }
                break;
            }
            await Task.Delay(100);
        }
        throw new IOException("报告图表加载超时，请重试。");
    }

    async Task SavePdf(string path, bool overwrite = true)
    {
        await Ready();
        var settings = Viewer.CoreWebView2.Environment.CreatePrintSettings();
        settings.ShouldPrintBackgrounds = true;
        settings.ShouldPrintHeaderAndFooter = false;
        settings.PageWidth = 210 / 25.4;
        settings.PageHeight = 297 / 25.4;
        string temp = Path.Combine(Path.GetDirectoryName(path)!, $"{Guid.NewGuid():N}.pdf");
        try
        {
            if (!await Viewer.CoreWebView2.PrintToPdfAsync(temp, settings) || new FileInfo(temp).Length < 1000)
                throw new IOException("未生成有效的 PDF。");
            File.Move(temp, path, overwrite);
        }
        finally { File.Delete(temp); }
    }

    record Picture(string Id, string Name, string Kind = "", bool Core = true);
    record StyleOptions(string mode, string theme, string format, string ratio, double scale,
                        string privacy, string nameMode = "nickname", string title = "", string signature = "");

    async Task<JsonNode> Catalog()
    {
        await Ready();
        return JsonNode.Parse(await Viewer.ExecuteScriptAsync("desktopRender.catalog()"))
            ?? throw new IOException("未读取到卡片目录。");
    }

    static Picture[] Pictures(JsonNode catalog, string mode) => mode switch {
        "pages" => new[] {"封面与核心数据", "群友荣耀榜上", "群友荣耀榜下与月度榜单", "聊天节奏与日历", "词云与潜水围观团"}
            .Select((n,i) => new Picture(i.ToString(),n)).ToArray(),
        "poster" => [new("poster","群聊海报")],
        "long" => [new("long","整份报告长图")],
        "sheet" => [new("sheet","九图合一")],
        _ => Items(catalog[mode]!).Select(x => new Picture(S(x,"id"), S(x,"name"), S(x,"kind"), x["isCore"]?.GetValue<bool>() ?? true)).ToArray()
    };

    static BitmapImage Bitmap(byte[] bytes, int width = 0)
    {
        using var stream = new MemoryStream(bytes);
        var bmp = new BitmapImage();
        bmp.BeginInit();
        bmp.CacheOption = BitmapCacheOption.OnLoad;
        bmp.DecodePixelWidth = width;
        bmp.StreamSource = stream;
        bmp.EndInit();
        bmp.Freeze();
        return bmp;
    }

    async Task<byte[]> Render(Picture picture, StyleOptions options, string jobId = "default")
    {
        var payload = JsonSerializer.SerializeToNode(options)!;
        payload["id"] = picture.Id;
        var jid = JsonSerializer.Serialize(jobId);
        if (await Viewer.ExecuteScriptAsync($"desktopRender.start({payload.ToJsonString()}, {jid})") != "true")
            throw new IOException("无法启动图片绘制。");
        try
        {
            for (int i = 0; i < 1200; i++)
            {
                await Task.Delay(80);
                var result = JsonNode.Parse(await Viewer.ExecuteScriptAsync($"desktopRender.status({jid})"))!;
                if (S(result,"state") == "error") throw new IOException(S(result,"error"));
                if (S(result,"state") != "ready") continue;
                var buffer = new StringBuilder();
                for (int offset = 0; offset < N(result,"length"); offset += 524288)
                    buffer.Append(JsonSerializer.Deserialize<string>(await Viewer.ExecuteScriptAsync($"desktopRender.chunk({offset}, {jid})")));
                var bytes = Convert.FromBase64String(buffer.ToString());
                if (bytes.Length < 128 || (options.format == "jpg" ? bytes[0] != 255 : bytes[0] != 137))
                    throw new IOException("未生成有效图片。");
                return bytes;
            }
            throw new IOException("绘制超时，请重试。");
        }
        finally { await Viewer.ExecuteScriptAsync($"desktopRender.drop({jid})"); }
    }

    async Task<string[]> SavePictures(string root, Picture[] pictures, StyleOptions options, bool archive,
        Action<string>? progress = null)
    {
        if (pictures.Length == 0) throw new ArgumentException("请选择要导出的图片。");
        string name = $"聊天报告_{DateTime.Now:yyyyMMdd_HHmmss}_{Guid.NewGuid().ToString("N")[..6]}";
        var target = Path.Combine(root, name);
        var temp = target + ".partial";
        var filenames = new List<string>();
        Directory.CreateDirectory(temp);
        try
        {
            for (int i=0; i<pictures.Length; i++)
            {
                var card = pictures[i];
                progress?.Invoke($"正在生成 {i+1}/{pictures.Length}　{card.Name}");
                var bytes = await Render(card, options);
                var clean = string.Concat(card.Name.Where(c => !Path.GetInvalidFileNameChars().Contains(c)).Take(45)).TrimEnd(' ','.');
                var file = $"{i+1:00}_{clean}.{options.format}";
                filenames.Add(file);
                await File.WriteAllBytesAsync(Path.Combine(temp, file), bytes);
            }
            if (archive)
            {
                await Task.Run(() => ZipFile.CreateFromDirectory(temp, temp + ".zip", CompressionLevel.Fastest, false, Encoding.UTF8));
                File.Move(temp + ".zip", target + ".zip");
                return [target + ".zip"];
            }
            Directory.Move(temp, target);
            return filenames.Select(x => Path.Combine(target,x)).ToArray();
        }
        finally
        {
            // Only remove files created by this export. The user-selected directory is never cleared.
            if (Directory.Exists(temp))
            {
                foreach (var file in filenames) File.Delete(Path.Combine(temp,file));
                Directory.Delete(temp);
            }
            File.Delete(temp + ".zip");
            if (!closed) await Viewer.ExecuteScriptAsync("desktopRender.release()");
        }
    }
}
