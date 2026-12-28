using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

// Only new installs enter this form. Never place the password in a process argument.
internal sealed class Wizard : Form {
    static readonly Color Ink = Color.FromArgb(32, 48, 72);
    static readonly Color Accent = Color.FromArgb(31, 99, 190);
    readonly Panel page = new Panel { Dock = DockStyle.Fill, AutoScroll = true };
    readonly Button next = new Button();
    readonly Button back = new Button();
    readonly TextBox username = new TextBox { MaxLength = 64 };
    readonly TextBox password = new TextBox { MaxLength = 1024, UseSystemPasswordChar = true };
    readonly TextBox repeat = new TextBox { MaxLength = 1024, UseSystemPasswordChar = true };
    readonly CheckBox startup = new CheckBox { Text = "Windows ile başlat", Checked = true };
    readonly CheckBox desktop = new CheckBox { Text = "Masaüstü kısayolu oluştur", Checked = true };
    readonly CheckBox launch = new CheckBox { Text = "Ekstre Takip’i şimdi aç", Checked = true };
    bool busy;
    public bool Installed { get; private set; }

    public Wizard() {
        Text = "Ekstre Takip  •  Kurulum";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Segoe UI", 10);
        BackColor = Color.White;
        ForeColor = Ink;
        StartPosition = FormStartPosition.CenterScreen;
        MaximizeBox = false;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        ClientSize = new Size(510, 552);
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        var header = new Label {
            Text = "     Ekstre Takip     /     v" + Assembly.GetExecutingAssembly().GetName().Version.ToString(3),
            Font = new Font(Font, FontStyle.Bold), ForeColor = Color.White, BackColor = Ink,
            Dock = DockStyle.Top, Height = 54, TextAlign = ContentAlignment.MiddleLeft
        };
        var footer = new Panel { Dock = DockStyle.Bottom, Height = 70, BackColor = Color.FromArgb(242,245,249) };
        back.SetBounds(196, 14, 100, 40);
        next.SetBounds(308, 14, 172, 40);
        next.FlatStyle = FlatStyle.Flat;
        next.FlatAppearance.BorderSize = 0;
        next.BackColor = Accent;
        next.ForeColor = Color.White;
        footer.Controls.AddRange(new Control[]{ back, next });
        Controls.AddRange(new Control[]{ page, footer, header });
        AcceptButton = next;
        CancelButton = back;
        FormClosing += (s, e) => { if (busy) e.Cancel = true; };
        back.Click += (s, e) => { if (back.Text == "Geri") Welcome(); else Close(); };
        next.Click += Advance;
        Welcome();
    }

    void Add(Control control, int y, int height = 27) {
        control.SetBounds(30, y, 450, height);
        page.Controls.Add(control);
    }

    Label Copy(string text, int y, int height = 26) {
        var label = new Label { Text = text, UseMnemonic = false };
        Add(label, y, height);
        return label;
    }

    void Step(string title, string action, string previous) {
        page.Controls.Clear();
        Copy(title, 24, 42).Font = new Font("Segoe UI", 15, FontStyle.Bold);
        next.Text = action;
        next.Enabled = action != "";
        back.Text = previous;
        back.Visible = previous != "";
    }

    void Welcome() {
        Step("Ekstre Takip’e hoş geldiniz", "Devam et", "İptal");
        Copy("Kredi kartı ekstrelerinizi bu bilgisayarda saklayın, ödeme tarihlerini ve borçlarınızı takip edin.", 88, 66);
        Copy("Kurulum konumu", 176).ForeColor = Accent;
        Copy(Setup.Root, 206, 72);
        Copy("Kurulumdan sonra panelden Gemini API anahtarınızı ekleyin. Analiz için ekstre metni Gemini’ye gönderilir.", 294, 85);
        if (!Environment.Is64BitOperatingSystem || Environment.OSVersion.Platform != PlatformID.Win32NT) {
            Copy("64 bit Windows gerekiyor.", 385).ForeColor = Color.Firebrick;
            next.Enabled = false;
        }
    }

