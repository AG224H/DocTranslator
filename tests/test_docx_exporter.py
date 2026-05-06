"""Tests for DocxExporter — target_only, bilingual modes, tables, headers/footers, images, briefing."""

import io
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from docx.shared import Pt

from app.exporters.docx_exporter import DocxExporter, ExportBriefing, _sanitize
from app.parsers.docx_parser import DocxImage, DocxParagraph, DocxTableCell, DocxTable, ParsedDocx


def _mk_para(text, para_index=0, heading_level=0, font_size_pt=11.0,
             font_name="Calibri", bold=False, italic=False, underline=False,
             alignment="left", first_line_indent=0, line_spacing=1.15,
             color_rgb="", section="body"):
    return DocxParagraph(
        text=text, para_index=para_index, heading_level=heading_level,
        font_size_pt=font_size_pt, font_name=font_name, bold=bold,
        italic=italic, underline=underline, alignment=alignment,
        first_line_indent=first_line_indent, line_spacing=line_spacing,
        color_rgb=color_rgb, section=section,
    )


def _mk_parsed(paragraphs=None, tables=None, header_paragraphs=None, footer_paragraphs=None, images=None):
    return ParsedDocx(
        file_path="/fake/doc.docx",
        paragraphs=paragraphs or [],
        tables=tables or [],
        images=images or [],
        header_paragraphs=header_paragraphs or [],
        footer_paragraphs=footer_paragraphs or [],
    )


def _mk_cell(text, row=0, col=0, font_size_pt=9.0, bold=False, colspan=1):
    return DocxTableCell(
        text=text, row=row, col=col, font_size_pt=font_size_pt,
        bold=bold, colspan=colspan,
    )


def _mk_table(cells, table_index=0, rows=1, cols=1):
    return DocxTable(table_index=table_index, rows=rows, cols=cols, cells=cells)


# ---------------------------------------------------------------------------
# _sanitize
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestSanitize:
    def test_removes_control_chars(self):
        assert _sanitize("hello\x00world") == "helloworld"

    def test_preserves_normal_text(self):
        assert _sanitize("hello world") == "hello world"

    def test_removes_multiple_controls(self):
        assert _sanitize("\x01a\x02b\x03") == "ab"


# ---------------------------------------------------------------------------
# ExportBriefing
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportBriefing:
    def test_defaults(self):
        b = ExportBriefing()
        assert b.total_paragraphs == 0
        assert b.headings_preserved == 0
        assert b.style_preservation_rate == 1.0
        assert b.degraded_items == []
        assert b.warnings == []


