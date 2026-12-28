using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Principal;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Desktop {
    const string Title = "Ekstre Takip";
    const string AutoKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string RemoveKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\EkstreTakip";
    static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Exe = Application.ExecutablePath;
    static readonly string Name = @"Local\EkstreTakip-" + WindowsIdentity.GetCurrent().User.Value;
    static readonly string Startup = "\"" + Exe + "\" --startup";
    static readonly string Programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
    static readonly string Links = Path.Combine(Programs, Title);
    static Process server;
    static NotifyIcon tray;
    static string url;
    static bool opening;
    static bool closing;
    static int attempts;

    static void Link(string folder, string name, string arguments, bool remove) {
        string file = Path.Combine(folder, name + ".lnk");
        if (remove && !File.Exists(file)) return;
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link = shell.CreateShortcut(file);
        if (File.Exists(file) && !String.Equals(link.TargetPath, Exe, StringComparison.OrdinalIgnoreCase)) return;
        if (remove) {
            File.Delete(file);
        } else {
            link.TargetPath = Exe;
            link.WorkingDirectory = Root;
            link.Arguments = arguments;
            link.IconLocation = Exe + ",0";
            link.Save();
        }
    }

    static void Register(bool remove, bool first, string[] options) {
        if (!remove) Directory.CreateDirectory(Links);
        if (Directory.Exists(Links)) {
            Link(Links, Title, "", remove);
            Link(Links, "Bakım", "--maintenance", remove);
            if (remove && Directory.GetFileSystemEntries(Links).Length == 0) Directory.Delete(Links);
        }
        string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        bool desktopHandled = false;
        if (Directory.Exists(desktop)) {
            // Güncellemelerde kullanıcının kaldırdığı kısayolu yeniden oluşturma.
            try {
                using (var key = Registry.CurrentUser.OpenSubKey(RemoveKey)) {
                    if (remove || (first ? !Array.Exists(options, o => o == "--no-desktop") :
                        key == null || key.GetValue("DesktopLink") == null))
                        Link(desktop, Title, "", remove);
                }
                desktopHandled = true;
            } catch (Exception e) {
                if (!(e is IOException || e is UnauthorizedAccessException ||
                      e is System.Runtime.InteropServices.COMException)) throw;
                MessageBox.Show(remove ? "Masaüstü kısayolu kaldırılamadı." :
                    "Masaüstüne yazılamadı. Ekstre Takip'i Başlat menüsünden açabilirsiniz.", Title);
            }
        }
        using (var key = Registry.CurrentUser.CreateSubKey(AutoKey)) {
            if (remove && (string)key.GetValue("EkstreTakip") == Startup) key.DeleteValue("EkstreTakip", false);
            if (!remove && first && !Array.Exists(options, o => o == "--no-startup"))
                key.SetValue("EkstreTakip", Startup);
        }
        if (remove) {
            using (var key = Registry.CurrentUser.OpenSubKey(RemoveKey)) {
                if (key == null || (string)key.GetValue("InstallLocation") != Root) return;
            }
            Registry.CurrentUser.DeleteSubKey(RemoveKey, false);
        } else {
            using (var key = Registry.CurrentUser.CreateSubKey(RemoveKey)) {
                key.SetValue("DisplayName", Title);
                if (desktopHandled) key.SetValue("DesktopLink", 1);
                key.SetValue("DisplayVersion", Assembly.GetExecutingAssembly().GetName().Version.ToString(3));
                key.SetValue("DisplayIcon", Exe);
                key.SetValue("InstallLocation", Root);
                key.SetValue("UninstallString", "\"" + Exe + "\" --uninstall");
                key.SetValue("NoModify", 1);
                key.SetValue("NoRepair", 1);
            }
        }
    }

    // Bakım için kurulu Python ortamına veya uygulama dosyalarına başvurma.
    static void Maintenance(string mode) {
        string expected = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "EkstreTakip");
        if (!String.Equals(Root.TrimEnd('\\'), expected, StringComparison.OrdinalIgnoreCase) ||
            !String.Equals(Environment.GetEnvironmentVariable("LOCALAPPDATA"), Path.GetDirectoryName(expected), StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Kurulum dizini doğrulanamadı.");
        string dir = Path.Combine(Path.GetTempPath(), "EkstreBakim-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("maintenance"))
        using (var archive = new ZipArchive(stream, ZipArchiveMode.Read))
            archive.ExtractToDirectory(dir);
        File.WriteAllText(Path.Combine(dir,"python314._pth"), "python314.zip\n.\n");
        const string script = @"$p=(Get-Location).ProviderPath; try { & .\python.exe -B manage.py ";
        const string cleanup = @" } finally {
            Set-Location -LiteralPath $env:SystemRoot
            if ((Split-Path -Parent $p) -eq [IO.Path]::GetTempPath().TrimEnd('\') -and
                (Split-Path -Leaf $p) -match '^EkstreBakim-[0-9a-f]{32}$') {
                Remove-Item -LiteralPath $p -Recurse -Force
            }
        }";
        var info = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe"),
            "-NoProfile -NoLogo -Command \"" + script + mode + cleanup + "\"");
        info.WorkingDirectory = dir;
        info.UseShellExecute = false;
        Process.Start(info);
    }

    static void Browse() {
        if (url == null) { opening = true; return; }
        opening = false;
        Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
    }

    static void Start() {
        url = null;
        attempts = 0;
        tray.Text = Title + " • Başlatılıyor";
        string port = Path.Combine(Root, ".port");
        if (File.Exists(port)) File.Delete(port);
        var info = new ProcessStartInfo(Path.Combine(Root, @"runtime\python.exe"), "-B -m app.windows.server");
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.RedirectStandardInput = true;
        info.RedirectStandardOutput = true;
        info.RedirectStandardError = true;
        info.WorkingDirectory = Root;
        server = Process.Start(info);
        server.BeginOutputReadLine();
        server.BeginErrorReadLine();
    }

    static bool Stop() {
        if (server == null || server.HasExited) return true;
        server.StandardInput.Close();
        if (server.WaitForExit(20000)) return true;
        MessageBox.Show("İşlem sürüyor. Biraz sonra tekrar deneyin.",Title);
        return false;
    }

    static void Quit() {
        if (!closing && Stop()) { closing = true; Application.Exit(); }
    }

    static void RunTray(bool show, EventWaitHandle open, EventWaitHandle stop) {
        opening = show;
        var menu = new ContextMenuStrip();
        menu.Items.Add("Uygulamayı aç", null, (s,e) => Browse());
        menu.Items.Add("Güncellemeleri kontrol et", null, (s,e) => Maintenance("check"));
        menu.Items.Add("Bakım menüsü", null, (s,e) => Maintenance("menu"));
        menu.Items.Add(new ToolStripSeparator());
        var auto = new ToolStripMenuItem("Windows ile başlat") { CheckOnClick = true };
        using (var key = Registry.CurrentUser.CreateSubKey(AutoKey))
            auto.Checked = (string)key.GetValue("EkstreTakip") == Startup;
        auto.Click += (s,e) => {
            using (var key = Registry.CurrentUser.CreateSubKey(AutoKey)) {
                if (auto.Checked) key.SetValue("EkstreTakip", Startup);
                else key.DeleteValue("EkstreTakip", false);
            }
        };
        menu.Items.Add(auto);
        menu.Items.Add("Yeniden başlat", null, (s,e) => { if (Stop()) Start(); });
        menu.Items.Add("Çıkış", null, (s,e) => Quit());
        using (tray = new NotifyIcon { Icon = Icon.ExtractAssociatedIcon(Exe), Text = Title,
                                      ContextMenuStrip = menu, Visible = true })
        using (var timer = new System.Windows.Forms.Timer { Interval = 400 }) {
            tray.DoubleClick += (s,e) => Browse();
            Start();
            timer.Tick += (s,e) => {
                if (closing) return;
                if (stop.WaitOne(0)) { Quit(); return; }
                if (server.HasExited || (url == null && ++attempts > 150)) {
                    timer.Stop();
                    if (!File.Exists(Path.Combine(Root, @"app\defaults\settings.json")))
                        MessageBox.Show("Yapılandırma hatası\n\napp/defaults/settings.json dosyası bulunamadı.\n\n" +
                            "Lütfen uygulama kurulumunu onarın veya\naynı sürümün yapılandırma dosyasını geri yükleyin.", Title);
                    else
                        MessageBox.Show("Başlatma hatası. Başlat menüsünden Ekstre Takip → Bakım → Sistem kontrolü seçin.", Title);
                    Quit();
                    return;
                }
                if (url == null) {
                    int port;
                    string path = Path.Combine(Root,".port");
                    if (File.Exists(path) && Int32.TryParse(File.ReadAllText(path), out port) && port > 0 && port <= 65535) {
                        url = "http://127.0.0.1:" + port;
                        tray.Text = Title + " • Çalışıyor";
                        if (opening) Browse();
                    }
                }
                if (open.WaitOne(0)) Browse();
            };
            timer.Start();
            Application.Run();
            tray.Visible = false;
        }
    }

    [STAThread]
    public static int Main(string[] args) {
        string arg = args.Length > 0 ? args[0] : "";
        try {
            if (arg == "--register" || arg == "--refresh" || arg == "--unregister") {
                Register(arg == "--unregister", arg == "--register", args); return 0;
            }
            if (arg == "--maintenance" || arg == "--uninstall") {
                Maintenance(arg == "--uninstall" ? "uninstall" : "menu"); return 0;
            }
            Application.EnableVisualStyles();
            bool first;
            using (var mutex = new Mutex(true, Name, out first))
            using (var open = new EventWaitHandle(false,EventResetMode.AutoReset,Name+"-open"))
            using (var stop = new EventWaitHandle(false,EventResetMode.AutoReset,Name+"-stop")) {
                if (arg == "--stop") {
                    if (!first) {
                        stop.Set();
                        try { if (!mutex.WaitOne(30000)) return 2; } catch (AbandonedMutexException) {}
                    }
                    return 0;
                }
                if (!first) { if (arg != "--startup") open.Set(); return 0; }
                if (File.Exists(Path.Combine(Root,".maintenance"))) return 3;
                RunTray(arg != "--startup",open,stop);
            }
            return 0;
        } catch (Exception e) {
            if (arg != "--stop") MessageBox.Show("İşlem tamamlanamadı. " + e.Message,Title);
            return 1;
        } finally {
            if (server != null && !server.HasExited) server.StandardInput.Close();
        }
    }
}