    void Account() {
        Step("Yönetici hesabınızı oluşturun", "Kurulumu başlat", "Geri");
        Copy("Kullanıcı adı", 72);
        Add(username, 99);
        Copy("Şifre", 137);
        Add(password, 164);
        Copy("Şifre tekrar", 202);
        Add(repeat, 229);
        var show = new CheckBox { Text = "Şifreleri göster" };
        show.CheckedChanged += (s, e) => password.UseSystemPasswordChar = repeat.UseSystemPasswordChar = !show.Checked;
        Add(show, 262);
        Copy("En az " + Policy.Minimum + " karakter kullanın. İki şifre aynı olmalı.", 297, 38);
        Add(startup, 344);
        Add(desktop, 377);
        username.Focus();
    }

    bool ValidAccount() {
        if (!Regex.IsMatch(username.Text.Trim(), @"\A[A-Za-z0-9_.-]{3,64}\z")) {
            MessageBox.Show(this, "Kullanıcı adı için 3–64 karakter kullanın. İngilizce harf, rakam, nokta, tire ve alt çizgi geçerlidir.", Text);
            username.Focus();
            return false;
        }
        if (String.IsNullOrWhiteSpace(password.Text) ||
            Regex.Replace(password.Text, @"[\uD800-\uDBFF][\uDC00-\uDFFF]", "x").Length < Policy.Minimum) {
            MessageBox.Show(this, "Şifre en az " + Policy.Minimum + " karakter olmalı ve yalnızca boşluk içermemeli.", Text);
            password.Focus();
            return false;
        }
        if (password.Text != repeat.Text) {
            MessageBox.Show(this, "Şifreler eşleşmiyor.", Text);
            repeat.Focus();
            return false;
        }
        return true;
    }

    async void Advance(object sender, EventArgs e) {
        if (busy) return;
        if (Installed) {
            if (launch.Checked) {
                try {
                    Process.Start(new ProcessStartInfo(Path.Combine(Setup.Root, "EkstreTakip.exe")) { WorkingDirectory = Setup.Root });
                } catch (Exception) {
                    MessageBox.Show(this, "Ekstre Takip’i Başlat menüsünden açabilirsiniz.", Text);
                }
            }
            Close();
            return;
        }
        if (!page.Contains(username)) { Account(); return; }
        if (!ValidAccount()) return;
        busy = true;
        var credentials = Encoding.UTF8.GetBytes(username.Text.Trim() + "\n" + password.Text);
        password.Clear();
        repeat.Clear();
        password.UseSystemPasswordChar = repeat.UseSystemPasswordChar = true;
        string mode = "install-wizard" + (startup.Checked ? "" : " --no-startup") + (desktop.Checked ? "" : " --no-desktop");
        Step("Ekstre Takip kuruluyor", "", "");
        var steps = new [] { "Dosyalar hazırlanıyor…", "PDF ve OCR bileşenleri kontrol ediliyor…", "Yönetici hesabı oluşturuluyor…", "Son kontroller yapılıyor…" };
        var status = Copy(steps[0], 105, 60);
        var progress = new ProgressBar { Maximum = 4 };
        Add(progress, 173, 12);
        var reporter = (IProgress<int>)new Progress<int>(i => { status.Text = steps[i]; progress.Value = i; });
        try {
            Installed = await Task.Run(() => Setup.Run(mode, credentials, reporter.Report)) == 0;
        } catch (Exception) {
            Installed = false;
        } finally {
            Array.Clear(credentials, 0, credentials.Length);
            busy = false;
        }
        if (Installed) {
            Step("Kurulum tamamlandı", "Tamamla", "");
            Copy("Ekstre Takip kullanıma hazır. Yönetici hesabınızla oturum açın.", 104, 60);
            Add(launch, 185);
        } else {
            Step("Kurulum tamamlanamadı", "Tekrar dene", "Kapat");
            Copy(status.Text.TrimEnd('…') + " adımında işlem durdu. Disk alanını, dosya izinlerini ve mevcut kurulumunuzu kontrol edin.", 98, 112);
            next.Enabled = !Directory.Exists(Setup.Root);
        }
    }
}
