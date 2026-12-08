"""File type detection by content and PDF page counting."""

import io
import re

MIME_PDF = "application/pdf"
MIME_PNG = "image/png"
MIME_JPEG = "image/jpeg"
SUPPORTED_MIME_TYPES = (MIME_PDF, MIME_PNG, MIME_JPEG)

_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")


def sniff_mime_type(data):
    """Return the real MIME type of ``data`` from its magic bytes, or None.

    The extension is never trusted: a renamed file is detected by content.
    """
    if not data:
        return None
    head = data[:1024]
    if head.startswith(b"%PDF-") or b"%PDF-" in head:
        return MIME_PDF
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return MIME_PNG
    if head.startswith(b"\xff\xd8\xff"):
        return MIME_JPEG
    return None


def count_pdf_pages(data, pdf_reader_class=None):
    """Count the pages of a PDF.

    :param pdf_reader_class: a pypdf-compatible reader class. The Odoo module
        passes ``odoo.tools.pdf.PdfFileReader``; the standalone script uses
        ``pypdf.PdfReader`` when installed.
    :return: number of pages, or None when the PDF cannot be read.
    """
    if pdf_reader_class is None:
        try:
            from pypdf import PdfReader as pdf_reader_class  # noqa: N813
        except ImportError:
            pdf_reader_class = None
    if pdf_reader_class is not None:
        try:
            reader = pdf_reader_class(io.BytesIO(data), strict=False)
            return len(reader.pages)
        except Exception:  # noqa: BLE001 - any parsing error falls back to the regex count
            pass
    count = len(_PDF_PAGE_RE.findall(data))
    return count or None


def count_pages(data, mime_type, pdf_reader_class=None):
    """Pages of a supported file: images count as one page."""
    if mime_type == MIME_PDF:
        return count_pdf_pages(data, pdf_reader_class=pdf_reader_class)
    if mime_type in (MIME_PNG, MIME_JPEG):
        return 1
    return None
