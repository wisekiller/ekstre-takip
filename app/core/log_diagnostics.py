"""Yalnız sabit tanı metinleri. Hata argümanlarını hiçbir zaman biçimlendirme."""

import errno
import logging
import re
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]

STAGES = {
    "connecting": "Gmail sunucusuna bağlantı",
    "authenticating": "Gmail oturumu açma",
    "selecting": "Klasör seçimi",
    "listing": "İletileri listeleme",
    "size": "İleti boyutunu sorgulama",
    "downloading": "İleti indirme",
    "converting": "E-postayı PDF’ye dönüştürme",
    "processing": "İleti ve ekleri işleme",
    "scanning": "İletileri tarama",
    "complete": "Taramayı tamamlama",
}

OPERATIONS = {
    "login",
    "session",
    "csrf",
    "admin",
    "setWebhook",
    "sendMessage",
    "sendPhoto",
    "sendDocument",
    "deleteMessage",
    "generateContent",
    "IMAP",
    "PDF",
    "OCR",
    "notification",
    "mail-scan",
    "upload",
}
REASONS = {
    "integration_key": "Entegrasyon bilgileri mevcut anahtarla çözülemedi.",
    "scheduler_missed": "Görevin izin verilen gecikme süresi aşıldı.",
    "scheduler_busy": "Aynı görevin önceki çalışması henüz bitmedi.",
    "scheduler_store": "Zamanlayıcı, çalıştırılacak görevleri okuyamadı.",
    "InvalidToken": "Şifreli kayıt okunamadı. Kayıt ve yapılandırma uyumunu kontrol edin.",
    "RetryableJobError": "Görev geçici bir hata nedeniyle tamamlanamadı.",
    "ValidationError": "Veri doğrulaması başarısız oldu.",
    "Timeout": "İstek zaman aşımına uğradı.",
    "RequestException": "Servis isteği tamamlanamadı.",
    "chat_missing": "Hedef Telegram sohbeti bulunamadı.",
    "blocked": "Bot hedef kullanıcı tarafından engellenmiş.",
    "webhook_dns": "Telegram, webhook sunucusunun adını çözemedi.",
    "webhook_https": "Telegram, webhook adresi için HTTPS gerektiriyor.",
    "webhook_port": "Telegram, webhook adresindeki bağlantı noktasını desteklemiyor.",
    "csrf": "İstek doğrulama belirteci eksik veya geçersiz.",
    "login_limit": "Çok fazla giriş denemesi yapıldı.",
    "session": "Oturum geçersiz veya süresi dolmuş.",
    "access": "İşlem için yönetici yetkisi gerekiyor.",
    "ReadTimeout": "Sunucudan yanıt beklenirken zaman aşımı oluştu.",
    "ConnectTimeout": "Bağlantı kurulurken zaman aşımı oluştu.",
    "TimeoutError": "İşlem zaman aşımına uğradı.",
    "ConnectionError": "Uzak sunucuyla bağlantı kurulamadı veya bağlantı kesildi.",
    "ConnectionRefusedError": "Sunucu bağlantıyı reddetti.",
    "ConnectionResetError": "Bağlantı karşı tarafça kesildi.",
    "gaierror": "Sunucu adı çözümlenemedi.",
    "SSLError": "Güvenli bağlantı kurulamadı.",
    "SSLCertVerificationError": "Sunucu sertifikası doğrulanamadı.",
    "PermissionError": "İşletim sistemi erişime izin vermedi.",
    "FileNotFoundError": "Gerekli dosya veya dizin bulunamadı.",
    "IsADirectoryError": "Dosya beklenirken dizin bulundu.",
    "OSError": "İşletim sistemi işlemi tamamlayamadı.",
    "disk_full": "Diskte yeterli boş alan yok.",
    "BadZipFile": "ZIP arşivi okunamadı veya doğrulanamadı.",
    "OperationalError": "Veritabanı işlemi yürütülemedi.",
    "IntegrityError": "Veritabanı bütünlük kısıtı ihlal edildi.",
    "DatabaseError": "Veritabanı işlemi başarısız oldu.",
    "InvalidRequestError": "Veritabanı oturumu bu işleme uygun durumda değil.",
    "db_locked": "Veritabanı kilitli veya başka bir işlem tarafından kullanılıyor.",
    "JSONDecodeError": "Yanıt veya kayıt geçerli JSON değil.",
    "KeyError": "Beklenen alan bulunamadı.",
    "IndexError": "Beklenen liste öğesi bulunamadı.",
    "TypeError": "Verinin türü beklenen biçime uymuyor.",
    "AttributeError": "Beklenen özellik bulunamadı.",
    "ValueError": "Değer doğrulama sırasında reddedildi.",
    "GeminiTransientError": "Gemini isteği geçici bir hatayla sonuçlandı.",
    "GeminiQuotaError": "Gemini kullanım kotası veya token sınırı aşıldı.",
    "GeminiPermanentError": "Gemini isteği kalıcı bir hatayla sonuçlandı.",
    "GeminiResponseError": "Gemini yanıtı beklenen yapıda değil.",
    "PDFProcessingError": "PDF okunamadı veya işleme sınırı aşıldı.",
    "MailScanError": "Posta sunucusundan beklenen yanıt alınamadı.",
    "PermanentMailError": "Posta işlemi mevcut ayarlarla tamamlanamadı.",
    "TelegramDeliveryUncertain": "Telegram teslimi doğrulanamadı. Tekrar gönderim çift bildirime yol açabilir.",
    "webhook_url": "Webhook adresi tanımlı değil.",
    "webhook_secret": "Webhook doğrulama anahtarı oluşturulamadı.",
    "invalid_response": "Servis geçerli bir yanıt döndürmedi.",
    "rejected": "İstek servis tarafından reddedildi.",
    "api_key": "Gemini API anahtarı tanımlı değil.",
    "quota": "Servisin kullanım kotası veya token sınırı aşıldı.",
    "partial": "Bir veya daha fazla ileti ya da ek işlenemedi.",
    "auth": "Kimlik doğrulanamadı.",
    "denied": "Servis bu işleme izin vermedi.",
    "missing": "İstenen servis veya kaynak bulunamadı.",
    "rate": "Servisin istek sınırı aşıldı.",
    "server": "Uzak sunucu isteği işlerken hata verdi.",
    "unavailable": "Servis geçici olarak kullanılamıyor.",
    "gateway": "Ağ geçidi zamanında yanıt alamadı.",
    "bad_request": "Servis istek parametrelerini geçersiz buldu.",
    "pdf_limit": "PDF sayfa sayısı sınırı aşıldı.",
    "pdf_timeout": "PDF işleme süresi aşıldı.",
    "mail_limit": "İleti izin verilen boyutu aşıyor.",
    "delivery": "Bildirim gönderilemedi.",
    "unknown": "Kesin neden belirlenemedi.",
}
HTTP_REASONS = {
    400: "bad_request",
    401: "auth",
    403: "denied",
    404: "missing",
    408: "TimeoutError",
    429: "rate",
    503: "unavailable",
    504: "gateway",
}

