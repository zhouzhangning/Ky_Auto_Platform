using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal static class Launcher
{
    static readonly Assembly Pack = Assembly.GetExecutingAssembly();

    static string ResolveDirectory(string name, string fallback)
    {
        string s = Environment.GetEnvironmentVariable(name);
        if (String.IsNullOrEmpty(s)) return Path.GetFullPath(fallback);
        if (!Path.IsPathRooted(s) || Path.GetPathRoot(s).Length < 3)
            throw new InvalidOperationException(name + " 需要完整的绝对路径。");
        return Path.GetFullPath(s);
    }

    static string Hash(Stream stream)
    {
        using (var algorithm = SHA256.Create())
            return BitConverter.ToString(algorithm.ComputeHash(stream)).Replace("-", "");
    }

    static Dictionary<string,string> Inventory(out string release)
    {
        var files = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        using (var source = Pack.GetManifestResourceStream("checksums")) {
            release = Hash(source).Substring(0, 24);
            source.Position = 0;
            using (var reader = new StreamReader(source, Encoding.UTF8)) {
                string line;
                while ((line = reader.ReadLine()) != null)
                    files.Add(line.Substring(65).Replace('/', '\\'), line.Substring(0, 64));
            }
        }
        return files;
    }

    static bool ValidDirectory(string root, Dictionary<string,string> files)
    {
        if (!Directory.Exists(root)) return false;
        var pending = new Stack<string>();
        pending.Push(root);
        int count = 0;
        while (pending.Count > 0) {
            string directory = pending.Pop();
            if ((File.GetAttributes(directory) & FileAttributes.ReparsePoint) != 0) return false;
            foreach (string sub in Directory.GetDirectories(directory)) pending.Push(sub);
            foreach (string path in Directory.GetFiles(directory)) {
                string expected;
                if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0 ||
                    !files.TryGetValue(path.Substring(root.Length+1), out expected)) return false;
                using (var file = File.OpenRead(path))
                    if (Hash(file) != expected) return false;
                ++count;
            }
        }
        return count == files.Count;
    }

    // Runtime contains binaries and UI only. User records never live in an extraction folder.
    static string Install(string cache)
    {
        string release;
        var manifest = Inventory(out release);
        string versions = Path.Combine(cache, "versions");
        Directory.CreateDirectory(versions);
        string destination = Path.Combine(versions, release);
        int suffix = 0;
        while (Directory.Exists(destination)) {
            if (ValidDirectory(destination, manifest)) return destination;
            destination = Path.Combine(versions, release + "-" + (++suffix));
        }
        string stage = Path.Combine(versions, ".prepare-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        using (var src = Pack.GetManifestResourceStream("bundle"))
        using (var zip = new ZipArchive(src, ZipArchiveMode.Read)) {
            foreach (var e in zip.Entries) {
                if (e.Name.Length == 0) continue;
                string rel = e.FullName.Replace('/', '\\');
                string filename = Path.GetFullPath(Path.Combine(stage, rel));
                if (!manifest.ContainsKey(rel) || !filename.StartsWith(stage + "\\", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("安装内容与清单不符。");
                Directory.CreateDirectory(Path.GetDirectoryName(filename));
                using (var input = e.Open())
                using (var output = new FileStream(filename, FileMode.CreateNew, FileAccess.Write))
                    input.CopyTo(output);
            }
        }
        if (!ValidDirectory(stage, manifest)) throw new InvalidDataException("程序文件校验失败，请重新获取原始程序。");
        Directory.Move(stage, destination);
        return destination;
    }

    [STAThread]
    public static int Main()
    {
        try {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            string home = ResolveDirectory("SHIP_HOME", AppDomain.CurrentDomain.BaseDirectory);
            string cache = ResolveDirectory("RELAY_CACHE", Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Relay"));
            bool hidden = Environment.GetEnvironmentVariable("RELAY_TEST_OFFSCREEN") == "1" &&
                !String.IsNullOrEmpty(Environment.GetEnvironmentVariable("SHIP_HOME")) &&
                !String.IsNullOrEmpty(Environment.GetEnvironmentVariable("RELAY_CACHE"));
            Directory.CreateDirectory(home);
            Directory.CreateDirectory(cache);
            string id;
            using (var s = new MemoryStream(Encoding.UTF8.GetBytes(cache.ToUpperInvariant())))
                id = Hash(s).Substring(0, 24);
            bool first;
            using (var single = new Mutex(true, @"Local\RelayDesktop-" + id, out first)) {
                if (!first) {
                    using (var signal = EventWaitHandle.OpenExisting(@"Local\ShowRelay-" + id)) signal.Set();
                    return 0;
                }
                using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\ShowRelay-" + id)) {
                    string runtime = Install(cache);
                    var asm = Assembly.LoadFrom(Path.Combine(runtime, "RelayShell.dll"));
                    asm.GetType("RelayWindow").GetMethod("Run").Invoke(null, new object[] {
                        home, cache, runtime, signal, hidden
                    });
                }
            }
            return 0;
        } catch (Exception ex) {
            MessageBox.Show("发布助手启动失败。\r\n" + ex.GetBaseException().Message,
                "发布助手 · Relay", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
