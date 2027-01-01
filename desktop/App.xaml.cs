using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows;

namespace ChatInsight;

/// <summary>
/// Desktop entry point. Keeps a single foreground instance per Windows session:
/// launching again restores the running window instead of opening a second one
/// (which would also spawn a second private backend bridge).
/// </summary>
public partial class App : Application
{
    const string InstanceName = @"Local\ChatInsight.Desktop.SingleInstance";
    Mutex? instance;

    protected override void OnStartup(StartupEventArgs e)
    {
        // Off-screen report renderer runs headless and may be launched repeatedly in parallel.
        if (!e.Args.Any(a => string.Equals(a, "--render", StringComparison.OrdinalIgnoreCase)))
        {
            instance = new Mutex(true, InstanceName, out bool created);
            if (!created)
            {
                instance.Dispose();
                instance = null;
                ActivateRunningInstance();
                Shutdown(0);
                return;
            }
        }
        base.OnStartup(e);
        var window = new MainWindow();
        MainWindow = window;
        window.Show();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        if (instance != null)
        {
            try { instance.ReleaseMutex(); } catch (AbandonedMutexException) { }
            instance.Dispose();
            instance = null;
        }
        base.OnExit(e);
    }

    static void ActivateRunningInstance()
    {
        var current = Environment.ProcessId;
        var deadline = DateTime.UtcNow.AddSeconds(8);
        while (DateTime.UtcNow < deadline)
        {
            foreach (var process in Process.GetProcessesByName("ChatInsight"))
            {
                try
                {
                    if (process.Id == current) continue;
                    var handle = process.MainWindowHandle;
                    if (handle == IntPtr.Zero || !IsWindowVisible(handle)) continue;
                    if (!GetWindowRect(handle, out Rect rect) || rect.Left < -10000) continue;
                    if (IsIconic(handle)) ShowWindow(handle, SwRestore);
                    SetForegroundWindow(handle);
                    return;
                }
                catch { }
                finally { process.Dispose(); }
            }
            Thread.Sleep(150);
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int Left, Top, Right, Bottom; }
    const int SwRestore = 9;
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hWnd, out Rect rect);
}
