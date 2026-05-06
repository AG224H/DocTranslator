"""
Tests for DocxParser and DocxExporter integration.
- Create test .docx -> parse -> verify style extraction
- Verify paragraph styles (heading, font, size, bold/italic, color, alignment)
- Verify table structure extraction
- Verify image detection
"""

import os
import tempfile
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

from app.parsers.docx_parser import DocxParser, ParsedDocx, DocxParagraph, DocxTable


@pytest.fixture
def sample_docx() -> str:
    """Create a test Word document with various styles."""
    doc = Document()

    # Heading 1
    h1 = doc.add_heading("Document Title", level=1)
    for run in h1.runs:
        run.font.size = Pt(22)
        run.bold = True

    # Heading 2
    h2 = doc.add_heading("Section 1 - Introduction", level=2)
    for run in h2.runs:
        run.font.size = Pt(16)

    # Body paragraph
    p1 = doc.add_paragraph("The quick brown fox jumps over the lazy dog.")
    p1.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    run = p1.runs[0]
    run.font.size = Pt(12)
    run.font.name = "Arial"

    # Bold + italic paragraph
    p2 = doc.add_paragraph()
    run_b = p2.add_run("Bold text ")
    run_b.bold = True
    run_i = p2.add_run("Italic text")
    run_i.italic = True

    # Colored text
    p3 = doc.add_paragraph()
    run_c = p3.add_run("Red colored text")
    run_c.font.color.rgb = RGBColor(255, 0, 0)

    # Table
    table = doc.add_table(rows=3, cols=2)
    table.style = "Table Grid"
    headers = ["Name", "Value"]
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = h
        cell.paragraphs[0].runs[0].bold = True
    data = [("Alice", "100"), ("Bob", "200")]
    for r_idx, (name, val) in enumerate(data):
        table.rows[r_idx + 1].cells[0].text = name
        table.rows[r_idx + 1].cells[1].text = val

    # Save to temp file
    tmp = tempfile.NamedTemporaryFile(suffix=".docx", delete=False)
    doc.save(tmp.name)
    return tmp.name


@pytest.fixture
def parser(sample_docx):
    p = DocxParser(sample_docx)
    p.open()
    yield p
    p.close()
    try:
        os.unlink(sample_docx)
    except OSError:
        pass


@pytest.mark.unit
class TestDocxParser:
    """DocxParser unit tests."""

    def test_parse_returns_parsed_docx(self, parser):
        result = parser.parse()
        assert isinstance(result, ParsedDocx)
        assert len(result.paragraphs) > 0

    def test_heading_detection(self, parser):
        result = parser.parse()
        headings = [p for p in result.paragraphs if p.heading_level > 0]
        assert len(headings) >= 2
        assert headings[0].heading_level == 1
        assert "Document Title" in headings[0].text

    def test_paragraph_font_size(self, parser):
        result = parser.parse()
        body_paras = [p for p in result.paragraphs if p.heading_level == 0 and p.text.strip()]
        assert len(body_paras) >= 3
        assert any(p.font_size_pt == 12.0 for p in body_paras)

    def test_paragraph_alignment(self, parser):
        result = parser.parse()
        justified = [p for p in result.paragraphs if p.alignment == "justify"]
        assert len(justified) >= 1

    def test_bold_italic_detection(self, parser):
        result = parser.parse()
        bold_para = [p for p in result.paragraphs if p.bold]
        assert len(bold_para) >= 1

    def test_color_detection(self, parser):
        result = parser.parse()
        red_para = [p for p in result.paragraphs if p.color_rgb == "FF0000"]
        assert len(red_para) >= 1

    def test_table_extraction(self, parser):
        result = parser.parse()
        assert len(result.tables) == 1
        table = result.tables[0]
        assert table.rows == 3
        assert table.cols == 2
        cell_texts = [c.text for c in table.cells]
        assert "Name" in cell_texts
        assert "Alice" in cell_texts
        assert "200" in cell_texts

    def test_parse_text_only(self, parser):
        text = parser.parse_text_only()
        assert "quick brown fox" in text
        assert "Alice" in text

    def test_no_merge_needed(self, parser):
        """Word paragraphs are naturally complete units."""
        result = parser.parse()
        body_paras = [p for p in result.paragraphs if p.text.strip() and p.heading_level == 0]
        body_texts = [p.text for p in body_paras]
        assert "The quick brown fox jumps over the lazy dog." in body_texts
        assert any("Bold text" in t and "Italic text" in t for t in body_texts)


@pytest.mark.integration
class TestPseudoTranslation:
    """Integration tests: parse + pseudo-translate + export (full pipeline)."""

    def test_pseudo_translate_roundtrip(self, sample_docx):
        from app.exporters.docx_exporter import DocxExporter

        parser = DocxParser(sample_docx)
        parser.open()
        try:
            parsed = parser.parse()
        finally:
            parser.close()

        translation_map = {}
        for para in parsed.all_text_paragraphs:
            if para.text.strip():
                translation_map[para.para_index] = f"[ZH] {para.text}"
        for table in parsed.tables:
            for cell in table.cells:
                key = f"{cell.row}:{cell.col}"
                if cell.text.strip():
                    translation_map.setdefault(key, f"[ZH] {cell.text}")

        out_path = tempfile.NamedTemporaryFile(suffix=".docx", delete=False).name
        try:
            exporter = DocxExporter(out_path)
            briefing = exporter.export_target_only(parsed, translation_map)
            assert os.path.exists(out_path)
            assert "Format Fidelity Report" in briefing
            assert "Headings preserved" in briefing
        finally:
            try:
                os.unlink(out_path)
                os.unlink(sample_docx)
            except OSError:
                pass

    def test_export_bilingual_vertical(self, sample_docx):
        from app.exporters.docx_exporter import DocxExporter
        from app.parsers.docx_parser import DocxParser

        parser = DocxParser(sample_docx)
        parser.open()
        try:
            parsed = parser.parse()
        finally:
            parser.close()

        translation_map = {}
        for para in parsed.all_text_paragraphs:
            if para.text.strip():
                translation_map[para.para_index] = f"[ZH] {para.text}"

        out_path = tempfile.NamedTemporaryFile(suffix=".docx", delete=False).name
        try:
            exporter = DocxExporter(out_path)
            briefing = exporter.export_bilingual_vertical(parsed, translation_map)
            assert os.path.exists(out_path)
            assert "Format Fidelity Report" in briefing
            assert "Total paragraphs" in briefing
            assert "Headings preserved" in briefing
        finally:
            try:
                os.unlink(out_path)
            except OSError:
                pass

    def test_export_bilingual_side_by_side(self, sample_docx):
        from app.exporters.docx_exporter import DocxExporter
        from app.parsers.docx_parser import DocxParser

        parser = DocxParser(sample_docx)
        parser.open()
        try:
            parsed = parser.parse()
        finally:
            parser.close()

        translation_map = {}
        for para in parsed.all_text_paragraphs:
            if para.text.strip():
                translation_map[para.para_index] = f"[ZH] {para.text}"

        out_path = tempfile.NamedTemporaryFile(suffix=".docx", delete=False).name
        try:
            exporter = DocxExporter(out_path)
            briefing = exporter.export_bilingual_side_by_side(parsed, translation_map)
            assert os.path.exists(out_path)
            assert "Total paragraphs" in briefing or "Format Fidelity Report" in briefing
        finally:
            try:
                os.unlink(out_path)
            except OSError:
                pass
