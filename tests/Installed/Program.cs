// Black-box UI Automation. No reference to the app assembly and no test hooks in the installed executable.
using System.Diagnostics;
using System.IO;
using System.Windows.Automation;


if (args.Length < 3 || args[2] is not ("empty" or "populated" or "import")) throw new ArgumentException("install-path profile empty|populated|import [fixture-root]");
string dir = Path.GetFullPath(args[0]), home = Path.GetFullPath(args[1]);
Directory.CreateDirectory(home);
var start = new ProcessStartInfo(Path.Combine(dir,"ChatInsight.exe")) { UseShellExecute = false, WorkingDirectory = home };
start.Environment["CHAT_INSIGHT_HOME"] = home;
start.Environment["CHAT_INSIGHT_OFFLINE"] = "1";
start.Environment["PATH"] = Environment.SystemDirectory;
start.Environment["PYTHONHOME"] = start.Environment["DOTNET_ROOT"] = Path.Combine(home, "Missing");
start.Environment["PYTHONPATH"] = "";
using var process = Process.Start(start)!;
try
{
    for (int i=0; i<160 && process.MainWindowHandle == IntPtr.Zero; i++) { System.Threading.Thread.Sleep(100); process.Refresh(); }
    var root = AutomationElement.FromHandle(process.MainWindowHandle);
    AutomationElement Locate(string name, ControlType? type = null)
    {
        for (var i=0; i<100; i++)
        {
            var query = new PropertyCondition(AutomationElement.NameProperty,name);
            var e = root.FindFirst(TreeScope.Descendants, type == null ? query
                : new AndCondition(query,new PropertyCondition(AutomationElement.ControlTypeProperty,type)));
            if (e != null && e.Current.IsEnabled) return e;
            System.Threading.Thread.Sleep(160);
        }
        var names = root.FindAll(TreeScope.Descendants, Condition.TrueCondition).Cast<AutomationElement>().Take(65)
            .Select(x => x.Current.Name);
        throw new Exception("Missing "+name+" | "+string.Join(" | ",names));
    }
    void Select(string page)
    {
        var nav = Locate("主导航");
        var item = nav.FindFirst(TreeScope.Descendants,new AndCondition(
            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem),
            new PropertyCondition(AutomationElement.NameProperty,page)));
        ((SelectionItemPattern)item.GetCurrentPattern(SelectionItemPattern.Pattern)).Select();
        System.Threading.Thread.Sleep(500);
    }
    void Press(string name)
    {
        ((InvokePattern)Locate(name,ControlType.Button).GetCurrentPattern(InvokePattern.Pattern)).Invoke();
        System.Threading.Thread.Sleep(600);
    }
    Locate("数据保存在本机");
    var core = process.Modules.Cast<ProcessModule>().Single(x=>x.ModuleName=="coreclr.dll");
    if (!core.FileName.StartsWith(dir, StringComparison.OrdinalIgnoreCase)) throw new Exception("Using global runtime");
    Console.WriteLine("Local .NET runtime OK");
    if (args[2] == "empty")
    {
        Press("导入聊天记录");
        Locate("开始导入");
        Console.WriteLine("First launch and empty library OK");
    }
    else if (args[2] == "import")
    {
        void Input(string name, string value) =>
            ((ValuePattern)Locate(name,ControlType.Edit).GetCurrentPattern(ValuePattern.Pattern)).SetValue(value);
        if (args.Length != 4 || !File.Exists(Path.Combine(args[3],"qq","0.json"))) throw new Exception("Expected tests.sample fixture");
        Press("导入聊天记录");
        Input("JSON 文件夹", Path.GetFullPath(Path.Combine(args[3],"qq")));
        Press("开始导入");
        Locate("288");
        Console.WriteLine("Native file import OK");
        Select("联系人");
        Input("QQ 备注","张三2025");
        Press("解析备注");
        var value = ((ValuePattern)Locate("实名",ControlType.Edit).GetCurrentPattern(ValuePattern.Pattern)).Current.Value;
        if (value != "张三") throw new Exception("Parse remark");
        Select("生成报告");
        Press("生成并查看");
        Locate("保存 PDF",ControlType.Button);
        Press("导出图片");
        AutomationElement? modal = null;
        for (int n=0; n<100 && modal==null; n++)
        {
            modal = root.FindFirst(TreeScope.Children,new PropertyCondition(AutomationElement.NameProperty,"导出报告图片"));
            System.Threading.Thread.Sleep(100);
        }
        if (modal == null) throw new Exception("No WPF dialog");
        try
        {
            var preview = modal.FindFirst(TreeScope.Descendants,new PropertyCondition(AutomationElement.NameProperty,"预览当前项"));
            ((InvokePattern)preview.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
            for (int n=0; n<150; n++)
            {
                if (modal.FindFirst(TreeScope.Descendants,new PropertyCondition(AutomationElement.NameProperty,"预览已更新。点击图片可放大。")) != null) break;
                if (n==149) throw new Exception("No native preview");
                System.Threading.Thread.Sleep(120);
            }
            Console.WriteLine("Report generation + WPF preview OK");
        }
        finally { ((WindowPattern)modal.GetCurrentPattern(WindowPattern.Pattern)).Close(); }
        Press("返回");
        Select("运行日志");
        Locate("另存日志",ControlType.Button);
        Select("设置");
        Input("微信批次根目录",Path.GetFullPath(args[3]));
        Press("保存配置");
        Locate("路径配置已保存。");
        if (!File.Exists(Path.Combine(home,"config.json"))) throw new Exception("Preferences not saved");
        Console.WriteLine("Settings persisted OK");
    }
    else
    {
        Locate("292");
        Select("统计分析");
        Press("统计关键词");
        Locate("分词方式");
        Console.WriteLine("Statistics OK");
        Select("历史报告");
        Press("查看报告");
        Locate("导出图片",ControlType.Button);
        Locate("保存 PDF",ControlType.Button);
        Console.WriteLine("Report rendered OK");
        var fixedRuntime = Process.GetProcessesByName("msedgewebview2").Any(p => {
            try { return p.MainModule!.FileName.StartsWith(Path.Combine(dir,"WebView2"),StringComparison.OrdinalIgnoreCase); }
            catch { return false; }
        });
        if (!fixedRuntime) throw new Exception("Missing local WebView2 process");
        Console.WriteLine("Private WebView2 OK");
        Press("返回");
        Locate("查看报告",ControlType.Button);
    }
}
finally
{
    process.CloseMainWindow();
    if (!process.WaitForExit(15000)) throw new Exception("Test window did not close");
    if (process.ExitCode != 0) throw new Exception($"App exit code {process.ExitCode}");
}
Console.WriteLine("PASS");
