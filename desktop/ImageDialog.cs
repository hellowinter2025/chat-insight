using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

namespace ChatInsight;

public partial class MainWindow
{
    sealed class ExportCardView
    {
        public required Picture Pic;
        public required int Index;
        public required Border Box;
        public required Image Img;
        public required TextBlock Loading;
        public required CheckBox Check;
    }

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
        var privacy = Choice("隐私", ["隐藏昵称与头像","首字头像","显示真实头像"], 2);
        var names = Choice("名称", ["原昵称","备注或实名"]);
        var title = Field("自定义标题");
        title.MaxLength = 30;
        var signature = Field("落款");
        signature.MaxLength = 24;
        var warning = Hint("");
        var status = Hint("");
        var path = Field("图片保存目录",Path.Combine(api.DataFolder,"导出图片"));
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

        // 与网页导出中心一致：标签在上、控件在下，双列排布，圆角面板。
        static TextBlock FieldLabel(string text) => new()
        {
            Text = text, FontSize = 12.5, FontWeight = FontWeights.SemiBold,
            Margin = new Thickness(0, 0, 0, 5), Opacity = .88
        };
        static FrameworkElement Labeled(string label, FrameworkElement control)
        {
            control.Margin = new Thickness(0, 0, 0, 6);
            control.MinWidth = 0;
            return Stack(FieldLabel(label), control);
        }
        static Grid TwoCol(FrameworkElement a, FrameworkElement b)
        {
            var g = new Grid();
            g.ColumnDefinitions.Add(new ColumnDefinition());
            g.ColumnDefinitions.Add(new ColumnDefinition());
            a.Margin = new Thickness(0, 0, 4, 0);
            b.Margin = new Thickness(4, 0, 0, 0);
            Grid.SetColumn(b, 1);
            g.Children.Add(a); g.Children.Add(b);
            g.Margin = new Thickness(0, 0, 0, 4);
            return g;
        }

        var settings = new StackPanel();
        settings.Children.Add(TwoCol(Labeled("图片类型", mode), Labeled("图片格式", format)));
        var scaleCell = Labeled("清晰度", scale);
        var ratioCell = Labeled("卡片比例", ratio);
        settings.Children.Add(TwoCol(scaleCell, ratioCell));
        settings.Children.Add(TwoCol(Labeled("图片主题", theme), Labeled("隐私", privacy)));
        var nameCell = Labeled("名称", names);
        nameCell.Margin = new Thickness(0, 0, 0, 4);
        settings.Children.Add(nameCell);
        var titleBox = Labeled("封面标题（可选）", title);
        var sigBox = Labeled("落款（可选）", signature);
        settings.Children.Add(titleBox);
        settings.Children.Add(sigBox);
        warning.Margin = new Thickness(0, 2, 0, 2);
        settings.Children.Add(warning);
        var panel = new Border
        {
            CornerRadius = new CornerRadius(14), Padding = new Thickness(14),
            BorderThickness = new Thickness(1), Child = settings
        };
        panel.SetResourceReference(Border.BackgroundProperty, "CardBackgroundFillColorDefaultBrush");
        panel.SetResourceReference(Border.BorderBrushProperty, "CardStrokeColorDefaultBrush");

        var previewStatus = Hint("");
        var countLabel = Hint("");
        var gridHost = new UniformGrid { Columns = 3 };
        var cardViews = new List<ExportCardView>();
        var selected = new HashSet<string>();
        Picture[] pictures = [];
        bool syncingChecks = false;
        bool processing = false, dialogOpen = false, closedLocal = false;
        int previewToken = 0;
        string? savedDir = null;
        Window? dialogWindow = null;
        var previewCache = new Dictionary<string, BitmapImage>();

