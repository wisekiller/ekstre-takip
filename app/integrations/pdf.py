import json
import logging
import os
import re
import signal
import subprocess
import sys
import time
from contextlib import closing, suppress
from contextvars import ContextVar
from pathlib import Path

from app.core.config import PROJECT_ROOT, SETTINGS
from app.core.system_log import elapsed_ms, event

MAX_PDF_PAGES = SETTINGS.pdf_max_pages
MAX_PDF_SECONDS = SETTINGS.pdf_timeout_seconds
MAX_STAGE_SECONDS = SETTINGS.ocr_stage_timeout_seconds
OCR_LANGUAGE = SETTINGS.ocr_language
MAX_TEXT_CHARS = 100_000


def is_pdf_content(content: bytes) -> bool:
    return content.lstrip().startswith(b"%PDF-")


class PDFProcessingError(ValueError):
    pass


def _is_text_garbled(text):
    return (
        not text
        or len(text.strip()) < 50
        or text.count("(cid:") > 5
        or sum(c.isalnum() for c in text) / max(len(text), 1) < 0.5
    )


def _preserve_readable_statement(text):
    """Tek bir bozuk yazı tipi satırı yüzünden okunabilen özeti OCR ile değiştirme."""
    if text.count("(cid:") <= 5:
        return text
    lines = text.splitlines()
    affected = [i for i, line in enumerate(lines) if "(cid:" in line]
    if len(affected) != 1:
        return text
    index = affected[0]
    remainder = re.sub(r"\(cid:\d+\)", "", lines[index]).strip()
    # Etiket, rakam veya tutar işareti içeren satırları asla kısaltma.
    if remainder and not (len(remainder) == 1 and remainder.isalpha()):
        return text
    lines[index] = remainder
    readable = "\n".join(lines)
    if _is_text_garbled(readable):
        return text
    from app.statements.validation import extract_labeled_card_last4

    return readable if extract_labeled_card_last4(readable) else text


def _verified_numbered_text(decoded_text):
    from app.statements.validation import extract_labeled_card_last4, extract_labeled_total_debt

    # Bu yazı tipinde bazı Türkçe glifler farklı olsa da rakam ve tutar ayraçları korunur.
    for raw, corrected in (
        ("D~nem", "Dönem"),
        ("Kart Numarasx", "Kart Numarası"),
        ("Kart Numarasv", "Kart Numarası"),
        ("#deme", "Ödeme"),
        ("Te$ekk\\rler", "Teşekkürler"),
        ("i{in", "için"),
    ):
        decoded_text = decoded_text.replace(raw, corrected)
    debt = extract_labeled_total_debt(decoded_text)
    if (
        debt is None
        or not extract_labeled_card_last4(decoded_text)
        or _is_text_garbled(decoded_text)
    ):
        return ""

    # Onarılan metne ancak kart etiketi ve işlem tablosunun toplamı da borcu doğrularsa güven.
    totals = re.findall(r"(?im)^\s*genel\s+toplam\s*[:=]?\s*([0-9][0-9.,]*)", decoded_text)
    if len(totals) != 1 or extract_labeled_total_debt(f"Dönem Borcu {totals[0]} TL") != debt:
        return ""
    return decoded_text


