using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json.Nodes;

namespace ChatInsight;

internal sealed class Backend : IDisposable
{
    readonly Process process = new();
    readonly HttpClient http = new(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
    {
        Timeout = TimeSpan.FromMinutes(30)
    };
    public Uri Address => http.BaseAddress!;
    public string Token { get; private set; } = "";
    readonly CancellationTokenSource shutdown = new();
    bool started;

    internal static string Root => AppContext.BaseDirectory;
    internal static bool Installed => File.Exists(Path.Combine(Root, "runtime", "python.exe"));
    internal static string WorkDir => Path.GetFullPath(Environment.GetEnvironmentVariable("CHAT_INSIGHT_HOME")
        ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ChatInsight"));
    internal string DataFolder { get; private set; } = "";
    internal static string? Browser => Installed ? Path.Combine(Root, "WebView2") : null;

    public async Task Start(string? database)
    {
        var dir = new DirectoryInfo(Installed ? Path.Combine(Root, "backend") : Root);
        while (dir != null && !File.Exists(Path.Combine(dir.FullName, "desktop_server.py")))
            dir = dir.Parent;
        if (dir == null) throw new IOException("找不到项目目录，请从项目内启动。");
        var python = Installed ? Path.Combine(Root, "runtime", "python.exe") :
            Path.Combine(dir.FullName, ".venv", "Scripts", "python.exe");
        DataFolder = Installed ? WorkDir : dir.FullName;
        Directory.CreateDirectory(DataFolder);
        if (!File.Exists(python)) throw new IOException("请按 README 的步骤创建 .venv 并安装依赖。");
        var start = new ProcessStartInfo(python)
        {
            WorkingDirectory = DataFolder, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardErrorEncoding = Encoding.UTF8
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-X");
        start.ArgumentList.Add("utf8");
        start.ArgumentList.Add(Path.Combine(dir.FullName, "desktop_server.py"));
        start.ArgumentList.Add("--parent-pid");
        start.ArgumentList.Add(Environment.ProcessId.ToString());
        if (database != null)
        {
            start.ArgumentList.Add("--db");
            start.ArgumentList.Add(Path.GetFullPath(database));
        }
        string? error = null;
        process.StartInfo = start;
        process.ErrorDataReceived += (_, e) => { if (!string.IsNullOrWhiteSpace(e.Data)) error = e.Data; };
        started = process.Start();
        process.BeginErrorReadLine();
        var line = await process.StandardOutput.ReadLineAsync(shutdown.Token);
        if (line == null) throw new IOException(error ?? "启动失败，请检查 Python 依赖和数据库路径。");
        var info = JsonNode.Parse(line)!;
        http.BaseAddress = new Uri(info["url"]!.ToString());
        Token = info["token"]!.ToString();
        http.DefaultRequestHeaders.Add("X-Chat-Session", Token);
    }

    public async Task<JsonNode> Call(string path, object? data = null, HttpMethod? method = null)
    {
        using var request = new HttpRequestMessage(method ?? (data == null ? HttpMethod.Get : HttpMethod.Post),
                                                   "api/" + path);
        if (data != null) request.Content = JsonContent.Create(data);
        using var res = await http.SendAsync(request, shutdown.Token);
        var raw = await res.Content.ReadAsStringAsync(shutdown.Token);
        if (res.Content.Headers.ContentType?.MediaType != "application/json")
        {
            if (res.IsSuccessStatusCode) return JsonValue.Create(raw);
            throw new IOException(raw.StartsWith('<') ? $"操作失败（{res.StatusCode}）" : raw);
        }
        var json = JsonNode.Parse(raw)!;
        if (!res.IsSuccessStatusCode || json is JsonObject && json["status"]?.ToString() == "error")
        {
            if (json["need_kill_qq"]?.GetValue<bool>() == true) throw new QqRunningException();
            throw new IOException((json["message"] ?? json["error"])?.ToString() ?? "操作失败");
        }
        return json;
    }

    public async Task<byte[]?> Bytes(string path, CancellationToken cancel = default)
    {
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancel, shutdown.Token);
        try
        {
            using var res = await http.GetAsync(path, HttpCompletionOption.ResponseContentRead, linked.Token);
            if (!res.IsSuccessStatusCode) return null;
            return await res.Content.ReadAsByteArrayAsync(linked.Token);
        }
        catch (OperationCanceledException) { throw; }
        catch { return null; }
    }

    internal sealed class QqRunningException : IOException { }

    public async Task<JsonNode> Wait(string scope, JsonNode start, Action<string, int> progress)
    {
        while (true)
        {
            await Task.Delay(350, shutdown.Token);
            var state = await Call($"{scope}/progress/{start["task_id"]}");
            var message = state["message"]?.ToString() ?? "找不到任务";
            switch (state["status"]?.ToString())
            {
                case "completed": return state;
                case "processing": case "running": case "started":
                    progress(message, (int)((state["progress"] ?? state["percentage"])?.GetValue<double>() ?? 0));
                    break;
                default: throw new IOException(message);
            }
        }
    }

    public void Dispose()
    {
        shutdown.Cancel();
        http.Dispose();
        if (started && !process.HasExited)
            process.StandardInput.Close(); // EOF also shuts down the server after abnormal parent exit.
        process.Dispose();
        shutdown.Dispose();
    }
}