# Uygulamanın sabit hata mesajlarını tam eşleşmeyle tanı. Parametreleri kopyalama.
KNOWN = {
    "Kurulum tamamlandı. APP_PASS ve APP_BOOTSTRAP satırlarını elle kaldırın.": "Kurulum sonrası geçici yapılandırma satırları temizlenemedi.",
    "Kişisel hatırlatmalar işlenemedi.": "Kişisel hatırlatmalar işlenemedi.",
    "Hesap silme tamamlanamadı: %s": "Hesap silme tamamlanamadı.",
    "Invalid background-job payload: %s": "Görev verisi okunamadı.",
    "Gmail entegrasyonu kapalı veya eksik.": "Gmail entegrasyonu kapalı veya eksik.",
    "Korunan dosya": "Dosya özeti doğrulanamadığı için silme işlemi durduruldu.",
    "Dosya silinemedi, işlem korunuyor: %s": "Dosya silinemedi. İşlem yeniden denenmek üzere korundu.",
    "Aktivite kaydı yazılamadı: %s": "İşlem geçmişine kayıt yazılamadı.",
    "Kayıtlı ekstrenin ödeme bilgileri okunamadı: %s": "Kayıtlı ekstrenin ödeme bilgileri okunamadı.",
    "Görüntüleme logu yazılamadı: %s, ekstre #%s": "Görüntüleme kaydı yazılamadı.",
    "Expired failed-upload cleanup failed: %s": "Süresi dolmuş yükleme temizlenemedi.",
    "Cancelled job cleanup failed: %s": "İptal edilen görevin dosyaları temizlenemedi.",
    "Terminal mail-scan notification failed: %s": "Tarama hatası bildirimi gönderilemedi.",
    "Job dispatcher failed": "Görev dağıtıcısı çalıştırılamadı.",
    "Background job failed: %s": "Arka plan görevi tamamlanamadı.",
    "Hesap işi başarısız: %s": "Hesap görevi tamamlanamadı.",
}
STATIC_MESSAGES = [
    "Arşiv doğrulanamadı. İşlem ertelendi.",
    "Arşiv çakışması giderilemedi.",
    "Geçici mail/ek hataları daha sonra yeniden denenecek.",
    "Gemini API anahtarı kayıtlı değil. Yönetici ayarlarını kontrol edin.",
    "Banka kimliği belirsiz kapanış korunarak eşleme dışında bırakıldı.",
    "E-posta içeriği PDF’ye dönüştürülemedi.",
    "Ekstre işleme ilerlemesi kaydedilemedi.",
    "Geciken ekstre bildirimi bakımı başarısız oldu.",
    "Geçici kurulum dosyası temizlenemedi.",
    "Gmail adresi veya uygulama parolası tanımlı değil.",
    "Gönderilen Telegram mesajı yerel geçmişe yazılamadı.",
    "Kayıtlı ekstre tutarı yeniden doğrulanamadı.",
    "Kesilen mail taraması kurtarılamadı.",
    "Log arşivi okunamadı.",
    "Log bakımı tamamlanamadı.",
    "Mail boyutu doğrulanamadı.",
    "Mail boyutu/içeriği geçersiz.",
    "Mail giriş bilgileri doğrulanamadı.",
    "Mail içeriği alınamadı.",
    "Gmail klasörü açılamadı.",
    "Mail listesi alınamadı.",
    "Mail sunucusu geçerli UIDVALIDITY bilgisi döndürmedi.",
    "Mail tarama ilerlemesi kaydedilemedi.",
    "PDF boş.",
    "PDF işleminden geçerli yanıt alınamadı.",
    "PDF işlenemedi veya kaynak sınırı aşıldı.",
    "PDF sayfa boyutu izin verilen sınırı aşıyor.",
    "PDF sayfaları okunamadı.",
    "PDF'den doğrulanan ekstre alanları kaydedilemedi.",
    "Planlı mail taraması kontrolü başarısız oldu.",
    "Telegram aktivite kaydı yazılamadı.",
    "Telegram webhook bakımı başarısız oldu.",
    "WeasyPrint başlatılamadı. Kurulum denetimini çalıştırın.",
    "Ödeme bildirimi bakımı başarısız oldu.",
    "İşlenebilir mail içeriği bulunamadı.",
]

