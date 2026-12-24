"""E-posta gövdesini ayrı süreçte, dış kaynak yüklemeden PDF’ye dönüştürür."""

import os
import re
import sys
from html import escape
from html.parser import HTMLParser
from pathlib import Path

_MONEY = re.compile(
    r"(?<![\d.,])[-+−]?(?:\d{1,3}(?:[., \u00a0\u202f]\d{3}){1,3}|\d{1,9})"
    r"[.,]\d{2}(?!\d|[.,]\d)"
)


def _escaped_text(data):
    # Yalnızca sayıyı bir arada tut. Dar sütunlarda açıklama ve TL alt satıra geçebilir.
    return _MONEY.sub(r'<span class="mail-amount">\g<0></span>', escape(data))


class _SafeMailDocumentParser(HTMLParser):
    ALLOWED = frozenset(
        {
            "a",
            "article",
            "b",
            "blockquote",
            "br",
            "caption",
            "center",
            "code",
            "dd",
            "del",
            "div",
            "dl",
            "dt",
            "em",
            "font",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "hr",
            "i",
            "img",
            "li",
            "meta",
            "ol",
            "p",
            "pre",
            "s",
            "section",
            "small",
            "span",
            "strong",
            "style",
            "sub",
            "sup",
            "table",
            "tbody",
            "td",
            "th",
            "thead",
            "tr",
            "u",
            "ul",
        }
    )
    VOID = frozenset({"br", "hr", "img", "meta"})
    SKIP_CONTENT = frozenset({"embed", "iframe", "object", "script", "svg", "math", "noscript"})
    SAFE_ATTRIBUTES = frozenset(
        {
            "align",
            "alt",
            "bgcolor",
            "border",
            "cellpadding",
            "cellspacing",
            "class",
            "colspan",
            "color",
            "dir",
            "face",
            "height",
            "id",
            "lang",
            "rowspan",
            "size",
            "style",
            "title",
            "valign",
            "width",
        }
    )

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_stack = []
        self.tag_stack = []

    def handle_starttag(self, tag, attrs):
        tag = tag.casefold()
        if self.skip_stack:
            if tag in self.SKIP_CONTENT:
                self.skip_stack.append(tag)
            return
        if tag in self.SKIP_CONTENT:
            self.skip_stack.append(tag)
            return
        if tag not in self.ALLOWED:
            return
        safe_attrs = []
        for raw_name, raw_value in attrs:
            name = raw_name.casefold()
            value = raw_value
            if name not in self.SAFE_ATTRIBUTES or value is None:
                continue
            value = re.sub(
                r"url\s*\([^)]*\)|expression\s*\([^)]*\)", "", value, flags=re.IGNORECASE
            )
            if name == "style":
                value = re.sub(r"@import[^;]*;?", "", value, flags=re.IGNORECASE)
            safe_attrs.append(f' {name}="{escape(value, quote=True)}"')
        self.parts.append(f"<{tag}{''.join(safe_attrs)}>")
        if tag not in self.VOID:
            self.tag_stack.append(tag)

    def handle_endtag(self, tag):
        tag = tag.casefold()
        if self.skip_stack:
            if tag in self.skip_stack:
                self.skip_stack = self.skip_stack[
                    : len(self.skip_stack) - 1 - self.skip_stack[::-1].index(tag)
                ]
            return
        if tag not in self.tag_stack:
            return
        while self.tag_stack:
            current = self.tag_stack.pop()
            self.parts.append(f"</{current}>")
            if current == tag:
                break

    def handle_data(self, data):
        if not self.skip_stack:
            if "style" in self.tag_stack:
                safe_css = re.sub(
                    r"url\s*\([^)]*\)|@import[^;]*;?|expression\s*\([^)]*\)",
                    "",
                    data,
                    flags=re.IGNORECASE,
                )
                self.parts.append(safe_css)
            else:
                self.parts.append(_escaped_text(data))

    def handle_entityref(self, name):
        if not self.skip_stack:
            self.parts.append(f"&{name};")

    def handle_charref(self, name):
        if not self.skip_stack:
            self.parts.append(f"&#{name};")

    def get_html(self):
        while self.tag_stack:
            self.parts.append(f"</{self.tag_stack.pop()}>")
        return "".join(self.parts)


def safe_html_document(content, *, plain_text=False):
    if plain_text:
        body = f"<pre>{_escaped_text(content[:2_000_000])}</pre>"
    else:
        parser = _SafeMailDocumentParser()
        parser.feed(content[:2_000_000])
        parser.close()
        body = parser.get_html()
    return f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<style>
@page {{ size: A4; margin: 12mm; }}
html, body {{ width: 100%; max-width: 100%; margin: 0; padding: 0; }}
body {{ color: #111; font-family: Arial, sans-serif; font-size: 10pt; line-height: 1.35; overflow-wrap: anywhere; }}
table {{ max-width: 100%; border-collapse: collapse; page-break-inside: auto; }}
td + td, th + th, th + td, td + th {{ padding-left: 6pt !important; }}
.mail-amount {{ white-space: nowrap !important; overflow-wrap: normal !important; word-break: normal !important; }}
tr {{ page-break-inside: avoid; page-break-after: auto; }}
pre {{ margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; word-wrap: break-word; page-break-inside: auto; }}
</style>
</head>
<body>{body}</body>
</html>"""


def main():
    if os.name == "nt":
        pango = Path(sys.executable).parent / "pango"
        if pango.is_dir():
            os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(pango)
            os.environ["FONTCONFIG_PATH"] = str(pango / "etc/fonts")
    else:
        import resource

        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = 768 * 1024**2
        resource.setrlimit(resource.RLIMIT_AS, (limit if hard < 0 else min(limit, hard), hard))
    try:
        from weasyprint import HTML
        from weasyprint.urls import URLFetcher
    except (ImportError, OSError):
        return 2
    content = sys.stdin.buffer.read(8_000_000).decode("utf-8")
    document = safe_html_document(content, plain_text="--plain" in sys.argv)
    # Engelleme temizleyiciden bağımsızdır. Dosya, ağ ve data URI dahil tüm protokoller kapalı.
    html = HTML(string=document, url_fetcher=URLFetcher(allowed_protocols=()))
    sys.stdout.buffer.write(html.write_pdf())
    return 0


if __name__ == "__main__":
    sys.exit(main())
