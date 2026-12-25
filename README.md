# Ekstre Takip

[Read in English ↓](#english)

Ekstre Takip, farklı bankalara ait kredi kartı ekstrelerini tek panelde toplar. Aylık borçlarını, yaptığın ödemeleri ve yaklaşan son ödeme tarihlerini Windows bilgisayarında veya kendi Linux sunucunda takip edebilirsin.

[Windows kurulumu](#windows) · [Linux kurulumu](#linux) · [İlk kullanım](#ilk-kullanim) · [Bakım ve yedekleme](#bakim) · [Lisans](#lisans)

## Özellikler

- PDF yükleme, Gmail'den otomatik ekstre alma ve taranmış belgeler için Türkçe OCR
- Gemini ile ekstre analizi, eksik bilgileri inceleme ve elle düzeltme
- Kart ve kart sahibi yönetimi, dönem karşılaştırması ve ödeme takibi
- Yaklaşan son ödeme tarihleri ve geciken ekstreler için Telegram bildirimleri
- Her kullanıcı için ayrı ekstre arşivi ve kullanıcıya özel yükleme izinleri

## Kurulumdan önce

Ekstre analizi için bir Gemini API anahtarı gerekir. Gmail ve Telegram bağlantıları isteğe bağlıdır.

**Veri gizliliği.** PDF arşivi ve veritabanları kurulumun yapıldığı cihazda tutulur. Analiz sırasında kişisel ve finansal bilgiler içerebilen ekstre metni Gemini API'ye gönderilir. Telegram bildirimlerini açarsan bildirim içeriği de Telegram'a iletilir.

Kurulum dosyalarını [GitHub Releases](https://github.com/wisekiller/ekstre-takip/releases) sayfasından veya aşağıdaki bağlantılardan indirebilirsin.

<a id="windows"></a>

## Windows kurulumu

1. Windows 10/11 x64 için [Ekstre-Takip-Kurulum.exe](https://github.com/wisekiller/ekstre-takip/releases/latest/download/Ekstre-Takip-Kurulum.exe) dosyasını indir ve çift tıkla.
2. Açılan pencerede yönetici adını ve en az 10 karakterlik parolanı belirle.
3. Kurulum tamamlandığında tarayıcı otomatik açılır. Daha sonra masaüstündeki **Ekstre Takip** kısayoluyla veya Başlat menüsünden panele dönebilirsin.

Uygulamaya yalnızca bu bilgisayardan erişebilirsin. Saatin yanındaki simgeye sağ tıklayarak otomatik başlatmayı kapatabilir, bakım menüsüne girebilir veya uygulamadan çıkabilirsin. Bilgisayar kapalıyken veya uykudayken tarama ve bildirimler çalışmaz.


<a id="linux"></a>

## Linux kurulumu

Debian 12 veya üzeri gerekir. Kurulum ve uygulama servisi `root` hesabıyla çalışır. Farklı bir hesap kullanacaksan servis ve dosya izinlerini buna göre düzenle.

```bash
curl -fL https://github.com/wisekiller/ekstre-takip/releases/latest/download/install.sh -o install.sh
bash install.sh
```

Yönetici adını ve en az 10 karakterlik parolanı belirle. Kurucu gerekli paketleri ve servisleri hazırlar. Kurulum sonunda gösterilen adresi aynı ağdaki bir tarayıcıda aç.

<a id="ilk-kullanim"></a>

## İlk kullanım

1. Yönetici hesabınla giriş yap.
2. **Ayarlar → Entegrasyonlar** bölümünde **Gemini API anahtarı** yanındaki bilgi simgesine tıklayarak Google AI Studio’yu aç.
3. Oluşturduğun anahtarı uygulamaya dönüp kaydet.
4. **Ekstre Yükle** menüsünden ilk PDF’ni yükle.
5. İşlem tamamlandığında kartı, borç tutarını ve son ödeme tarihini ekstreyle karşılaştır. Eksik veya hatalı alanları panelden düzeltebilirsin.

E-posta taraması veya bildirimler için **Entegrasyonlar** bölümünden Gmail ve Telegram bağlantılarını yapılandır.

## Yapılandırma

- Windows’ta `%LOCALAPPDATA%\EkstreTakip\.env` dosyasını düzenle ve sistem tepsisinden **Yeniden başlat** seçeneğini kullan.
- Linux’ta `/opt/ekstre-takip/.env` dosyasını düzenle ve `systemctl restart ekstre` çalıştır.

| Ayar | Açıklama |
| --- | --- |
| `APP_USER` | Kurulumda belirlediğin yönetici adı |
| `HTTPS` | Yeni kurulumda `false` |
| `GEMINI_MODEL` | Tüm kullanıcılar için ortak model. Başlangıç değeri `gemini-3.5-flash-lite` |
| `TELEGRAM_WEBHOOK_URL` | Gelen Telegram mesajları için webhook adresi |

Otomatik oluşturulan `SECRET_KEY` ve `INTEGRATION_ENCRYPTION_KEY` değerlerini değiştirme.

### Linux’ta HTTPS

HTTP bağlantısı şifrelenmez. Yalnızca güvendiğin yerel ağda kullan. İnternet erişimi için aynı sunucudaki Cloudflare Tunnel veya HTTPS sunan ters vekili `http://127.0.0.1:8000` hedefine yönlendir. HTTPS adresini doğruladıktan sonra `.env` içinde `HTTPS=true` yap.

<a id="bakim"></a>

## Bakım ve yedekleme

### Linux için tek seferlik geçiş (v1.2.5 ve öncesi)

Depo adı değiştiği için eski `update.sh` sürüm sorgusunda “Beklenmeyen indirme adresi” hatası verebilir. **Root olarak uygulamanın kurulu olduğu dizinde** (örneğin `/opt/ekstre-takip` veya `/opt/kredi-ekstre`) aşağıdaki komutu çalıştırın.

```bash
bash -c "$(sed 's|/repos/wisekiller/esktre-takip|/repositories/1502371158|g' ./update.sh)" ./update.sh
```

Menüde **GitHub'dan güncelle** seçeneğini seçin (v1.2.4 ve v1.2.5’te **1**, daha eski sürümlerde **2**). Değişiklikleri inceleyip güncellemeyi onaylayın.

Komut, kurulu betiğin GitHub adresini yalnızca bu çalıştırma için bellekte değiştirir. Güncelleme tamamlanınca tekrar `bash update.sh` kullanabilirsiniz. İptal ederseniz geçiş komutunu yeniden çalıştırın. Windows’ta ve v1.2.6 veya daha yeni Linux kurulumlarında bu işlem gerekmez.

### Bakım menüsü

**Windows** üzerinde sistem tepsisindeki Ekstre Takip simgesine sağ tıkla ve **Bakım menüsü** seçeneğini aç.

**Linux** üzerinde bakım menüsünü şu komutlarla aç.

```bash
cd /opt/ekstre-takip
bash update.sh
```

Windows ve Linux bakım menüsü açıldığında GitHub’daki son kararlı sürümü kontrol eder. Güncelleme kendiliğinden kurulmaz. GitHub’a erişilemese de diğer menü seçenekleri çalışır.

| Seçim | İşlem |
| --- | --- |
| 1 | GitHub’dan güncelle, aynı sürümde uygulamayı onar veya bağlantıyı yeniden dene |
| 2 | Yedekten geri yükle |
| 3 | Sistem kontrolü |
| 4 | Uygulamayı kaldır (`KALDIR` onayı gerekir) |
| 0 | Çıkış |

**Onarım ve yerel değişiklikler.** İlk seçenek kurulu sürümün GitHub paketini indirir. Windows’ta `app/`, `runtime/` ve `EkstreTakip.exe` dosyalarını SHA-256 ile karşılaştırır. Linux’ta `app/` ve `update.sh` dosyalarını karşılaştırır ve Python paketlerini kontrol eder. Onarımda eksikleri tamamlayıp değişikliklerini koruyabilirsin. Paket farkı varsa Python ortamı da yenilenir. Değiştirilmiş dosyaların üzerine yazılabilmesi için güncellemede ve onarımda `ONAYLA` yazman gerekir. Eklediğin dosyalar korunur. Yeni sürümle yol çakışırsa işlem durur. Kurulu sürüm doğrulanamazsa veya orijinal paketi indirilemezse dosyalar değiştirilmez.

**Linux’ta kurtarma.** Yarım kalan işlem uyarısı alırsan kurulum dizininde `bash update.sh --recover` çalıştır. Temel dosyaları eksik bir kurulumun `partial_` arşivi ayrı saklanır. Menüden geri yüklenemez ve son iki otomatik yedeğin yerini almaz.

Güncelleme öncesinde otomatik yedek alınır. Son iki yedek Windows’ta `%LOCALAPPDATA%\EkstreTakip-Backups`, Linux’ta `/opt/ekstre-takip-backups/` dizininde saklanır.

**Yedekler şifrelenmez.** Ayarlar, güvenlik anahtarları, veritabanları ve belgeler aynı arşivde bulunabilir. Yedek dizinine erişimi sınırla ve arşivleri paylaşma.

<a id="lisans"></a>

## Lisans

© 2026 wisekiller. Tüm hakları saklıdır. Kaynak kodu incelemeye açıktır. Projenin özgün içeriği için ek kullanım veya dağıtım izni verilmez.

[Hak bildirimi ve üçüncü taraf lisans bilgileri (Türkçe / English)](LICENSE)

---

<details>
<summary><strong>English version</strong></summary>

<a id="english"></a>

## Ekstre Takip

Ekstre Takip brings credit card statements from different banks into one dashboard. Track your monthly balances, payments and upcoming due dates on a Windows PC or your own Linux server.

[Windows setup](#windows-en) · [Linux setup](#linux-en) · [Getting started](#getting-started) · [Maintenance and backups](#maintenance-en) · [License](#license-en)

### Features

- Upload PDFs, import statements automatically from Gmail and use Turkish OCR for scanned documents.
- Analyze statements with Gemini, review missing information and correct errors manually.
- Manage cards and cardholders, compare billing periods and track payments.
- Receive Telegram alerts for upcoming payment deadlines and late statements.
- Keep a separate statement archive for each user and control who can upload statements.

### Before you install

You need a Gemini API key to analyze statements. Gmail and Telegram integrations are optional.

**Data privacy.** The PDF archive and databases stay on the device where you install Ekstre Takip. During analysis, the app sends statement text to the Gemini API. This text may contain personal and financial information. If you enable Telegram notifications, the app also sends the notification content to Telegram.

Download the installers from [GitHub Releases](https://github.com/wisekiller/ekstre-takip/releases) or use the links below.

<a id="windows-en"></a>

### Windows setup

1. Download [Ekstre-Takip-Kurulum.exe](https://github.com/wisekiller/ekstre-takip/releases/latest/download/Ekstre-Takip-Kurulum.exe) for 64-bit Windows 10 or 11 and double-click it.
2. Choose an administrator username and a password of at least 10 characters.
3. Your browser opens automatically when installation finishes. To return to the dashboard later, use the **Ekstre Takip** desktop shortcut or the Start menu.

You can access the app only from this computer. Right-click the system tray icon next to the clock to disable automatic startup, open the maintenance menu or quit the app. Scans and notifications pause while the computer is asleep or turned off.

<a id="linux-en"></a>

### Linux setup

You need Debian 12 or later. The installer and the application service run as `root`. To use a different service account, adjust the systemd unit and file permissions accordingly.

```bash
curl -fL https://github.com/wisekiller/ekstre-takip/releases/latest/download/install.sh -o install.sh
bash install.sh
```

Choose an administrator username and a password of at least 10 characters. The installer sets up the required packages and services. When it finishes, open the displayed address in a browser on the same network.

<a id="getting-started"></a>

### Getting started

1. Sign in with your administrator account.
2. Go to **Ayarlar → Entegrasyonlar** (Settings → Integrations). Click the information icon next to **Gemini API anahtarı** (Gemini API key) to open Google AI Studio.
3. Create an API key, return to the app and save it.
4. Open **Ekstre Yükle** (Upload statement) and upload your first PDF.
5. Once processing finishes, check the card, balance and payment due date against the original statement. You can correct missing or inaccurate details in the dashboard.

To enable email scanning or notifications, configure Gmail and Telegram under **Entegrasyonlar** (Integrations).

### Configuration

- On Windows, edit `%LOCALAPPDATA%\EkstreTakip\.env` and select **Yeniden başlat** (Restart) from the system tray menu.
- On Linux, edit `/opt/ekstre-takip/.env` and run `systemctl restart ekstre`.

| Setting | Description |
| --- | --- |
| `APP_USER` | Administrator username chosen during setup |
| `HTTPS` | Defaults to `false` on a new installation |
| `GEMINI_MODEL` | Model shared by all users. Defaults to `gemini-3.5-flash-lite` |
| `TELEGRAM_WEBHOOK_URL` | Webhook URL for incoming Telegram messages |

Leave the automatically generated `SECRET_KEY` and `INTEGRATION_ENCRYPTION_KEY` values unchanged.

#### HTTPS on Linux

HTTP traffic is unencrypted. Use it only on a trusted local network. For internet access, configure Cloudflare Tunnel or an HTTPS reverse proxy on the same server to forward requests to `http://127.0.0.1:8000`. Verify that the HTTPS address works, then set `HTTPS=true` in `.env` and restart the service.

<a id="maintenance-en"></a>

### Maintenance and backups

#### One-time Linux migration (v1.2.5 and earlier)

After the repository rename, older versions of `update.sh` may report “Beklenmeyen indirme adresi” when checking for updates. **As root, run this command in the installation directory** (for example, `/opt/ekstre-takip` or `/opt/kredi-ekstre`).

```bash
bash -c "$(sed 's|/repos/wisekiller/esktre-takip|/repositories/1502371158|g' ./update.sh)" ./update.sh
```

Select **GitHub'dan güncelle** (option **1** in v1.2.4 and v1.2.5, **2** in earlier versions). Review the changes and confirm the update.

The command changes the installed script’s GitHub address in memory for this run only. After a successful update, use `bash update.sh` as usual. If you cancel, repeat the migration command. Windows and Linux installations running v1.2.6 or later need no migration.

#### Maintenance menu

On **Windows**, right-click the Ekstre Takip system tray icon and select **Bakım menüsü** (Maintenance menu).

On **Linux**, run the following commands to open the maintenance menu.

```bash
cd /opt/ekstre-takip
bash update.sh
```

The maintenance menu on Windows and Linux checks GitHub for the latest stable release when it opens. Updates require confirmation. Other menu options remain available offline.

| Option | Action |
| --- | --- |
| 1 | Update from GitHub, repair the current version or retry the connection |
| 2 | Restore from a backup |
| 3 | Run a system check |
| 4 | Uninstall the app (requires `KALDIR`) |
| 0 | Exit |

**Repair and local changes.** Option 1 downloads the installed release, then checks file integrity using SHA-256. Windows checks `app/`, `runtime/` and `EkstreTakip.exe`. Linux checks `app/`, `update.sh` and Python dependencies. You can restore missing files while keeping edits. The Python environment is rebuilt if dependencies differ. Both updates and repairs require typing `ONAYLA` to overwrite edits. Added files are preserved. Conflicting paths, an unknown installed version or an unavailable original package stop the operation.

**Recovery.** If maintenance was interrupted, run `bash update.sh --recover` from the installation directory. Archives of incomplete installations marked `partial_` are stored separately, cannot be restored from the menu and do not replace the two latest automatic backups.

The app creates a backup before each update. It keeps the two most recent backups in `%LOCALAPPDATA%\EkstreTakip-Backups` on Windows and `/opt/ekstre-takip-backups/` on Linux.

**Backups are not encrypted.** A single archive may contain settings, security keys, databases and documents. Restrict access to the backup directory and do not share the archives.

<a id="license-en"></a>

### License

© 2026 wisekiller. All rights reserved. The source code is available for review. No additional permission is granted to use or distribute the project's original content.

[Copyright and third-party notices (Türkçe / English)](LICENSE)

</details>