KNOWN.update({text: text for text in STATIC_MESSAGES if text not in KNOWN})
REASONS.update({text: text for text in KNOWN.values()})


def _exception_reason(exc):
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "disk_full"
    if getattr(exc, "sqlite_errorname", None) in ("SQLITE_BUSY", "SQLITE_LOCKED"):
        return "db_locked"
    if not exc.args or not isinstance(exc.args[0], str):
        return None
    text = exc.args[0]
    if text in KNOWN:
        return KNOWN[text]
    if type(exc).__name__ == "PDFProcessingError":
        if re.fullmatch(r"PDF en fazla \d+ sayfa olabilir\.", text):
            return "pdf_limit"
        if text.startswith("PDF işleme "):
            return "pdf_timeout"
    if type(exc).__name__ == "PermanentMailError" and text.endswith(
        "MB sınırını aşıyor; indirilmedi."
    ):
        return "mail_limit"
    return None


def _chain(exc):
    seen = set()
    while exc is not None and id(exc) not in seen and len(seen) < 5:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)


def _http_reason(status):
    if type(status) is int and 400 <= status <= 599:
        return HTTP_REASONS.get(status, "server" if status >= 500 else "rejected")
    return None


UNKNOWN_JOB_ERROR = "İşlem tamamlanamadı. Sistem kayıtlarını kontrol edin."


def safe_error(exc):
    """Use only known application messages and exception types for task responses."""
    chain = list(_chain(exc))
    for error in chain:
        reason = _exception_reason(error)
        if reason in REASONS:
            return REASONS[reason]
    for error in reversed(chain):
        if type(error).__name__ in REASONS:
            return REASONS[type(error).__name__]
    return UNKNOWN_JOB_ERROR


def _origin(chain):
    for error in reversed(chain):
        location = None
        frame = error.__traceback__
        while frame:
            code = frame.tb_frame.f_code
            path = Path(code.co_filename)
            if path.is_relative_to(APP_ROOT):
                location = (
                    f"app/{path.relative_to(APP_ROOT).as_posix()} · {code.co_name}",
                    frame.tb_lineno,
                )
            frame = frame.tb_next
        if location:
            return location
    return None


def diagnose(record, row):
    row["line"] = record.lineno
    if isinstance(record.msg, str) and record.msg in KNOWN:
        row["context"] = KNOWN[record.msg]
    exc = record.exc_info[1] if record.exc_info else getattr(record, "diagnostic_exception", None)
    chain = list(_chain(exc))
    if chain:
        if origin := _origin(chain):
            row["origin"], row["origin_line"] = origin
        row["error"] = type(exc).__name__
        row["causes"] = [type(e).__name__ for e in chain[1:]]
        if "http_status" not in row:
            row["http_status"] = getattr(getattr(exc, "response", None), "status_code", None)
    reason = row.get("reason")
    if not isinstance(reason, str) or reason not in REASONS:
        reason = _http_reason(row.get("http_status"))
    for error in chain:
        reason = reason or _exception_reason(error)
    for error in reversed(chain):
        if not reason and type(error).__name__ in REASONS:
            reason = type(error).__name__
    reason = reason or row.get("context")
    if reason or record.levelno >= logging.WARNING:
        row["reason"] = reason or "unknown"
