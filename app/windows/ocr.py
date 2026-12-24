"""Windows paketine özel PDFium ve Türkçe Tesseract işlemi."""

import os
import subprocess
import sys
from pathlib import Path


def library():
    # Tesseract'ın Windows'ta Türkçe profil yolunu ANSI olarak çözmesini engelle.
    os.environ["TESSDATA_PREFIX"] = "./runtime/tessdata"
    import tesserocr

    return tesserocr


def extract_page(file_path, number, language, timeout):
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-m", "app.windows.ocr", file_path, str(number), language],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=True,
        )
        return result.stdout.decode("utf-8")
    except (subprocess.SubprocessError, UnicodeError) as error:
        raise RuntimeError("Sayfa OCR işlemi tamamlanamadı.") from error


def recognize(path, number, language):
    import pypdfium2 as pdfium

    tesserocr = library()
    with pdfium.PdfDocument(path) as doc:
        page = doc[number - 1]
        width, height = page.get_size()
        if not (0 < width <= 1440 and 0 < height <= 1440):
            raise ValueError("PDF boyutu geçersiz.")
        bitmap = page.render(scale=2500 / max(width, height))
        image = bitmap.to_pil()
        try:
            with tesserocr.PyTessBaseAPI(path="./runtime/tessdata", lang=language) as api:
                api.SetImage(image)
                return api.GetUTF8Text()
        finally:
            image.close()
            bitmap.close()
            page.close()


if __name__ == "__main__":
    sys.stdout.buffer.write(recognize(sys.argv[1], int(sys.argv[2]), sys.argv[3]).encode("utf-8"))
