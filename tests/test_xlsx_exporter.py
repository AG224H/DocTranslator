"""Tests for XlsxExporter — bilingual docx, chart/comment handling, empty cells, briefing."""

import tempfile
from pathlib import Path

import pytest
from openpyxl import Workbook

from app.exporters.xlsx_exporter import ExportBriefing, XlsxExporter
from app.parsers.xlsx_parser import (
    ParsedXlsx, XlsxCellInfo, XlsxChartInfo, XlsxCommentInfo, XlsxSheetInfo,
)


def _mk_cell(text, row=1, col=1, sheet_name="Sheet1", cell_ref="A1",
             content_type="text", font_size=11.0, bold=False):
    return XlsxCellInfo(
        text=text, sheet_name=sheet_name, row=row, col=col,
        cell_ref=cell_ref, content_type=content_type, font_size=font_size, bold=bold,
    )


def _mk_parsed(file_path, cells, sheets=None, charts=None, comments=None):
    return ParsedXlsx(
        file_path=file_path,
        sheets=sheets or [XlsxSheetInfo(name="Sheet1", rows=10, cols=5)],
        text_cells=cells,
        all_cells=cells,
        charts=charts or [],
        comments=comments or [],
    )


# ---------------------------------------------------------------------------
# ExportBriefing
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportBriefing:
    def test_defaults(self):
        b = ExportBriefing()
        assert b.sheets_exported == 0
        assert b.text_cells_translated == 0
        assert b.style_preservation_rate == 1.0
        assert b.degraded_items == []
        assert b.warnings == []


# ---------------------------------------------------------------------------
# export_to_docx — Word mode
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportToDocx:
    def test_single_sheet_with_cells(self):
        cell = _mk_cell("Hello", row=1, col=1, cell_ref="Sheet1!A1")
        parsed = _mk_parsed("/fake/test.xlsx", [cell])
        trans = {"Sheet1!A1": "你好"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = XlsxExporter(str(out))
            result = e.export_to_docx(parsed, trans)
            assert out.exists()
            assert "Text cells translated: 1" in result

    def test_empty_sheet(self):
        parsed = ParsedXlsx(
            file_path="/fake/test.xlsx",
            sheets=[XlsxSheetInfo(name="Empty", rows=0, cols=0)],
            text_cells=[], all_cells=[],
        )
        trans = {}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = XlsxExporter(str(out))
            e.export_to_docx(parsed, trans)
            assert out.exists()


# ---------------------------------------------------------------------------
# export_bilingual_docx
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportBilingualDocx:
    def test_single_sheet_bilingual(self):
        cell = _mk_cell("Hello", row=1, col=1, cell_ref="Sheet1!A1")
        parsed = _mk_parsed("/fake/test.xlsx", [cell])
        trans = {"Sheet1!A1": "你好"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = XlsxExporter(str(out))
            result = e.export_bilingual_docx(parsed, trans)
            assert out.exists()
            assert "Text cells translated: 1" in result

    def test_empty_sheet_bilingual(self):
        parsed = ParsedXlsx(
            file_path="/fake/test.xlsx",
            sheets=[XlsxSheetInfo(name="Empty", rows=0, cols=0)],
            text_cells=[], all_cells=[],
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.docx"
            e = XlsxExporter(str(out))
            e.export_bilingual_docx(parsed, {})
            assert out.exists()


# ---------------------------------------------------------------------------
# export_to_xlsx — chart & comment translations
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportToXlsx:
    def test_basic_translation(self):
        # Create a real xlsx file
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws.cell(row=1, column=1, value="Hello")
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            src = f.name
        try:
            wb.save(src)
            cell = _mk_cell("Hello", row=1, col=1, cell_ref="Sheet1!A1")
            parsed = _mk_parsed(src, [cell])
            trans = {"Sheet1!A1": "你好"}
            with tempfile.TemporaryDirectory() as tmpdir:
                out = Path(tmpdir) / "out.xlsx"
                e = XlsxExporter(str(out))
                result = e.export_to_xlsx(parsed, trans)
                assert out.exists()
                assert "Text cells translated:" in result
        finally:
            Path(src).unlink()

    def test_with_chart_translations(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws.cell(row=1, column=1, value="Data")
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            src = f.name
        try:
            wb.save(src)
            cell = _mk_cell("Data", row=1, col=1, cell_ref="Sheet1!A1")
            parsed = _mk_parsed(src, [cell])
            trans = {"Sheet1!A1": "数据"}
            chart_trans = {"Sheet1": {"title": "图表标题"}}
            with tempfile.TemporaryDirectory() as tmpdir:
                out = Path(tmpdir) / "out.xlsx"
                e = XlsxExporter(str(out))
                result = e.export_to_xlsx(parsed, trans, chart_translations=chart_trans)
                assert "Text cells translated:" in result
        finally:
            Path(src).unlink()

    def test_with_comment_translations(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        cell_ref = ws.cell(row=1, column=1, value="Data")
        # Add a comment
        from openpyxl.comments import Comment
        cell_ref.comment = Comment("Original comment", "Author")
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            src = f.name
        try:
            wb.save(src)
            cell = _mk_cell("Data", row=1, col=1, cell_ref="Sheet1!A1")
            parsed = _mk_parsed(src, [cell])
            trans = {"Sheet1!A1": "数据"}
            comment_trans = {"Sheet1!A1": "翻译后的评论"}
            with tempfile.TemporaryDirectory() as tmpdir:
                out = Path(tmpdir) / "out.xlsx"
                e = XlsxExporter(str(out))
                result = e.export_to_xlsx(parsed, trans, comment_translations=comment_trans)
                assert "Text cells translated:" in result
        finally:
            Path(src).unlink()


# ---------------------------------------------------------------------------
# export_bilingual_xlsx
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportBilingualXlsx:
    def test_basic_bilingual(self):
        cell = _mk_cell("Hello", row=1, col=1, cell_ref="Sheet1!A1")
        parsed = _mk_parsed("/fake/test.xlsx", [cell])
        trans = {"Sheet1!A1": "你好"}
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.xlsx"
            e = XlsxExporter(str(out))
            result = e.export_bilingual_xlsx(parsed, trans)
            assert out.exists()
            assert "Text cells translated:" in result


# ---------------------------------------------------------------------------
# _build_briefing_text — edge cases
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestBuildBriefingText:
    def test_with_degraded_and_warnings(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.xlsx"
            e = XlsxExporter(str(out))
            e._briefing.degraded_items = ["broken"]
            e._briefing.warnings = ["caution"]
            result = e._build_briefing_text()
            assert "broken" in result
            assert "caution" in result