def _recover_numbered_font_text(file_path):
    import pdfplumber
    from pdfminer.pdffont import PDFType3Font
    from pdfminer.pdfinterp import PDFResourceManager
    from pdfminer.pdftypes import resolve1
    from pdfminer.psparser import PSLiteral, literal_name

    class NumberedFontResources(PDFResourceManager):
        def get_font(self, objid, spec):
            font = super().get_font(objid, spec)
            encoding = resolve1(spec.get("Encoding"))
            if (
                not isinstance(font, PDFType3Font)
                or font.unicode_map
                or not isinstance(encoding, dict)
            ):
                return font
            differences = resolve1(encoding.get("Differences"))
            if not isinstance(differences, (list, tuple)):
                return font
            code = None
            decoded = {}
            for entry in differences:
                if isinstance(entry, int):
                    code = entry
                    continue
                glyph = literal_name(entry) if isinstance(entry, PSLiteral) else ""
                if (
                    code is None
                    or not 0 <= code <= 255
                    or not re.fullmatch(r"C[0-9a-fA-F]{1,2}", glyph)
                    or int(glyph[1:], 16) != code
                ):
                    return font
                decoded[code] = bytes([code]).decode("cp1026")
                code += 1
            if decoded:
                font.cid2unicode = {**font.cid2unicode, **decoded}
            return font

    with pdfplumber.open(file_path) as pdf:
        pdf.rsrcmgr = NumberedFontResources()
        decoded_text = "\f".join(page.extract_text() or "" for page in pdf.pages)

    return _verified_numbered_text(decoded_text)


def _recover_pdfium_pages(file_path, pages, *, page_count=None):
    # Onarımı doğrulanamayan (cid:...) sayfalarında genel toplam kontrolünü atlama.
    missing = [i for i, text in enumerate(pages) if "(cid:" not in text and _is_text_garbled(text)]
    if not missing:
        return
    try:
        import pypdfium2 as pdfium

        with pdfium.PdfDocument(file_path) as document:
            if len(document) != (page_count or len(pages)):
                return
            for index in missing:
                try:
                    with closing(document[index]) as page, closing(page.get_textpage()) as textpage:
                        text = textpage.get_text_bounded().replace("\r\n", "\n").replace("\f", "\n")
                except (RuntimeError, OSError, ValueError):
                    continue
                if not _is_text_garbled(text) and "\ufffd" not in text and "\x00" not in text:
                    pages[index] = text
    except (ImportError, RuntimeError, OSError, ValueError):
        # İkinci okuyucu açılamazsa mevcut OCR akışı devam eder.
        return


def _validate_pages(pdf, page_limit):
    count = len(pdf.pages)
    if count > page_limit:
        raise PDFProcessingError(f"PDF en fazla {page_limit} sayfa olabilir.")
    if not count:
        raise PDFProcessingError("PDF boş.")
    for page in pdf.pages:
        if not (0 < page.width <= 1440 and 0 < page.height <= 1440):
            raise PDFProcessingError("PDF sayfa boyutu izin verilen sınırı aşıyor.")
    return count


def _recover_page_text(file_path, pages):
    if any("(cid:" in page for page in pages):
        recovered = _recover_numbered_font_text(file_path)
        if recovered and len(recovered.split("\f")) == len(pages):
            pages = recovered.split("\f")
    _recover_pdfium_pages(file_path, pages)
    for index, page in enumerate(pages):
        if not _is_text_garbled(page):
            continue
        try:
            scanned = _ocr_page(file_path, index + 1)
        except (RuntimeError, OSError):
            scanned = ""
        if not _is_text_garbled(scanned):
            pages[index] = scanned
        else:
            pages[index] = page + "\n[EKSİK SAYFA]"
    return pages


def _extract_in_child(file_path, page_limit=MAX_PDF_PAGES, mode="normal"):
    if os.name != "nt":
        import resource

        signal.signal(signal.SIGALRM, lambda *_: os.killpg(os.getpgrp(), signal.SIGKILL))
        signal.alarm(MAX_PDF_SECONDS)
        resource.setrlimit(resource.RLIMIT_AS, (1536 * 1024 * 1024,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (120, 125))
        resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024,) * 2)
    import pdfplumber

    with pdfplumber.open(file_path) as pdf:
        count = _validate_pages(pdf, page_limit)
        # İkinci geçişte yalnızca özet sayfasını oku. Boyut ve kaynak sınırlarını koru.
        if mode == "ocr":
            return (_ocr_page(file_path, 1) or "")[:MAX_TEXT_CHARS]
        if mode == "pdfium":
            first = pdf.pages[0].extract_text() or ""
            if "(cid:" in first:
                return ""
            pages = [""]
            _recover_pdfium_pages(file_path, pages, page_count=count)
            return pages[0][:MAX_TEXT_CHARS]
        pages = [_preserve_readable_statement(page.extract_text() or "") for page in pdf.pages]
    pages = _recover_page_text(file_path, pages)
    text = "\f".join(pages)
    if not text.replace("[EKSİK SAYFA]", "").strip():
        raise PDFProcessingError("PDF sayfaları okunamadı.")
    if len(text) > MAX_TEXT_CHARS:
        return "[EKSİK SAYFA]\n" + text[: MAX_TEXT_CHARS - 14]
    return text


