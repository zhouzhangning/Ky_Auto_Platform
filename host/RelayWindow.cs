using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

public sealed class RelayWindow : Form
{
    const string Origin = "https://relay.invalid/";
    const string Page = Origin + "index.html";
    readonly string dataRoot, cacheRoot, runtime;
    readonly WebView2 view = new WebView2();
    readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 16777216, RecursionLimit = 32 };
    readonly Dictionary<long,string> pending = new Dictionary<long,string>();
    readonly SemaphoreSlim writeLock = new SemaphoreSlim(1, 1);
    readonly Process engine = new Process();
    readonly bool offscreen;
    StreamWriter input;
    RegisteredWaitHandle wake, stopWait;
    EventWaitHandle testStop;
    bool closing, dead;
    static readonly Regex GitHub = new Regex(
        @"\Ahttps://github\.com/[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/(?!\.{1,2}(?:/|$))[a-zA-Z0-9_.-]{1,100}(?:/pull/[1-9][0-9]*|/actions(?:/runs/[1-9][0-9]*|/workflows/[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.ya?ml)?)?/?\z");

    public static void Run(string home, string cache, string runtime, EventWaitHandle reopen, bool offscreen)
    {
        CoreWebView2Environment.SetLoaderDllFolderPath(runtime);
        using (var window = new RelayWindow(home, cache, runtime, offscreen)) {
            window.Shown += delegate {
                if (offscreen) {
                    // Offscreen windows deliberately have no taskbar button or MainWindowHandle.
                    string stopName = @"Local\RelayTestClose-" + Process.GetCurrentProcess().Id;
                    window.testStop = new EventWaitHandle(false, EventResetMode.AutoReset, stopName);
                    window.stopWait = ThreadPool.RegisterWaitForSingleObject(window.testStop,
                        delegate { window.OnUI(window.Close); }, null, Timeout.Infinite, true);
                }
                window.wake = ThreadPool.RegisterWaitForSingleObject(reopen,
                    delegate { window.OnUI(window.Reopen); }, null, Timeout.Infinite, false);
                window.Initialize();
            };
            Application.Run(window);
        }
    }

    RelayWindow(string home, string cache, string files, bool hidden)
    {
        dataRoot = home;
        cacheRoot = cache;
        runtime = files;
        offscreen = hidden;
        Text = "发布助手 · Relay";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        BackColor = Color.FromArgb(247, 249, 251);
        AutoScaleMode = AutoScaleMode.None;
        var area = Screen.FromPoint(Cursor.Position).WorkingArea;
        double scale;
        using (var g = Graphics.FromHwnd(IntPtr.Zero)) scale = g.DpiX / 96d;
        ClientSize = new Size((int)(1370 * scale), (int)(860 * scale));
        Size = new Size(Math.Min(Width,(int)(area.Width*.94)), Math.Min(Height,(int)(area.Height*.94)));
        MinimumSize = new Size(Math.Min(Width,(int)(970*scale)), Math.Min(Height,(int)(620*scale)));
        StartPosition = FormStartPosition.Manual;
        Location = hidden ? new Point(-20000,-20000) :
            new Point(area.Left + (area.Width-Width)/2, area.Top + (area.Height-Height)/2);
        ShowInTaskbar = !hidden;
        view.Dock = DockStyle.Fill;
        view.DefaultBackgroundColor = BackColor;
        Controls.Add(view);
    }

    void OnUI(Action action)
    {
        if (closing || !IsHandleCreated) return;
        try { BeginInvoke(new Action(delegate { if (!closing) action(); })); }
        catch (InvalidOperationException) { }
    }

    void Reopen()
    {
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Activate();
        BringToFront();
    }

    async void Initialize()
    {
        try {
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(cacheRoot, "browser"), null);
            if (closing) return;
            await view.EnsureCoreWebView2Async(env);
            if (closing) return;
            var web = view.CoreWebView2;
            var settings = web.Settings;
            settings.AreHostObjectsAllowed = false;
            settings.AreDevToolsEnabled = false;
            settings.AreDefaultContextMenusEnabled = false;
            settings.IsStatusBarEnabled = false;
            settings.IsPasswordAutosaveEnabled = false;
            settings.IsGeneralAutofillEnabled = false;
            settings.AreBrowserAcceleratorKeysEnabled = false;
            settings.IsWebMessageEnabled = true;
            view.AllowExternalDrop = false;
            web.SetVirtualHostNameToFolderMapping("relay.invalid", Path.Combine(runtime, "web"),
                CoreWebView2HostResourceAccessKind.Deny);
            web.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            web.WebResourceRequested += delegate(object s, CoreWebView2WebResourceRequestedEventArgs e) {
                if (!e.Request.Uri.StartsWith(Origin, StringComparison.Ordinal) &&
                    !e.Request.Uri.StartsWith("data:", StringComparison.Ordinal))
                    e.Response = env.CreateWebResourceResponse(null, 403, "Local only", "");
            };
            web.NewWindowRequested += delegate(object s, CoreWebView2NewWindowRequestedEventArgs e) { e.Handled = true; };
            web.NavigationStarting += delegate(object s, CoreWebView2NavigationStartingEventArgs e) {
                if (!IsPage(e.Uri)) e.Cancel = true;
            };
            web.FrameNavigationStarting += delegate(object s, CoreWebView2NavigationStartingEventArgs e) { e.Cancel = true; };
            web.DownloadStarting += delegate(object s, CoreWebView2DownloadStartingEventArgs e) { e.Cancel = true; };
            web.PermissionRequested += delegate(object s, CoreWebView2PermissionRequestedEventArgs e) {
                e.State = CoreWebView2PermissionState.Deny;
            };
            web.WebMessageReceived += Receive;
            StartEngine();
            web.Navigate(Page);
        } catch (Exception ex) {
            if (closing) return;
            MessageBox.Show(this, "请检查 Microsoft Edge WebView2 运行时、数据目录权限及程序文件。\r\n"
                + ex.GetBaseException().Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            Close();
        }
    }

    static bool IsPage(string url)
    {
        return url == Page || (url != null && url.StartsWith(Page+"#", StringComparison.Ordinal));
    }

    void StartEngine()
    {
        string exe = Path.Combine(runtime, "engine", "relay-engine.exe");
        var start = new ProcessStartInfo {
            FileName = exe, WorkingDirectory = Path.GetDirectoryName(exe),
            UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = new UTF8Encoding(false), StandardErrorEncoding = new UTF8Encoding(false)
        };
        start.EnvironmentVariables["SHIP_HOME"] = dataRoot;
        start.EnvironmentVariables["RELAY_ENGINE"] = exe;
        engine.StartInfo = start;
        engine.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) {
            string output = e.Data;
            OnUI(delegate { if (output == null) EngineStopped(); else FromEngine(output); });
        };
        engine.ErrorDataReceived += delegate { /* Never forward credentials or raw subprocess diagnostics. */ };
        engine.Start();
        input = new StreamWriter(engine.StandardInput.BaseStream, new UTF8Encoding(false));
        input.AutoFlush = true;
        engine.BeginOutputReadLine();
        engine.BeginErrorReadLine();
    }

    void EngineStopped()
    {
        dead = true;
        foreach (long id in new List<long>(pending.Keys))
            Fail(id, "本地进程已退出。请重开程序，先查询上一次操作的结果。");
    }

    void FromEngine(string msg)
    {
        try {
            var obj = json.DeserializeObject(msg) as Dictionary<string,object>;
            long id = Convert.ToInt64(obj["id"]);
            if (pending.ContainsKey(id)) Respond(id, msg);
        } catch { EngineStopped(); }
    }

    void Respond(long id, string msg)
    {
        pending.Remove(id);
        if (!closing && IsPage(view.CoreWebView2.Source)) view.CoreWebView2.PostWebMessageAsJson(msg);
    }

    void Success(long id, object value)
    {
        Respond(id, json.Serialize(new { id = id, ok = true, result = value }));
    }

    void Fail(long id, string message)
    {
        Respond(id, json.Serialize(new { id = id, ok = false, error = message }));
    }

    async void Receive(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (closing || !IsPage(e.Source) || !IsPage(view.CoreWebView2.Source)) return;
        long id = -1;
        try {
            string raw = e.WebMessageAsJson;
            if (raw.Length > 524288) return;
            var request = json.DeserializeObject(raw) as Dictionary<string,object>;
            if (request == null || !(request["id"] is int || request["id"] is long)) return;
            id = Convert.ToInt64(request["id"]);
            if (id < 0 || pending.ContainsKey(id)) return;
            var action = request["action"] as string;
            var data = request["data"] as Dictionary<string,object>;
            if (String.IsNullOrEmpty(action) || data == null) { Fail(id,"无效的操作参数。"); return; }
            if (action == "pickFolder") {
                // The native picker runs a modal message loop; leave the WebView callback first.
                await Task.Yield();
                if (!closing) Success(id, new { path = Folder.Pick(Handle) });
            } else if (action == "copy") {
                string text = data["text"] as string;
                if (String.IsNullOrEmpty(text)) { Fail(id,"没有可复制的内容。"); return; }
                Clipboard.SetText(text, TextDataFormat.UnicodeText);
                Success(id, new { ok = true });
            } else if (action == "openUrl") {
                string url = data["url"] as string;
                const string Updates = "https://github.com/zhouzhangning/Ky_Auto_Platform/releases/latest";
                if (String.IsNullOrEmpty(url) || (url != Updates && !GitHub.IsMatch(url))) {
                    Fail(id, "仅可打开合法的 GitHub 仓库、审核和工作流地址。"); return;
                }
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
                Success(id, new { ok = true });
            } else {
                if (dead || input == null) { Fail(id,"本地进程已退出，请重新启动。"); return; }
                pending[id] = action;
                await writeLock.WaitAsync();
                try {
                    if (!closing) await input.WriteLineAsync(json.Serialize(new { id = id, action = action, data = data }));
                } finally { writeLock.Release(); }
            }
        } catch {
            if (!closing && id >= 0) Fail(id,"操作未完成，请检查本地权限或重新查询状态。");
        }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (!offscreen && e.CloseReason == CloseReason.UserClosing &&
            (pending.ContainsValue("submit") || pending.ContainsValue("start"))) {
            MessageBox.Show(this,"任务正在写入，请等待本次提交或工作区创建完成后再关闭。", Text,
                MessageBoxButtons.OK, MessageBoxIcon.Information);
            e.Cancel = true;
            return;
        }
        closing = true;
        if (wake != null) wake.Unregister(null);
        if (stopWait != null) stopWait.Unregister(null);
        if (testStop != null) testStop.Dispose();
        if (input != null) try { input.Close(); } catch { }
        engine.Dispose();
        base.OnFormClosing(e);
    }
}
