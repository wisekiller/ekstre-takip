using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;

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

    public static int Main(string[] args) {
        Console.OutputEncoding = new UTF8Encoding(false);
        bool verify = args.Length == 1 && args[0] == "--verify";
        string stage = Path.Combine(Path.GetTempPath(), Path.GetRandomFileName());
        try {
            Write("Ekstre Takip   |   Windows x64   |   v" +
                  Assembly.GetExecutingAssembly().GetName().Version.ToString(3), ConsoleColor.Cyan);
            Write("--------------------------------------------------", ConsoleColor.DarkCyan);
            Write("Uygulama dosyaları hazırlanıyor…", ConsoleColor.Cyan);
            Directory.CreateDirectory(stage);
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("bundle"))
            using (ZipArchive archive = new ZipArchive(stream, ZipArchiveMode.Read)) {
                archive.ExtractToDirectory(stage);
            }
            var start = new ProcessStartInfo(Path.Combine(stage, @"runtime\python.exe"),
                "-B -m app.windows.manage " + (verify ? "verify" : "install"));
            start.UseShellExecute = false;
            start.WorkingDirectory = stage;
            using (Process child = Process.Start(start)) {
                child.WaitForExit();
                if (child.ExitCode == 0 || verify) return child.ExitCode;
            }
        } catch (Exception e) {
            Write("Kurucu çalıştırılamadı. " + e.Message, ConsoleColor.Red, true);
        } finally {
            try { if (Directory.Exists(stage)) Directory.Delete(stage, true); }
            catch (IOException) { Write("Geçici kurulum dizini temizlenemedi: " + stage, ConsoleColor.Yellow, true); }
        }
        if (!verify && !Console.IsInputRedirected) {
            Console.WriteLine("Kapatmak için Enter tuşuna basın.");
            Console.ReadLine();
        }
        return 1;
    }
}
