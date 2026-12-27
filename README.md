# Ekstre Takip

Farklı bankalardaki kredi kartı ekstrelerini tek ekranda takip et. Aylık borçlarını, ödemelerini ve yaklaşan son ödeme tarihlerini kendi bilgisayarında veya sunucunda gör.

[Windows için indir](https://github.com/wisekiller/ekstre-takip/releases/latest/download/Ekstre-Takip-Kurulum.exe) · [Linux kurulumu](#linux) · [Yapılandırma](#yapilandirma) · [Güncelleme](#bakim) · [English](#english)

![Aylara göre kartlar, borçlar, son ödeme tarihleri ve ödeme durumları](https://github.com/user-attachments/assets/3df81a44-9bb1-4253-9b0f-44555c4fac61)

## Neler yapabilirsin?

- **Ekstrelerini topla.** PDF yükle veya Gmail’de seçtiğin klasörden otomatik al.
- **Bilgileri kontrol et.** Gemini’nin çıkardığı kart, tutar ve tarih bilgilerini incele, gerekirse düzelt.
- **Ödemelerini takip et.** Kart geçmişini karşılaştır, aylık ödemelerini ve banka dağılımını gör.
- **Hatırlatma al.** Yaklaşan ödeme tarihleri ve geciken ekstreler için Telegram bildirimlerini aç.

<details>
<summary><strong>Kart geçmişi ve istatistikleri göster</strong></summary>

**Kart geçmişi** · Banka adına tıklayarak seçtiğin kartın ekstre ve ödeme tutarlarını karşılaştır.

![Kart geçmişi ve aylık tutar grafiği](https://github.com/user-attachments/assets/5b870975-dd3c-4338-8028-ea2706bb4391)

**İstatistikler** · Yıl boyunca yaptığın ödemeleri ve ekstrelerinin bankalara göre dağılımını incele.

![Aylık ödemeler ve bankalara göre ekstre dağılımı](https://github.com/user-attachments/assets/f171595a-c980-4ca5-9cbd-1ee1ab2011cf)

</details>

*Ekran görüntülerindeki veriler örnektir.*

## Kurulum

Analiz için [Gemini API anahtarı](https://aistudio.google.com/apikey) gerekir. Gmail ve Telegram isteğe bağlıdır.

**Gizlilik** — PDF’ler ve veritabanları cihazında saklanır. Analiz sırasında kişisel ve finansal bilgiler içerebilen ekstre metni Gemini’ye gönderilir. Telegram bildirimlerini açarsan bildirim içeriği Telegram’a iletilir.

<a id="windows"></a>

### Windows 10 / 11 · x64

[Kurulum dosyasını indir](https://github.com/wisekiller/ekstre-takip/releases/latest/download/Ekstre-Takip-Kurulum.exe), çalıştır ve yönetici hesabını oluştur. Kurulum bitince panel tarayıcıda açılır.

Windows’ta panele yalnızca aynı bilgisayardan erişilir. Bilgisayar kapalıyken veya uykudayken tarama ve bildirimler durur.

<a id="linux"></a>

### Linux · Debian 12 ve üzeri

Kurulum ve servis `root` hesabıyla çalışır. Komutları çalışan bir systemd ortamında `root` olarak çalıştır.

```bash
curl -fL https://github.com/wisekiller/ekstre-takip/releases/latest/download/install.sh -o install.sh
bash install.sh
```

Yönetici hesabını oluştur ve kurulum sonunda gösterilen adresi aynı ağdaki bir tarayıcıda aç.

<a id="ilk-kullanim"></a>

## İlk ekstreni ekle

1. **Ayarlar → Entegrasyonlar** bölümünde Gemini API anahtarını kaydet.
2. **Ekstre Yükle** ile bir PDF seç veya Gmail bağlantısını açıp posta klasörünü belirle.
3. Kart numarasının son dört hanesini, borcu ve son ödeme tarihini ekstreyle karşılaştır.

<a id="yapilandirma"></a>

## Yapılandırma

Ayarları değiştirmek için işletim sistemine göre `.env` dosyasını düzenle, ardından uygulamayı yeniden başlat.

- **Windows** — `%LOCALAPPDATA%\EkstreTakip\.env` dosyasını kaydet. Sistem tepsisindeki Ekstre Takip simgesine sağ tıkla ve **Yeniden başlat** seçeneğini kullan.
- **Linux** — `/opt/ekstre-takip/.env` dosyasını kaydet. `root` olarak `systemctl restart ekstre` çalıştır.

| Ayar | Açıklama |
| --- | --- |
| `APP_USER` | Kurulumda belirlediğin yönetici adı. |
| `HTTPS` | Yeni kurulumlarda `false`. HTTPS erişimini doğruladıktan sonra `true` yap. |
| `GEMINI_MODEL` | Tüm kullanıcıların kullandığı model. Varsayılan değer `gemini-3.5-flash-lite`. |
| `TELEGRAM_WEBHOOK_URL` | Telegram’dan gelen mesajların iletileceği webhook adresi. |

**Önemli** — Otomatik oluşturulan `SECRET_KEY` ve `INTEGRATION_ENCRYPTION_KEY` değerlerini değiştirme.

### Linux’ta HTTPS

HTTP trafiği şifrelenmez. HTTP’yi yalnızca güvendiğin yerel ağda kullan. İnternetten erişim için şu adımları izle.

1. Aynı sunucuda çalışan Cloudflare Tunnel’ı veya HTTPS sunan bir ters vekili `http://127.0.0.1:8000` adresine yönlendir.
2. Panelin HTTPS adresinden açıldığını doğrula.
3. `.env` dosyasında `HTTPS=true` ayarını kaydet ve `systemctl restart ekstre` çalıştır.

Bu değişiklikten sonra kurucunun sağladığı yerel HTTP adresinden erişim kapanır.

<a id="bakim"></a>

## Güncelleme ve yedekleme

- **Windows** — Sistem tepsisindeki Ekstre Takip simgesine sağ tıkla ve **Bakım menüsü** seçeneğini aç.
- **Linux** — Kurulum dizininde `root` olarak `bash update.sh` çalıştır.

Menüden **GitHub’dan güncelle** seçeneğini seç. Güncelleme öncesinde otomatik yedek alınır. **Yedekler şifrelenmez.** Kişisel belgeler ve erişim anahtarları içerebileceği için yedekleri paylaşma.

<a id="english"></a>

<details>
<summary><strong>English · Overview and setup</strong></summary>

Track credit card statements, balances, payments and due dates across banks on your own Windows PC or Linux server. Upload PDFs or import them from Gmail. Telegram reminders are optional.

**Privacy** — PDFs and databases stay on your device. Statement text, which may include personal and financial data, is sent to Gemini for analysis. If enabled, notification content is sent to Telegram.

- **Windows 10/11 x64** — [Download the installer](https://github.com/wisekiller/ekstre-takip/releases/latest/download/Ekstre-Takip-Kurulum.exe) and create an administrator account. Access is local to that PC.
- **Debian 12+ with systemd** — Run the [Linux installation commands](#linux) as `root`. The service also runs as `root`.

Save your [Gemini API key](https://aistudio.google.com/apikey) under **Ayarlar → Entegrasyonlar**. Select **Ekstre Yükle** to upload your first statement and review the extracted information.

For updates, open the Windows tray maintenance menu or run `bash update.sh` as root in the Linux installation directory. Backups are unencrypted. Keep them private.

</details>

<a id="lisans"></a>

## Lisans

© 2026 wisekiller. Tüm hakları saklıdır. Kaynak kodu incelemeye açıktır. Projenin özgün içeriği için ek kullanım veya dağıtım izni verilmez.

[Hak bildirimi ve üçüncü taraf lisansları](LICENSE)
