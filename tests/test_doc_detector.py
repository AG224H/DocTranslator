"""Tests for DocDetector — file type detection, PDF text layer detection."""

import tempfile
from pathlib import Path

import pytest

from app.core.doc_detector import detect_file_type, detect_pdf_text_layer, detect_complex_layout


# ---------------------------------------------------------------------------
# detect_file_type — extension-based
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestDetectFileType:
    def test_pdf_by_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(b"%PDF-1.4 test")
            path = f.name
        try:
            assert detect_file_type(path) == "pdf"
        finally:
            Path(path).unlink()

    def test_docx_by_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f:
            f.write(b"PK\x03\x04 test")
            path = f.name
        try:
            assert detect_file_type(path) == "docx"
        finally:
            Path(path).unlink()

    def test_xlsx_by_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            f.write(b"PK\x03\x04 test")
            path = f.name
        try:
            assert detect_file_type(path) == "xlsx"
        finally:
            Path(path).unlink()

    def test_png_by_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(b"\x89PNG\r\n\x1a\n test")
            path = f.name
        try:
            assert detect_file_type(path) == "image"
        finally:
            Path(path).unlink()

    def test_jpg_by_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
            f.write(b"\xff\xd8\xff test")
            path = f.name
        try:
            assert detect_file_type(path) == "image"
        finally:
            Path(path).unlink()

    def test_doc_by_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".doc", delete=False) as f:
            f.write(b"\xd0\xcf\x11\xe0 test")
            path = f.name
        try:
            assert detect_file_type(path) == "doc"
        finally:
            Path(path).unlink()

    def test_tiff_by_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".tiff", delete=False) as f:
            f.write(b"II*\x00 test")
            path = f.name
        try:
            assert detect_file_type(path) == "image"
        finally:
            Path(path).unlink()

    def test_bmp_by_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as f:
            f.write(b"BM test")
            path = f.name
        try:
            assert detect_file_type(path) == "image"
        finally:
            Path(path).unlink()

    def test_unknown_extension_magic_fallback(self):
        """Unknown extension with no magic bytes returns 'unknown'."""
        with tempfile.NamedTemporaryFile(suffix=".xyz", delete=False) as f:
            f.write(b"random content")
            path = f.name
        try:
            assert detect_file_type(path) == "unknown"
        finally:
            Path(path).unlink()

    def test_unreadable_file(self):
        """Non-existent file with unknown extension triggers magic-byte read which fails."""
        assert detect_file_type("/nonexistent/path/file.xyz") == "unknown"

    def test_pdf_magic_overrides_extension(self):
        """PDF magic bytes take priority when extension is unknown."""
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
            f.write(b"%PDF-1.4 content")
            path = f.name
        try:
            assert detect_file_type(path) == "pdf"
        finally:
            Path(path).unlink()

    def test_docx_magic_overrides_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
            f.write(b"PK\x03\x04 content")
            path = f.name
        try:
            assert detect_file_type(path) == "docx"
        finally:
            Path(path).unlink()

    def test_ole2_with_xls_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".xls", delete=False) as f:
            f.write(b"\xd0\xcf\x11\xe0 content")
            path = f.name
        try:
            assert detect_file_type(path) == "xlsx"
        finally:
            Path(path).unlink()

    def test_ole2_with_doc_extension(self):
        with tempfile.NamedTemporaryFile(suffix=".doc", delete=False) as f:
            f.write(b"\xd0\xcf\x11\xe0 content")
            path = f.name
        try:
            assert detect_file_type(path) == "doc"
        finally:
            Path(path).unlink()

    def test_image_magic_fallback(self):
        """PNG magic bytes detected even with unknown extension."""
        with tempfile.NamedTemporaryFile(suffix=".xyz", delete=False) as f:
            f.write(b"\x89PNG\r\n\x1a\n content")
            path = f.name
        try:
            assert detect_file_type(path) == "image"
        finally:
            Path(path).unlink()


# ---------------------------------------------------------------------------
# detect_pdf_text_layer
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestDetectPdfTextLayer:
    def test_text_pdf_detected(self):
        """PDF with sufficient text returns 'text'."""
        import fitz
        pdf = fitz.open()
        page = pdf.new_page(width=595, height=842)
        page.insert_text((72, 72), "This is a test document with enough text to pass the detection threshold of thirty characters minimum.")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            assert detect_pdf_text_layer(path) == "text"
        finally:
            Path(path).unlink()

    def test_empty_pdf_detected_as_scanned(self):
        """PDF with no text returns 'scanned'."""
        import fitz
        pdf = fitz.open()
        pdf.new_page(width=595, height=842)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            assert detect_pdf_text_layer(path) == "scanned"
        finally:
            Path(path).unlink()

    def test_invalid_file_returns_scanned(self):
        assert detect_pdf_text_layer("/nonexistent/file.pdf") == "scanned"


# ---------------------------------------------------------------------------
# detect_complex_layout
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestDetectComplexLayout:
    def test_simple_text_page_not_complex(self):
        """A simple text-only page should not be flagged as complex."""
        import fitz
        pdf = fitz.open()
        page = pdf.new_page(width=595, height=842)
        page.insert_text((72, 72), "Simple text page with no drawings or complex layout elements.")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            result = detect_complex_layout(path)
            assert result == []
        finally:
            Path(path).unlink()

    def test_invalid_file_returns_empty(self):
        assert detect_complex_layout("/nonexistent/file.pdf") == []
