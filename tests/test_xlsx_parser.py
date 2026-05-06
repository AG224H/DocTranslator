"""
Tests for XlsxParser and XlsxExporter integration.
- Create test .xlsx -> parse -> verify type classification -> pseudo-translate -> export
"""

import os
import tempfile
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.parsers.xlsx_parser import (
    XlsxParser, ParsedXlsx, _classify_cell, XlsxCellInfo,
)


@pytest.fixture
def sample_xlsx() -> str:
    """Create a test Excel file with various content types."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Test"

    # Text cells
    ws["A1"] = "Name"
    ws["A1"].font = Font(bold=True, size=12)

    ws["A2"] = "Alice"
    ws["A3"] = "Bob"

    ws["B1"] = "Score"
    ws["B1"].font = Font(bold=True)

    # Number cells
    ws["B2"] = 95
    ws["B3"] = 87.5

    # Date
    ws["C1"] = "Date"
    ws["C2"] = datetime(2025, 1, 15)
    ws["C2"].number_format = "yyyy-mm-dd"

    # Formula
    ws["D1"] = "Total"
    ws["D2"] = "=SUM(B2:B3)"

    # Coded IDs
    ws["E1"] = "ID"
    ws["E2"] = "EMP-001"
    ws["E3"] = "EMP-002"

    # Empty cells intentionally left blank

    tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
    wb.save(tmp.name)
    wb.close()
    return tmp.name


@pytest.fixture
def parser(sample_xlsx):
    p = XlsxParser(sample_xlsx)
    p.open()
    yield p
    p.close()
    try:
        os.unlink(sample_xlsx)
    except OSError:
        pass


@pytest.mark.unit
class TestXlsxParser:
    """XlsxParser unit tests."""

    def test_parse_returns_parsed_xlsx(self, parser):
        result = parser.parse()
        assert isinstance(result, ParsedXlsx)
        assert len(result.sheets) == 1

    def test_sheet_info(self, parser):
        result = parser.parse()
        sheet = result.sheets[0]
        assert sheet.name == "Test"
        assert sheet.rows >= 3
        assert sheet.cols >= 5

    def test_text_cells_extracted(self, parser):
        result = parser.parse()
        text_cells = result.text_cells
        texts = {c.text for c in text_cells}
        assert "Name" in texts
        assert "Alice" in texts
        assert "Bob" in texts
        assert "Score" in texts

    def test_number_cells_not_in_text_cells(self, parser):
        result = parser.parse()
        texts = {c.text for c in result.text_cells}
        assert "95" not in texts
        assert "87.5" not in texts

    def test_id_cells_classified(self, parser):
        result = parser.parse()
        id_cells = [c for c in result.all_cells if c.content_type == "id"]
        assert len(id_cells) >= 2
        id_texts = {c.text for c in id_cells}
        assert "EMP-001" in id_texts

    def test_bold_detection(self, parser):
        result = parser.parse()
        bold_cells = [c for c in result.all_cells if c.bold]
        assert len(bold_cells) >= 2

    def test_content_type_classification(self, parser):
        """Verify content type classification logic."""
        result = parser.parse()
        types = {c.content_type for c in result.all_cells}
        assert "text" in types
        assert "number" in types
        assert "formula" in types or "text" in types


@pytest.mark.unit
class TestContentClassifier:
    """_classify_cell unit tests."""

    def test_text(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws["A1"] = "Hello World"
        assert _classify_cell(ws["A1"]) == "text"

    def test_empty(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws["B5"] = None
        assert _classify_cell(ws["B5"]) == "empty"

    def test_number(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws["A1"] = 42
        assert _classify_cell(ws["A1"]) == "number"
        ws["A2"] = 3.14
        assert _classify_cell(ws["A2"]) == "number"

    def test_id_pattern(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws["A1"] = "ABC-123"
        assert _classify_cell(ws["A1"]) == "id"
        ws["A2"] = "12345"
        assert _classify_cell(ws["A2"]) == "id"

    def test_formula(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws["A1"] = "=SUM(B1:B10)"
        assert _classify_cell(ws["A1"]) == "formula"


@pytest.mark.integration
class TestXlsxPseudoTranslation:
    """Integration tests: parse + pseudo-translate + export."""

    def test_pseudo_translate_xlsx(self, sample_xlsx):
        from app.exporters.xlsx_exporter import XlsxExporter

        parser = XlsxParser(sample_xlsx)
        parser.open()
        try:
            parsed = parser.parse()
        finally:
            parser.close()

        cell_translations = {}
        for cell in parsed.translatable_cells:
            cell_translations[cell.cell_ref] = f"[ZH] {cell.text}"

        out_path = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False).name
        try:
            exporter = XlsxExporter(out_path)
            briefing = exporter.export_to_xlsx(parsed, cell_translations)
            assert os.path.exists(out_path)
            assert "Excel Format Fidelity Report" in briefing
        finally:
            try:
                os.unlink(out_path)
                os.unlink(sample_xlsx)
            except OSError:
                pass

    def test_pseudo_translate_docx(self, sample_xlsx):
        from app.exporters.xlsx_exporter import XlsxExporter

        parser = XlsxParser(sample_xlsx)
        parser.open()
        try:
            parsed = parser.parse()
        finally:
            parser.close()

        cell_translations = {}
        for cell in parsed.translatable_cells:
            cell_translations[cell.cell_ref] = f"[ZH] {cell.text}"

        out_path = tempfile.NamedTemporaryFile(suffix=".docx", delete=False).name
        try:
            exporter = XlsxExporter(out_path)
            briefing = exporter.export_to_docx(parsed, cell_translations)
            assert os.path.exists(out_path)
            assert "Excel Format Fidelity Report" in briefing
        finally:
            try:
                os.unlink(out_path)
                os.unlink(sample_xlsx)
            except OSError:
                pass

    def test_export_with_comments(self, sample_xlsx):
        from app.exporters.xlsx_exporter import XlsxExporter
        from app.parsers.xlsx_parser import XlsxParser

        parser = XlsxParser(sample_xlsx)
        parser.open()
        try:
            parsed = parser.parse()
        finally:
            parser.close()

        cell_translations = {}
        for cell in parsed.translatable_cells:
            cell_translations[cell.cell_ref] = f"[ZH] {cell.text}"

        comment_translations = {}
        for comment in parsed.comments:
            ref = f"{comment.sheet_name}!{comment.cell_ref}"
            comment_translations[ref] = f"[ZH] {comment.text}"

        out_path = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False).name
        try:
            exporter = XlsxExporter(out_path)
            briefing = exporter.export_to_xlsx(
                parsed, cell_translations, comment_translations=comment_translations
            )
            assert os.path.exists(out_path)
        finally:
            try:
                os.unlink(out_path)
            except OSError:
                pass

    def test_bilingual_xlsx(self, sample_xlsx):
        from app.exporters.xlsx_exporter import XlsxExporter
        from app.parsers.xlsx_parser import XlsxParser

        parser = XlsxParser(sample_xlsx)
        parser.open()
        try:
            parsed = parser.parse()
        finally:
            parser.close()

        cell_translations = {}
        for cell in parsed.translatable_cells:
            cell_translations[cell.cell_ref] = f"[ZH] {cell.text}"

        out_path = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False).name
        try:
            exporter = XlsxExporter(out_path)
            briefing = exporter.export_bilingual_xlsx(parsed, cell_translations)
            assert os.path.exists(out_path)
        finally:
            try:
                os.unlink(out_path)
            except OSError:
                pass