        string PreviewCacheKey(string id, StyleOptions o)
        {
            string titlePart = (id == "cover" || id == "dCover") ? o.title : "";
            return $"{reportId}|{id}|{o.mode}|{o.theme}|{o.ratio}|{o.privacy}|{o.nameMode}|{titlePart}|{o.signature}|p0.5";
        }
        void PutCache(string key, BitmapImage bmp)
        {
            if (!previewCache.ContainsKey(key) && previewCache.Count >= 80)
                previewCache.Remove(previewCache.Keys.First());
            previewCache[key] = bmp;
        }
        void ApplyCheck(ExportCardView card, bool on)
        {
            card.Check.IsChecked = on;
            card.Box.Opacity = on ? 1.0 : 0.5;
        }
        void RefreshCheckUi()
        {
            syncingChecks = true;
            foreach (var v in cardViews) ApplyCheck(v, selected.Contains(v.Pic.Id));
            syncingChecks = false;
            countLabel.Text = $"共 {pictures.Length} 张 · 已勾选 {selected.Count} 张 · 点击缩略图看大图";
        }
        void SelectWhere(Func<Picture, bool> test)
        {
            selected.Clear();
            foreach (var p in pictures) if (test(p)) selected.Add(p.Id);
            RefreshCheckUi();
        }
        Button SmallBtn(string text, Action action)
        {
            var b = new Button { Content = text, FontSize = 12, MinHeight = 28, Padding = new Thickness(8, 3, 8, 3), Margin = new Thickness(0, 0, 6, 0) };
            b.Click += (_, _) => action();
            return b;
        }
        void OpenZoom(ExportCardView v)
        {
            if (v.Img.Source == null) return;
            var viewer = new Image { Source = v.Img.Source, Stretch = Stretch.Uniform };
            var zoom = Popup($"{v.Pic.Name}（当前为预览分辨率，导出为 {SettingsForImage().scale:0.#}×）", viewer, 940, 800);
            if (dialogWindow != null) zoom.Owner = dialogWindow;
            zoom.ShowDialog();
        }
        static string CleanName(string name) =>
            string.Concat(name.Where(c => !Path.GetInvalidFileNameChars().Contains(c)).Take(45)).TrimEnd(' ', '.');

        async Task SaveOne(Picture pic, int index)
        {
            string root = path.Text.Trim();
            if (!Path.IsPathFullyQualified(root)) throw new ArgumentException("请选择完整的保存目录。");
            var options = SettingsForImage();
            var bytes = await Render(pic, options);
            Directory.CreateDirectory(root);
            string file = Path.Combine(root, $"{index + 1:00}_{CleanName(pic.Name)}.{options.format}");
            await File.WriteAllBytesAsync(file, bytes);
            status.Text = $"已保存这一张至 {file}";
        }
        async Task CopyOne(Picture pic)
        {
            var options = SettingsForImage();
            var bytes = await Render(pic, options);
            var image = Bitmap(bytes);
            Clipboard.SetImage(image);
            status.Text = $"已复制「{pic.Name}」到剪贴板（{image.PixelWidth} × {image.PixelHeight}）。";
        }
        async Task Run(Func<Task> action)
        {
            if (processing) return;
            processing = true;
            previewToken++;
            if (dialogWindow != null) dialogWindow.IsEnabled = false;
            status.Text = "正在生成高清图片…";
            try
            {
                await Viewer.ExecuteScriptAsync("desktopRender.preview.cancel()");
                await action();
            }
            catch (Exception ex) { status.Text = ex.Message; }
            finally
            {
                if (dialogWindow != null) dialogWindow.IsEnabled = true;
                processing = false;
                SchedulePreview(0);
            }
        }