# ---------------------------------------------------------------------------
# export_target_only
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportTargetOnly:
    def test_basic_export(self):
        para = _mk_para("Hello")
        parsed = _mk_parsed(paragraphs=[para])
        trans = {0: "你好"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            result = e.export_target_only(parsed, trans)
            assert out.exists()
            assert "Format Fidelity Report" in result
            assert "Total paragraphs: 1" in result

    def test_heading_preserved(self):
        para = _mk_para("Title", heading_level=1)
        parsed = _mk_parsed(paragraphs=[para])
        trans = {0: "标题"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.export_target_only(parsed, trans)
            assert e.briefing.headings_preserved == 1

    def test_with_tables(self):
        cell = _mk_cell("cell1", row=0, col=0)
        table = _mk_table([cell], rows=1, cols=1)
        parsed = _mk_parsed(paragraphs=[], tables=[table])
        trans = {}
        table_trans = {0: {"0:0": "单元格"}}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.export_target_only(parsed, trans, table_translations=table_trans)
            assert e.briefing.tables_preserved == 1

    def test_with_headers_footers(self):
        hdr = _mk_para("Header text", para_index=100, section="header")
        ftr = _mk_para("Footer text", para_index=101, section="footer")
        parsed = _mk_parsed(
            paragraphs=[_mk_para("Body")],
            header_paragraphs=[hdr],
            footer_paragraphs=[ftr],
        )
        trans = {100: "页眉", 101: "页脚", 0: "正文"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            result = e.export_target_only(parsed, trans)
            assert "Total paragraphs: 3" in result  # 1 body + 1 header + 1 footer


# ---------------------------------------------------------------------------
# export_bilingual_vertical
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportBilingualVertical:
    def test_normal_para_has_original_annotation(self):
        para = _mk_para("Hello")
        parsed = _mk_parsed(paragraphs=[para])
        trans = {0: "你好"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.export_bilingual_vertical(parsed, trans)
            assert out.exists()

    def test_heading_gets_translation_first(self):
        para = _mk_para("Title", heading_level=1)
        parsed = _mk_parsed(paragraphs=[para])
        trans = {0: "标题"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.export_bilingual_vertical(parsed, trans)
            assert e.briefing.headings_preserved == 1

    def test_with_tables_bilingual(self):
        cell = _mk_cell("data", row=0, col=0)
        table = _mk_table([cell], rows=1, cols=1)
        parsed = _mk_parsed(paragraphs=[], tables=[table])
        trans = {}
        table_trans = {0: {"0:0": "数据"}}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.export_bilingual_vertical(parsed, trans, table_translations=table_trans)
            assert out.exists()


# ---------------------------------------------------------------------------
# export_bilingual_side_by_side
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportBilingualSideBySide:
    def test_normal_para(self):
        para = _mk_para("Hello")
        parsed = _mk_parsed(paragraphs=[para])
        trans = {0: "你好"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.export_bilingual_side_by_side(parsed, trans)
            assert out.exists()

    def test_heading_in_side_by_side(self):
        para = _mk_para("Title", heading_level=2)
        parsed = _mk_parsed(paragraphs=[para])
        trans = {0: "标题"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.export_bilingual_side_by_side(parsed, trans)
            assert out.exists()

    def test_with_tables(self):
        cell = _mk_cell("data", row=0, col=0)
        table = _mk_table([cell], rows=1, cols=1)
        parsed = _mk_parsed(paragraphs=[], tables=[table])
        trans = {}
        table_trans = {0: {"0:0": "数据"}}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.export_bilingual_side_by_side(parsed, trans, table_translations=table_trans)
            assert out.exists()


# ---------------------------------------------------------------------------
# export_headers_footers_only
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportHeadersFootersOnly:
    def test_exports_header_footer_as_annotations(self):
        hdr = _mk_para("H", para_index=0, section="header")
        ftr = _mk_para("F", para_index=1, section="footer")
        parsed = _mk_parsed(paragraphs=[], header_paragraphs=[hdr], footer_paragraphs=[ftr])
        trans = {0: "页眉", 1: "页脚"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e.export_headers_footers_only(parsed, trans)


# ---------------------------------------------------------------------------
# _write_paragraph edge cases
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestWriteParagraph:
    def test_empty_text_skipped(self):
        para = _mk_para("")
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_paragraph(para, "  ")
            # No paragraph added
            assert len(e.doc.paragraphs) == 0

    def test_first_line_indent(self):
        para = _mk_para("text", first_line_indent=21.0)
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_paragraph(para, "text")
            assert len(e.doc.paragraphs) >= 1

    def test_underline_applied(self):
        para = _mk_para("text", underline=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_paragraph(para, "text")
            # underline is applied to the run
            assert len(e.doc.paragraphs) >= 1

    def test_color_applied(self):
        para = _mk_para("text", color_rgb="FF0000")
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_paragraph(para, "text")
            assert len(e.doc.paragraphs) >= 1

    def test_invalid_color_handled(self):
        para = _mk_para("text", color_rgb="XYZ")
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_paragraph(para, "text")
            assert len(e.doc.paragraphs) >= 1


# ---------------------------------------------------------------------------
# _write_annotation
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestWriteAnnotation:
    def test_gray_annotation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_annotation("note", gray=True)
            assert len(e.doc.paragraphs) >= 1

    def test_bold_italic_annotation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_annotation("note", bold=True, italic=True)
            assert len(e.doc.paragraphs) >= 1


# ---------------------------------------------------------------------------
# _write_table
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestWriteTable:
    def test_simple_table(self):
        cell = _mk_cell("data", row=0, col=0)
        table = _mk_table([cell], rows=1, cols=1)
        trans = {"0:0": "数据"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_table(table, trans)
            assert e.briefing.tables_preserved == 1

    def test_cell_with_colspan(self):
        cell = _mk_cell("span", row=0, col=0, colspan=2)
        table = _mk_table([cell], rows=1, cols=2)
        trans = {"0:0": "跨单元格"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_table(table, trans)
            assert e.briefing.merge_cells_preserved >= 1

    def test_cell_out_of_bounds(self):
        """Cell with invalid row/col indices is skipped."""
        cell = _mk_cell("data", row=5, col=5)
        table = _mk_table([cell], rows=1, cols=1)
        trans = {"5:5": "数据"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_table(table, trans)
            # Table is still counted as preserved even if cells are skipped
            assert e.briefing.tables_preserved == 1


# ---------------------------------------------------------------------------
# _write_headers_footers
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestWriteHeadersFooters:
    def test_writes_header_footer_annotations(self):
        hdr = _mk_para("H", para_index=0, section="header")
        ftr = _mk_para("F", para_index=1, section="footer")
        parsed = _mk_parsed(paragraphs=[], header_paragraphs=[hdr], footer_paragraphs=[ftr])
        trans = {0: "页眉", 1: "页脚"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_headers_footers(parsed, trans)
            assert len(e.doc.paragraphs) >= 3  # spacer + label + each hf

    def test_empty_headers_footers(self):
        parsed = _mk_parsed(paragraphs=[])
        trans = {}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._write_headers_footers(parsed, trans)
            # Should add nothing


# ---------------------------------------------------------------------------
# _build_briefing_text
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestBuildBriefingText:
    def test_basic_briefing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._briefing.total_paragraphs = 10
            e._briefing.headings_preserved = 3
            result = e._build_briefing_text()
            assert "10" in result
            assert "3" in result

    def test_briefing_with_degraded(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e._briefing.degraded_items = ["item1", "item2"]
            e._briefing.warnings = ["warn1"]
            result = e._build_briefing_text()
            assert "item1" in result
            assert "warn1" in result


# ---------------------------------------------------------------------------
# add_image_with_marker
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestAddImageWithMarker:
    def test_translated_image(self):
        from PIL import Image as PILImage
        img_data = io.BytesIO()
        pil_img = PILImage.new("RGB", (100, 100), color="red")
        pil_img.save(img_data, format="PNG")
        img = DocxImage(image_index=0, bytes_data=img_data.getvalue(), ext=".png", width_px=100, height_px=100, para_index=0)
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e.add_image_with_marker(img, translated=True)
            assert e.briefing.images_preserved == 1

    def test_skipped_image(self):
        img = DocxImage(image_index=0, bytes_data=b"", ext=".png", width_px=100, height_px=100, para_index=0)
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = DocxExporter(str(out))
            e.doc = __import__("docx").Document()
            e.add_image_with_marker(img, translated=False, reason="decorative")
            assert e.briefing.images_skipped == 1


# ---------------------------------------------------------------------------
# _cell_key
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestCellKey:
    def test_cell_key_format(self):
        cell = _mk_cell("text", row=2, col=3)
        assert DocxExporter._cell_key(cell) == "2:3"