_OCR_USED = ContextVar("ocr_used", default=False)


def _ocr_page(file_path, number):
    _OCR_USED.set(True)
    if os.name == "nt" and (PROJECT_ROOT / "runtime/tessdata").is_dir():
        from app.windows.ocr import extract_page

        return extract_page(file_path, number, OCR_LANGUAGE, MAX_STAGE_SECONDS)
    import pytesseract
    from pdf2image import convert_from_path

    images = convert_from_path(
        file_path,
        dpi=200,
        size=2500,
        first_page=number,
        last_page=number,
        timeout=MAX_STAGE_SECONDS,
    )
    try:
        return (
            pytesseract.image_to_string(images[0], lang=OCR_LANGUAGE, timeout=MAX_STAGE_SECONDS)
            if images
            else ""
        )
    finally:
        for image in images:
            image.close()


def _terminate(process):
    if os.name == "nt":
        if process.poll() is None:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.communicate()


def _read_result(stdout, mode):
    try:
        result = json.loads(stdout)
    except (ValueError, UnicodeError) as exc:
        raise PDFProcessingError("PDF işleminden geçerli yanıt alınamadı.") from exc
    if mode != "ocr" and result.get("ocr"):
        event("ocr", operation="OCR")
    if "error" in result:
        raise PDFProcessingError(result["error"])
    return result["text"]


def extract_text_from_pdf(file_path, cancel_event=None, *, mode="normal"):
    from app.jobs.queue import JobCancelledError

    started = time.monotonic()
    if mode == "ocr":
        event("ocr", operation="OCR")
    process = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-m",
            "app.integrations.pdf",
            str(Path(file_path).absolute()),
            str(MAX_PDF_PAGES),
            mode,
        ],
        cwd=str(PROJECT_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    timeout = MAX_PDF_SECONDS if mode == "normal" else min(MAX_PDF_SECONDS, MAX_STAGE_SECONDS)
    deadline = time.monotonic() + timeout
    try:
        while True:
            if cancel_event and cancel_event.is_set():
                raise JobCancelledError()
            if time.monotonic() >= deadline:
                raise PDFProcessingError(f"PDF işleme {timeout} saniye sınırını aştı.")
            try:
                stdout, _ = process.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                pass
        if process.returncode:
            raise PDFProcessingError("PDF işlenemedi veya kaynak sınırı aşıldı.")
        text = _read_result(stdout, mode)
        event("pdf", duration_ms=elapsed_ms(started), operation="OCR" if mode == "ocr" else "PDF")
        return text
    except (PDFProcessingError, OSError) as exc:
        event(
            "pdf_error",
            logging.ERROR,
            exc=exc,
            duration_ms=elapsed_ms(started),
            timeout_seconds=timeout,
            operation="OCR" if mode == "ocr" else "PDF",
        )
        raise
    finally:
        _terminate(process)


if __name__ == "__main__":
    try:
        result = {
            "text": _extract_in_child(
                sys.argv[1], int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "normal"
            )
        }
    except Exception as exc:  # noqa: BLE001 - Alt süreç beklenmeyen hataları da güvenli JSON olarak döndürür.
        result = {"error": str(exc) if isinstance(exc, PDFProcessingError) else "PDF okunamadı."}
    result["ocr"] = _OCR_USED.get()
    print(json.dumps(result, ensure_ascii=True))