        void RenderCardView()
        {
            gridHost.Children.Clear();
            cardViews.Clear();
            for (int i = 0; i < pictures.Length; i++)
            {
                var pic = pictures[i];
                int index = i;
                var img = new Image { Stretch = Stretch.Uniform, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
                var loading = Text("排队绘制…", 13);
                loading.HorizontalAlignment = HorizontalAlignment.Center;
                loading.VerticalAlignment = VerticalAlignment.Center;
                loading.Opacity = .7;
                var chk = new CheckBox
                {
                    Content = "导出", FontSize = 12, FontWeight = FontWeights.Bold, IsChecked = selected.Contains(pic.Id),
                    Foreground = new SolidColorBrush(Color.FromRgb(15, 23, 42)), Background = Brushes.Transparent, BorderThickness = new Thickness(0),
                    VerticalContentAlignment = VerticalAlignment.Center, Cursor = System.Windows.Input.Cursors.Hand
                };
                var badge = new Border
                {
                    Background = new SolidColorBrush(Color.FromArgb(235, 255, 255, 255)),
                    CornerRadius = new CornerRadius(8), Padding = new Thickness(7, 2, 8, 2),
                    HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top,
                    Margin = new Thickness(8), Child = chk
                };
                var thumb = new Grid { Height = 230 };
                thumb.Children.Add(img);
                thumb.Children.Add(loading);
                thumb.Children.Add(badge);
                thumb.ToolTip = "点击查看大图";
                var titleBlock = Text($"{index + 1:00} · {pic.Name}" + (pic.Core ? "" : "  [扩展]"), 12.5, true);
                titleBlock.TextWrapping = TextWrapping.NoWrap;
                titleBlock.TextTrimming = TextTrimming.CharacterEllipsis;
                titleBlock.ToolTip = pic.Name;
                var box = new Border
                {
                    CornerRadius = new CornerRadius(14), BorderThickness = new Thickness(1),
                    Padding = new Thickness(0), Margin = new Thickness(6, 6, 10, 12)
                };
                box.SetResourceReference(Border.BackgroundProperty, "CardBackgroundFillColorDefaultBrush");
                box.SetResourceReference(Border.BorderBrushProperty, "CardStrokeColorDefaultBrush");
                var view = new ExportCardView { Pic = pic, Index = index, Box = box, Img = img, Loading = loading, Check = chk };
                var btnRow = new WrapPanel();
                var bOne = SmallBtn("这张", () => _ = Run(() => SaveOne(pic, index)));
                bOne.ToolTip = "仅保存这一张高清原图";
                var bCopy = SmallBtn("复制", () => _ = Run(() => CopyOne(pic)));
                bCopy.ToolTip = "复制图片到剪贴板";
                var bZoom = SmallBtn("放大", () => OpenZoom(view));
                bZoom.ToolTip = "大图预览";
                btnRow.Children.Add(bOne); btnRow.Children.Add(bCopy); btnRow.Children.Add(bZoom);
                var foot = new StackPanel { Margin = new Thickness(10, 8, 10, 10) };
                foot.Children.Add(titleBlock);
                foot.Children.Add(btnRow);
                var stack = new StackPanel();
                stack.Children.Add(thumb);
                stack.Children.Add(foot);
                box.Child = stack;

                thumb.MouseLeftButtonUp += (_, _) => OpenZoom(view);
                chk.PreviewMouseLeftButtonUp += (_, e) => e.Handled = true;
                chk.Click += (_, e) =>
                {
                    e.Handled = true;
                    if (syncingChecks) return;
                    if (chk.IsChecked == true) selected.Add(pic.Id); else selected.Remove(pic.Id);
                    ApplyCheck(view, chk.IsChecked == true);
                    countLabel.Text = $"共 {pictures.Length} 张 · 已勾选 {selected.Count} 张 · 点击缩略图看大图";
                };
                cardViews.Add(view);
                gridHost.Children.Add(box);
            }
            RefreshCheckUi();
        }

        string ReadyLabel(StyleOptions o) =>
            $"预览已就绪 · 共 {pictures.Length} 张（当前导出为 {(o.scale == 2 ? "2160px 超清" : $"{o.scale:0.#}×")} {o.format.ToUpperInvariant()}）";

        void ApplyPreviewImage(string id, byte[] bytes, string key)
        {
            BitmapImage bmp;
            try { bmp = Bitmap(bytes); } catch { return; }
            PutCache(key, bmp);
            foreach (var v in cardViews)
                if (v.Pic.Id == id)
                {
                    v.Img.Source = bmp;
                    v.Loading.Visibility = Visibility.Collapsed;
                }
        }

        async Task RefreshPreviews()
        {
            if (!dialogOpen || closedLocal) return;
            int token = ++previewToken;
            var opt = SettingsForImage();
            var m = Mode();
            var missing = new List<Picture>();
            int hits = 0;
            foreach (var pic in pictures)
            {
                var key = PreviewCacheKey(pic.Id, opt);
                if (previewCache.TryGetValue(key, out var hit))
                {
                    foreach (var v in cardViews)
                        if (v.Pic.Id == pic.Id) { v.Img.Source = hit; v.Loading.Visibility = Visibility.Collapsed; }
                    hits++;
                }
                else
                {
                    foreach (var v in cardViews) if (v.Pic.Id == pic.Id) v.Loading.Visibility = Visibility.Visible;
                    missing.Add(pic);
                }
            }
            if (missing.Count == 0)
            {
                previewStatus.Text = ReadyLabel(opt);
                return;
            }
            previewStatus.Text = $"并发绘制预览中 0/{missing.Count}（另有 {hits} 张已秒开缓存）…";

            if (m is "nine" or "full")
            {
                // 网页同款引擎：共享头像预载 + 8 路绘制 + Worker 并行编码，逐张拉取。
                var payload = JsonSerializer.SerializeToNode(opt with { scale = PreviewScale, format = "png" })!;
                payload["only"] = new JsonArray(missing.Select(x => (JsonNode)x.Id).ToArray());
                await Viewer.ExecuteScriptAsync($"desktopRender.preview.start({payload.ToJsonString()})");
                int lastDone = 0;
                while (token == previewToken && dialogOpen && !closedLocal)
                {
                    await Task.Delay(120);
                    var st = JsonNode.Parse(await Viewer.ExecuteScriptAsync("desktopRender.preview.status()"))!;
                    string state = S(st, "state");
                    int done = N(st, "done"), total = N(st, "total");
                    var readyIds = (JsonNode.Parse(await Viewer.ExecuteScriptAsync("desktopRender.preview.readyIds()")) as JsonArray)?
                        .Select(n => n?.GetValue<string>()).Where(x => !string.IsNullOrEmpty(x)).Select(x => x!).ToList() ?? new List<string>();
                    foreach (var id in readyIds)
                    {
                        if (token != previewToken || !dialogOpen) break;
                        string b64 = JsonSerializer.Deserialize<string>(await Viewer.ExecuteScriptAsync($"desktopRender.preview.take({JsonSerializer.Serialize(id)})")) ?? "";
                        if (b64.Length == 0) continue;
                        ApplyPreviewImage(id, Convert.FromBase64String(b64), PreviewCacheKey(id, opt));
                    }
                    if (token != previewToken || !dialogOpen) break;
                    if (done != lastDone)
                    {
                        lastDone = done;
                        previewStatus.Text = $"并发绘制预览 {done}/{Math.Max(total, missing.Count)}（8 路并行）…";
                    }
                    if (state == "error") { previewStatus.Text = "预览失败：" + S(st, "error"); return; }
                    if (state == "ready") { previewStatus.Text = ReadyLabel(opt); return; }
                }
                if (!dialogOpen || token != previewToken)
                    await Viewer.ExecuteScriptAsync("desktopRender.preview.cancel()");
                return;
            }

            int concurrency = m is "blocks" or "long" ? 2 : 3;
            var gate = new SemaphoreSlim(concurrency, concurrency);
            double previewScale = m == "sheet" ? 1.0 : PreviewScale;
            var tasks = missing.Select(async pic =>
            {
                await gate.WaitAsync();
                try
                {
                    if (token != previewToken || !dialogOpen) return;
                    var bytes = await Render(pic, opt with { format = "png", scale = previewScale });
                    if (token != previewToken || !dialogOpen) return;
                    ApplyPreviewImage(pic.Id, bytes, PreviewCacheKey(pic.Id, opt));
                }
                catch { /* 单张失败保留占位 */ }
                finally { gate.Release(); }
            }).ToArray();
            await Task.WhenAll(tasks);
            if (token == previewToken && dialogOpen) previewStatus.Text = ReadyLabel(opt);
        }

        async void SchedulePreview(int delay = 240)
        {
            if (!dialogOpen || processing || closedLocal) return;
            int seq = ++previewToken;
            if (delay > 0) await Task.Delay(delay);
            if (seq != previewToken || !dialogOpen || processing || closedLocal) return;
            await RefreshPreviews();
        }

        var water = LocalButton("水群专题", () =>
        {
            mode.SelectedIndex = 1;
            SelectWhere(x => x.Id is "groupWater" or "groupLurk");
        });
        water.Visibility = group || !Pictures(catalog, "full").Any(x => x.Id == "groupWater") ? Visibility.Collapsed : Visibility.Visible;
        var sections = Row(LocalButton("主区块", () => SelectWhere(x => x.Kind != "sub")),
            LocalButton("仅子卡", () => SelectWhere(x => x.Kind == "sub")));
        var coreOnly = LocalButton("核心九图", () => SelectWhere(x => x.Core));

        void Change()
        {
            previewToken++;
            pictures = Pictures(catalog, Mode());
            gridHost.Columns = Mode() == "blocks" ? 2 : 3;
            SelectWhere(x => x.Kind != "sub");
            RenderCardView();
            bool raw = Mode() is "blocks" or "long";
            scaleCell.Visibility = Mode() is "sheet" or "pages" or "poster" ? Visibility.Collapsed : Visibility.Visible;
            ratioCell.Visibility = Mode() is "nine" or "full" ? Visibility.Visible : Visibility.Collapsed;
            nameCell.Visibility = group || raw ? Visibility.Collapsed : Visibility.Visible;
            titleBox.Visibility = group || raw ? Visibility.Collapsed : Visibility.Visible;
            sigBox.Visibility = group || raw ? Visibility.Collapsed : Visibility.Visible;
            sections.Visibility = Mode() == "blocks" ? Visibility.Visible : Visibility.Collapsed;
            coreOnly.Visibility = Mode() == "full" ? Visibility.Visible : Visibility.Collapsed;
            warning.Text = raw ? "按报告原样截图，含真实身份和原文。超长页面会自动缩小。"
                : "默认显示真实头像。隐藏昵称后仍可能含有群名、关键词和原文，分享前请检查预览。";
            previewStatus.Text = "正在准备实时预览…";
            SchedulePreview(0);
        }

        mode.SelectionChanged += (_, _) => Change();
        foreach (var combo in new[] { theme, privacy, names, ratio })
            combo.SelectionChanged += (_, _) => SchedulePreview();
        title.TextChanged += (_, _) => SchedulePreview();
        signature.TextChanged += (_, _) => SchedulePreview();
        void RefreshLabelOnly() { if (dialogOpen && previewStatus.Text.StartsWith("预览已就绪")) previewStatus.Text = ReadyLabel(SettingsForImage()); }
        scale.SelectionChanged += (_, _) => RefreshLabelOnly();
        format.SelectionChanged += (_, _) => RefreshLabelOnly();

        var settingsArea = Stack(Text("图片设置", 16, true), panel, Hint("导出目录"), pick);
        var toolbar = Row(LocalButton("全选", () => SelectWhere(_ => true)),
            LocalButton("清空", () => SelectWhere(_ => false)), coreOnly, water, sections);
        var previewHead = new Grid();
        previewHead.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        previewHead.ColumnDefinitions.Add(new ColumnDefinition());
        var headLeft = Stack(Text("实时预览", 18, true), countLabel);
        toolbar.HorizontalAlignment = HorizontalAlignment.Right;
        toolbar.Margin = new Thickness(0);
        Grid.SetColumn(toolbar, 1);
        previewHead.Children.Add(headLeft);
        previewHead.Children.Add(toolbar);

        var rightCol = new StackPanel();
        rightCol.Children.Add(previewHead);
        rightCol.Children.Add(previewStatus);
        rightCol.Children.Add(gridHost);

        Change();

        var openDir = LocalButton("打开目录", () => { if (savedDir != null && Directory.Exists(savedDir)) OpenFolder(savedDir); });
        openDir.IsEnabled = false;
        Task SaveSelected(bool zip)
        {
            var selectedPics = pictures.Where(p => selected.Contains(p.Id)).ToArray();
            if (selectedPics.Length == 0) throw new ArgumentException("请先勾选要导出的卡片。");
            string root = path.Text.Trim();
            if (!Path.IsPathFullyQualified(root)) throw new ArgumentException("请选择完整的保存路径。");
            return Run(async () =>
            {
                var files = await SavePictures(root, selectedPics, SettingsForImage(), zip, x => status.Text = x);
                savedDir = Path.GetDirectoryName(files[0]);
                openDir.IsEnabled = true;
                status.Text = zip ? "已打包至 " + files[0] : $"已保存 {files.Length} 张图片至 {savedDir}";
            });
        }
        var outer = new Grid();
        outer.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(308) });
        outer.ColumnDefinitions.Add(new ColumnDefinition());
        settingsArea.Margin = new Thickness(0, 0, 20, 0);
        Grid.SetColumn(rightCol, 1);
        outer.Children.Add(settingsArea);
        outer.Children.Add(rightCol);
        var body = Stack(
            Row(LocalButton("保存所选图片", () => _ = SaveSelected(false), true),
                LocalButton("打包 ZIP", () => _ = SaveSelected(true)), openDir),
            status,
            outer);

        dialogWindow = Popup("导出报告图片", body, 1300, 900);
        dialogWindow.Loaded += (_, _) => { dialogOpen = true; SchedulePreview(0); };
        dialogWindow.Closing += (_, e) =>
        {
            e.Cancel = processing;
            if (!e.Cancel)
            {
                dialogOpen = false;
                closedLocal = true;
                previewToken++;
                _ = Viewer.ExecuteScriptAsync("desktopRender.preview.cancel()");
            }
        };
        dialogWindow.ShowDialog();
        if (!closed) await Viewer.ExecuteScriptAsync("desktopRender.release()");
    }
}
