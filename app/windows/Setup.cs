using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Runtime.InteropServices;
using System.Windows.Forms;

internal static class Setup {
    static void Write(string text, ConsoleColor color, bool error = false) {
        bool enabled = !(error ? Console.IsErrorRedirected : Console.IsOutputRedirected)
            && Environment.GetEnvironmentVariable("NO_COLOR") == null
            && Environment.GetEnvironmentVariable("TERM") != "dumb";
        var previous = enabled ? Console.ForegroundColor : color;
        try {
            if (enabled) Console.ForegroundColor = color;
            (error ? Console.Error : Console.Out).WriteLine(text);
        } finally {
            if (enabled) Console.ForegroundColor = previous;
        }
    }

    [DllImport("kernel32.dll")] static extern bool AttachConsole(uint pid);
    [DllImport("kernel32.dll")] static extern bool AllocConsole();

    internal static readonly string Root = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "EkstreTakip");

    [STAThread]
    public static int Main(string[] args) {
        bool verify = args.Length == 1 && args[0] == "--verify";
        if (!verify && !Directory.Exists(Root) && !Directory.Exists(Root + ".previous")) {
            Application.EnableVisualStyles();
            using (var wizard = new Wizard()) {
                Application.Run(wizard);
                return wizard.Installed ? 0 : 1;
            }
        }
        // Keep interactive maintenance questions and --verify compatible with old versions.
        if (!AttachConsole(UInt32.MaxValue) && !verify) AllocConsole();
        if (!Console.IsOutputRedirected) Console.OutputEncoding = new UTF8Encoding(false);
        try {
            int code = Run(verify ? "verify" : "install", null, null);
            if (code == 0 || verify) return code;
        } catch (Exception e) {
            Write("Kurucu çalıştırılamadı. " + e.Message, ConsoleColor.Red, true);
        }
        if (!verify && !Console.IsInputRedirected) {
            Console.WriteLine("Kapatmak için Enter tuşuna basın.");
            Console.ReadLine();
        }
        return 1;
    }

    internal static int Run(string mode, byte[] credentials, Action<int> progress) {
        string stage = Path.Combine(Path.GetTempPath(), Path.GetRandomFileName());
        try {
            if (progress == null) {
                Write("Ekstre Takip   |   Windows x64   |   v" +
                    Assembly.GetExecutingAssembly().GetName().Version.ToString(3), ConsoleColor.Cyan);
                Write("Uygulama dosyaları hazırlanıyor…", ConsoleColor.Cyan);
            }
            Directory.CreateDirectory(stage);
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("bundle"))
            using (ZipArchive archive = new ZipArchive(stream, ZipArchiveMode.Read)) {
                archive.ExtractToDirectory(stage);
            }
            var start = new ProcessStartInfo(Path.Combine(stage, @"runtime\python.exe"),
                "-B -u -X utf8 -m app.windows.manage " + mode);
            start.UseShellExecute = false;
            start.WorkingDirectory = stage;
            if (credentials != null) {
                start.RedirectStandardInput = true;
                start.RedirectStandardOutput = true;
                start.StandardOutputEncoding = Encoding.UTF8;
                start.CreateNoWindow = true;
            }
            using (Process child = Process.Start(start)) {
                if (credentials != null) {
                    using (var pipe = child.StandardInput.BaseStream)
                        pipe.Write(credentials, 0, credentials.Length);
                    string line;
                    while ((line = child.StandardOutput.ReadLine()) != null) {
                        for (int i = 1; i <= 3; ++i)
                            if (line.Contains("[" + i + "/3]")) progress(i);
                    }
                }
                child.WaitForExit();
                return child.ExitCode;
            }
        } finally {
            try { if (Directory.Exists(stage)) Directory.Delete(stage, true); }
            catch (IOException) { Write("Geçici kurulum dizini temizlenemedi: " + stage, ConsoleColor.Yellow, true); }
        }
    }
}
