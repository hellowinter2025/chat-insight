using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Win32;

namespace ChatInsight;

public partial class MainWindow
{
    async Task ImageOptions()
    {
        const double PreviewScale = 0.5;
        var catalog = await Catalog();
        bool group = catalog["group"]!.GetValue<bool>();
        string[] modes = group ? ["pages","poster","blocks","long"] : ["nine","full","sheet","blocks","long"];
        var mode = Choice("图片类型", group ? ["群年报五图","群聊海报","报告区块","整页长图"] :
            ["核心九图","全部维度","九图合一","报告区块","整页长图"]);
        string Mode() => modes[mode.SelectedIndex];
        var styles = Items(catalog["themes"]!).ToArray();
        var theme = Choice("图片主题", styles.Select(x => S(x,"name")).ToArray());
        var ratio = Choice("卡片比例", ["方图 1:1","竖图 3:4"]);
        var format = Choice("图片格式", ["PNG 无损","JPG 轻量"], group ? 1 : 0);
        var scale = Choice("清晰度", ["标准 1×","精细 1.5×","高清 2×"], group ? 0 : 2);
        var privacy = Choice("隐私", ["隐藏昵称与头像","首字头像","显示真实头像"]);
        var names = Choice("名称", ["原昵称","备注或实名"]);
        var title = Field("自定义标题");
        title.MaxLength = 30;
        var signature = Field("落款");
        signature.MaxLength = 24;
        var warning = Hint("");
        var items = Selector("图片清单", true);
        items.DisplayMemberPath = "Name";
        items.MaxHeight = 250;
        items.MinHeight = 220;
        var count = Hint("");
        var preview = new Image { Height = 300, Stretch = Stretch.Uniform, HorizontalAlignment = HorizontalAlignment.Center };
        var caption = Hint("正在生成预览…");
        var status = Hint("");
        var path = Field("图片保存目录",Path.Combine(api.DataFolder,"导出图片"));
        var settings = Stack(Hint("图片主题和隐私"), Row(theme, privacy), Row(ratio, names), Hint("封面标题（可选）"), title, Hint("落款（可选）"), signature);
        var click = LocalButton("浏览…", () =>
        {
            var picker = new OpenFolderDialog { Title = "选择图片保存位置" };
            if (picker.ShowDialog() == true) path.Text = picker.FolderName;
        });
        var pick = new DockPanel(); DockPanel.SetDock(click,Dock.Right);
        pick.Children.Add(click);
        pick.Children.Add(path);
        StyleOptions SettingsForImage() => new(Mode(), S(styles[theme.SelectedIndex],"key"),
            format.SelectedIndex == 1 ? "jpg" : "png", ratio.SelectedIndex == 0 ? "1:1" : "3:4",
            new[] {1.0,1.5,2.0}[scale.SelectedIndex], new[] {"mask","initial","real"}[privacy.SelectedIndex],
            names.SelectedIndex == 0 ? "nickname" : "real_name",title.Text,signature.Text);
        Picture? current = null;
        static string PreviewKey(Picture p, StyleOptions o) =>
            $"{p.Id}|{p.Kind}|{o.mode}|{o.theme}|{o.ratio}|{o.privacy}|{o.nameMode}|{o.title}|{o.signature}|{o.scale:0.##}";
        var renderGate = new SemaphoreSlim(1, 1);
        bool dialogOpen = false, processing = false;
        int previewSeq = 0;
        bool previewRunning = false, previewQueued = false;
        string previewDoneKey = "";
        void ShowPlaceholder()
        {
            preview.Source = null;
            previewDoneKey = "";
            caption.Text = "正在生成预览…";
        }
        async void SchedulePreview(int delay = 260)
        {
            if (!dialogOpen || processing) return;
            int seq = ++previewSeq;
            if (delay > 0) await Task.Delay(delay);
            if (seq != previewSeq || !dialogOpen || processing) return;
            await RefreshPreview(seq);
        }
        async Task RefreshPreview(int seq)
        {
            var pic = current;
            if (pic == null) return;
            var full = SettingsForImage();
            var key = PreviewKey(pic, full);
            if (key == previewDoneKey && preview.Source != null) return;
            if (previewRunning) { previewQueued = true; return; }
            previewRunning = true;
            previewQueued = false;
            try
            {
                await renderGate.WaitAsync();
                try
                {
                    if (seq != previewSeq || !dialogOpen || processing) { previewQueued = true; return; }
                    caption.Text = $"{pic.Name}　正在更新预览…";
                    // 预览统一用 0.5× PNG 绘制，尺寸换算回选定清晰度显示，切换设置时几乎即时。
                    var bytes = await Render(pic, full with { format = "png", scale = PreviewScale });
                    if (!dialogOpen) return;
                    var image = Bitmap(bytes);
                    preview.Source = image;
                    double factor = full.scale / PreviewScale;
                    caption.Text = $"{pic.Name}　预览 {image.PixelWidth} × {image.PixelHeight}　导出约 {Math.Round(image.PixelWidth * factor):0} × {Math.Round(image.PixelHeight * factor):0}";
                    previewDoneKey = key;
                }
                finally { renderGate.Release(); }
            }
            catch (Exception ex)
            {
                if (dialogOpen) caption.Text = "预览失败：" + ex.Message;
            }
            finally
            {
                previewRunning = false;
                if (previewQueued && dialogOpen && !processing) { previewQueued = false; SchedulePreview(0); }
            }
        }
        items.PreviewMouseDown += (_, e) =>
        {
            if (e.OriginalSource is DependencyObject src && ItemsControl.ContainerFromElement(items,src) is ListBoxItem row && row.DataContext is Picture p)
            {
                current = p;
                SchedulePreview();
            }
        };
        items.SelectionChanged += (_, e) => {
            if (e.AddedItems.Count > 0) current = (Picture)e.AddedItems[e.AddedItems.Count-1]!;
            if (items.SelectedItems.Count == 0) current = null;
            count.Text = $"选中 {items.SelectedItems.Count}/{items.Items.Count}";
            SchedulePreview();
        };
        void SelectWhere(Func<Picture,bool> test)
        {
            items.UnselectAll();
            foreach (Picture p in items.Items) if (test(p)) items.SelectedItems.Add(p);
        }
        var water = LocalButton("水群专题", () => {
            mode.SelectedIndex = 1;
            SelectWhere(x => x.Id is "groupWater" or "groupLurk");
        });
        water.Visibility = group || !Pictures(catalog,"full").Any(x => x.Id == "groupWater") ? Visibility.Collapsed : Visibility.Visible;
        var sections = Row(LocalButton("主区块", () => SelectWhere(x => x.Kind != "sub")),
            LocalButton("仅子卡", () => SelectWhere(x => x.Kind == "sub")));
        void Change()
        {
            current = null;
            ShowPlaceholder();
            var list = Pictures(catalog, Mode());
            items.ItemsSource = list;
            SelectWhere(x => x.Kind != "sub");
            current = list.FirstOrDefault();
            var raw = Mode() is "blocks" or "long";
            settings.Visibility = raw ? Visibility.Collapsed : Visibility.Visible;
            scale.Visibility = Mode() is "sheet" or "pages" or "poster" ? Visibility.Collapsed : Visibility.Visible;
            sections.Visibility = Mode() == "blocks" ? Visibility.Visible : Visibility.Collapsed;
            ratio.Visibility = Mode() is "nine" or "full" ? Visibility.Visible : Visibility.Collapsed;
            names.Visibility = group ? Visibility.Collapsed : Visibility.Visible;
            if (group) foreach (UIElement element in settings.Children.Cast<UIElement>().Skip(2)) element.Visibility = Visibility.Collapsed;
            warning.Text = raw ? "按报告原样截图，含真实身份和原文。超长页面会自动缩小。"
                : "隐藏昵称后仍可能含有群名、关键词和原文。分享前请检查预览。";
            SchedulePreview(0);
        }
        mode.SelectionChanged += (_, _) => Change();
        foreach (var combo in new[] { theme, privacy, names, ratio, format, scale })
            combo.SelectionChanged += (_, _) => SchedulePreview();
        title.TextChanged += (_, _) => SchedulePreview();
        signature.TextChanged += (_, _) => SchedulePreview();
        Change();
        var body = Stack();
        var window = Popup("导出报告图片", body, 1120, 830);
        window.Loaded += (_, _) => { dialogOpen = true; SchedulePreview(0); };
        window.Closing += (_, e) => { e.Cancel = processing; if (!e.Cancel) dialogOpen = false; };
        async Task Run(Func<Task> action)
        {
            if (processing) return;
            processing = true;
            previewSeq++;
            previewQueued = false;
            body.IsEnabled = false;
            status.Text = "正在生成图片…";
            try
            {
                await renderGate.WaitAsync();
                try { await action(); }
                finally { renderGate.Release(); }
            }
            catch (Exception ex) { status.Text = ex.Message; }
            finally
            {
                body.IsEnabled = true;
                processing = false;
                SchedulePreview(0);
            }
        }
        async Task CopyCurrent()
        {
            var pic = current ?? throw new ArgumentException("请先选择一张图片。");
            var options = SettingsForImage();
            var data = await Render(pic, options);
            var image = Bitmap(data);
            preview.Source = image;
            Clipboard.SetImage(image);
            caption.Text = $"{pic.Name}　{image.PixelWidth} × {image.PixelHeight}　已复制导出尺寸图片";
            previewDoneKey = PreviewKey(pic, options);
            status.Text = "已复制到剪贴板。";
        }
        preview.MouseLeftButtonUp += (_, _) => {
            if (preview.Source == null) return;
            var zoom = Popup(caption.Text, new Image { Source = preview.Source, Stretch = Stretch.Uniform }, 940,800);
            zoom.Owner = window;
            zoom.ShowDialog();
        };
        string? saved = null;
        var open = LocalButton("打开目录", () => { if (saved != null && Directory.Exists(saved)) OpenFolder(saved); });
        open.IsEnabled = false;
        async Task Save(bool zip)
        {
            if (!Path.IsPathFullyQualified(path.Text.Trim())) throw new ArgumentException("请选择完整的保存路径。");
            var selected = items.Items.Cast<Picture>().Where(x => items.SelectedItems.Contains(x)).ToArray();
            var files = await SavePictures(path.Text.Trim(), selected, SettingsForImage(), zip, x => status.Text = x);
            saved = Path.GetDirectoryName(files[0]);
            open.IsEnabled = true;
            status.Text = zip ? "已打包至 " + files[0] : $"已保存 {files.Length} 张图片至 {saved}";
        }
        var left = Stack(Text("图片设置",18,true), Row(mode,format),Row(scale),settings,warning,
            Text("保存目录",15,true),pick);
        var listCol = Stack(sections, items);
        var previewCol = Stack(Text("实时预览",15,true), caption, preview,
            Row(LocalButton("复制当前项", () => _ = Run(CopyCurrent))));
        var content = new Grid();
        content.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(250) });
        content.ColumnDefinitions.Add(new ColumnDefinition());
        previewCol.Margin = new Thickness(16, 0, 0, 0);
        Grid.SetColumn(previewCol, 1);
        content.Children.Add(listCol);
        content.Children.Add(previewCol);
        var right = Stack(Text("导出内容",18,true),
            Row(LocalButton("全选", items.SelectAll),LocalButton("清空", items.UnselectAll),water,count),
            content);
        var grid = new Grid();
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(400) });
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        left.Margin = new(0,0,24,0);
        Grid.SetColumn(right,1);
        grid.Children.Add(left);
        grid.Children.Add(right);
        body.Children.Add(Row(LocalButton("保存所选图片", () => _ = Run(() => Save(false)),true),
            LocalButton("打包 ZIP", () => _ = Run(() => Save(true))), open));
        body.Children.Add(status);
        body.Children.Add(grid);
        window.ShowDialog();
        if (!closed) await Viewer.ExecuteScriptAsync("desktopRender.release()");
    }
}
