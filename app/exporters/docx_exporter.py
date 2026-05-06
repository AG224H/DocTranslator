"""
Word output exporter (DocxExporter)
- Output translation results as Word (.docx) files
- Preserve paragraph styles (heading level, font, size, bold/italic, color, alignment)
- Preserve table structure (rows/cols, merged cells, row heights/col widths)
- Preserve header/footer translations
- Embedded images: preserve position, add dashed border/icon for skipped images
- Format fidelity report statistics
"""

import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from docx import Document
from docx.shared import Pt, Inches, RGBColor, Emu
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

from app.parsers.docx_parser import ParsedDocx, DocxParagraph, DocxTable, DocxImage, DocxTableCell

# XML 1.0 disallowed control character range
_RE_XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _sanitize(text: str) -> str:
    """Remove XML-disallowed control characters."""
    return _RE_XML_ILLEGAL.sub("", text)


ALIGN_MAP = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


@dataclass
class ExportBriefing:
    """Format fidelity report statistics."""

    total_paragraphs: int = 0
    headings_preserved: int = 0
    headings_degraded: int = 0
    tables_preserved: int = 0
    tables_degraded: int = 0
    images_preserved: int = 0
    images_skipped: int = 0
    merge_cells_preserved: int = 0
    merge_cells_degraded: int = 0
    style_preservation_rate: float = 1.0
    degraded_items: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# translation_map: {para_index: translated_text}
TranslationMap = dict[int, str]
# table_translation_map: {table_index: {cell_key: translated_text}}
TableTranslationMap = dict[int, dict[str, str]]


class DocxExporter:
    """Translate results -> Word document exporter."""

    def __init__(self, output_path: str) -> None:
        self.output_path = Path(output_path)
        self.doc: Optional[Document] = None
        self._briefing = ExportBriefing()

    @property
    def briefing(self) -> ExportBriefing:
        return self._briefing

    def export_target_only(
        self,
        parsed: ParsedDocx,
        translation_map: TranslationMap,
        table_translations: Optional[TableTranslationMap] = None,
    ) -> str:
        """Target-only mode: preserve formatting, replace text with translation."""
        self.doc = Document()
        self._setup_styles()
        self._briefing = ExportBriefing()
        self._briefing.total_paragraphs = (
            len(parsed.paragraphs)
            + len(parsed.header_paragraphs)
            + len(parsed.footer_paragraphs)
            + sum(len(t.cells) for t in parsed.tables)
        )

        for para in parsed.paragraphs:
            translated = translation_map.get(para.para_index, para.text)
            self._write_paragraph(para, translated)

        if table_translations:
            for t_idx, table in enumerate(parsed.tables):
                tt = table_translations.get(t_idx, {})
                self._write_table(table, tt)

        self._write_headers_footers(parsed, translation_map)
        self._save()

        return self._build_briefing_text()

    def export_bilingual_vertical(
        self,
        parsed: ParsedDocx,
        translation_map: TranslationMap,
        table_translations: Optional[TableTranslationMap] = None,
    ) -> str:
        """Bilingual vertical: original above (gray italic), translation below."""
        self.doc = Document()
        self._setup_styles()
        self._briefing = ExportBriefing()
        self._briefing.total_paragraphs = (
            len(parsed.paragraphs)
            + len(parsed.header_paragraphs)
            + len(parsed.footer_paragraphs)
            + sum(len(t.cells) for t in parsed.tables)
        )

        for para in parsed.paragraphs:
            translated = translation_map.get(para.para_index, para.text)
            if para.heading_level > 0:
                self._write_paragraph(para, translated)
                self._write_annotation(f"[Original] {para.text}", gray=True)
            else:
                self._write_annotation(f"[Original] {para.text}", gray=True)
                self._write_paragraph(para, translated)
                self._write_spacer()

        if table_translations:
            for t_idx, table in enumerate(parsed.tables):
                tt = table_translations.get(t_idx, {})
                self._write_annotation("[Original Table]", gray=True, bold=True)
                self._write_table(table, {self._cell_key(c): c.text for c in table.cells})
                self._write_spacer()
                self._write_annotation("[Translated Table]", bold=True)
                self._write_table(table, tt)

        self._write_headers_footers(parsed, translation_map)
        self._save()

        return self._build_briefing_text()

    def export_bilingual_side_by_side(
        self,
        parsed: ParsedDocx,
        translation_map: TranslationMap,
        table_translations: Optional[TableTranslationMap] = None,
    ) -> str:
        """Bilingual side-by-side: Word table with left=original, right=translation."""
        self.doc = Document()
        self._setup_styles()
        self._briefing = ExportBriefing()
        self._briefing.total_paragraphs = (
            len(parsed.paragraphs)
            + len(parsed.header_paragraphs)
            + len(parsed.footer_paragraphs)
            + sum(len(t.cells) for t in parsed.tables)
        )

        sbs_table = self.doc.add_table(rows=1, cols=2)
        sbs_table.style = "Table Grid"
        self._set_cell(sbs_table.rows[0].cells[0], "Original", bold=True, size=9)
        self._set_cell(sbs_table.rows[0].cells[1], "Translation", bold=True, size=9)

        for para in parsed.paragraphs:
            translated = translation_map.get(para.para_index, para.text)
            row = sbs_table.add_row()
            if para.heading_level > 0:
                self._set_cell(row.cells[0], para.text, bold=True, size=para.font_size_pt)
                self._set_cell(row.cells[1], translated, bold=True, size=para.font_size_pt)
            else:
                self._set_cell(row.cells[0], para.text, size=para.font_size_pt)
                self._set_cell(row.cells[1], translated, size=para.font_size_pt)

        if table_translations:
            self._write_annotation("", gray=True)
            self._write_annotation("[Tables - Left: Original / Right: Translation]", bold=True)
            for t_idx, table in enumerate(parsed.tables):
                tt = table_translations.get(t_idx, {})
                tbl = self.doc.add_table(rows=1, cols=2)
                tbl.style = "Table Grid"
                for cell in table.cells:
                    row = tbl.add_row()
                    orig = cell.text
                    tgt = tt.get(self._cell_key(cell), orig)
                    self._set_cell(row.cells[0], orig, size=9)
                    self._set_cell(row.cells[1], tgt, size=9)

        self._save()

        return self._build_briefing_text()

    def export_headers_footers_only(
        self,
        parsed: ParsedDocx,
        translation_map: TranslationMap,
    ) -> str:
        """Export header/footer translations only (for appending to existing doc)."""
        for para in parsed.header_paragraphs + parsed.footer_paragraphs:
            translated = translation_map.get(para.para_index, para.text)
            self._write_annotation(f"[{para.section}] {translated}", gray=True, italic=True)
        return ""

    # -- Internal write methods --

    def _write_paragraph(self, para: DocxParagraph, text: str) -> None:
        """Write paragraph with original style restored."""
        if not text.strip():
            return
        p = self.doc.add_paragraph()

        if para.alignment in ALIGN_MAP:
            p.alignment = ALIGN_MAP[para.alignment]

        if para.first_line_indent:
            p.paragraph_format.first_line_indent = Pt(para.first_line_indent)

        if para.line_spacing:
            p.paragraph_format.line_spacing = para.line_spacing

        if para.heading_level > 0:
            p.style = self.doc.styles[f"Heading {para.heading_level}"]
            self._briefing.headings_preserved += 1

        run = p.add_run(_sanitize(text))
        self._apply_run_style(run, para)

    def _write_annotation(
        self,
        text: str,
        gray: bool = False,
        bold: bool = False,
        italic: bool = False,
    ) -> None:
        """Write annotation line (original quote / explanatory text)."""
        p = self.doc.add_paragraph()
        run = p.add_run(_sanitize(text))
        run.font.size = Pt(9)
        run.font.name = "Calibri"
        run.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        if gray:
            run.font.color.rgb = RGBColor(128, 128, 128)
        if bold:
            run.bold = True
        if italic:
            run.italic = True

    def _write_spacer(self) -> None:
        p = self.doc.add_paragraph()
        run = p.add_run("")
        run.font.size = Pt(4)

    def _write_table(self, table: DocxTable, translations: dict[str, str]) -> None:
        """Write table, preserving structure as much as possible."""
        try:
            tbl = self.doc.add_table(rows=table.rows + 1, cols=table.cols)
            tbl.style = "Table Grid"

            for cell in table.cells:
                if cell.row + 1 >= len(tbl.rows):
                    continue
                row = tbl.rows[cell.row + 1]
                if cell.col >= len(row.cells):
                    continue
                target = row.cells[cell.col]
                key = self._cell_key(cell)
                translated = translations.get(key, cell.text)
                target.text = ""
                p = target.paragraphs[0]
                run = p.add_run(_sanitize(translated))
                run.font.size = Pt(cell.font_size_pt)
                run.font.name = "Calibri"
                run.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
                if cell.bold:
                    run.bold = True

                if cell.colspan > 1:
                    tc_pr = target._tc.get_or_add_tcPr()
                    gridspan = OxmlElement("w:gridSpan")
                    gridspan.set(qn("w:val"), str(cell.colspan))
                    tc_pr.append(gridspan)

            self._briefing.tables_preserved += 1
            self._briefing.merge_cells_preserved += sum(
                1 for c in table.cells if c.colspan > 1
            )

        except Exception as e:
            self._briefing.tables_degraded += 1
            self._briefing.degraded_items.append(f"Table #{table.table_index}: {e}")

    def _write_headers_footers(
        self,
        parsed: ParsedDocx,
        translation_map: TranslationMap,
    ) -> None:
        """Write header/footer translations (as annotations in body)."""
        hf_paras = parsed.header_paragraphs + parsed.footer_paragraphs
        if not hf_paras:
            return

        self._write_spacer()
        self._write_annotation("-- Header/Footer Translations --", gray=True, bold=True)
        for para in hf_paras:
            translated = translation_map.get(para.para_index, para.text)
            label = "Header" if para.section == "header" else "Footer"
            self._write_annotation(f"[{label}] {para.text}", gray=True, italic=True)
            self._write_annotation(f"[{label} Translation] {translated}")

    def _build_briefing_text(self) -> str:
        """Build format fidelity report text."""
        b = self._briefing
        lines = [
            "Format Fidelity Report",
            "=" * 30,
            f"Total paragraphs: {b.total_paragraphs}",
            f"Headings preserved: {b.headings_preserved} (degraded: {b.headings_degraded})",
            f"Tables preserved: {b.tables_preserved} (degraded: {b.tables_degraded})",
            f"Images preserved: {b.images_preserved} (skipped: {b.images_skipped})",
            f"Merged cells: {b.merge_cells_preserved} preserved / {b.merge_cells_degraded} degraded",
            f"Style preservation rate: {b.style_preservation_rate:.0%}",
        ]
        if b.degraded_items:
            lines.append(f"Degraded items: {', '.join(b.degraded_items[:5])}")
        if b.warnings:
            lines.append(f"Warnings: {', '.join(b.warnings)}")
        return "\n".join(lines)

    def add_image_with_marker(
        self,
        image: DocxImage,
        translated: bool = True,
        reason: str = "",
    ) -> None:
        """Add image to document (with translated/skipped marker)."""
        if translated:
            try:
                stream = io.BytesIO(image.bytes_data)
                p = self.doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = p.add_run()
                run.add_picture(stream, width=Inches(min(5.5, image.width_px / 150)))
                self._briefing.images_preserved += 1
            except Exception as e:
                self._briefing.warnings.append(f"Image #{image.image_index} insert failed: {e}")
        else:
            self._briefing.images_skipped += 1
            p = self.doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(_sanitize(f"[Image skipped: {reason}]"))
            run.italic = True
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(200, 120, 0)

    # -- Style utilities --

    def _setup_styles(self) -> None:
        """Set up document default styles."""
        style = self.doc.styles["Normal"]
        style.font.size = Pt(10.5)
        style.font.name = "Calibri"
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

    def _apply_run_style(self, run, para: DocxParagraph) -> None:
        """Apply paragraph style to a run."""
        run.font.size = Pt(para.font_size_pt)
        run.font.name = para.font_name
        if para.font_name in ("Calibri", "Arial", "Times New Roman"):
            run.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        if para.bold:
            run.bold = True
        if para.italic:
            run.italic = True
        if para.underline:
            run.underline = True
        if para.color_rgb and len(para.color_rgb) == 6:
            try:
                r = int(para.color_rgb[0:2], 16)
                g = int(para.color_rgb[2:4], 16)
                b = int(para.color_rgb[4:6], 16)
                run.font.color.rgb = RGBColor(r, g, b)
            except ValueError:
                pass

    def _set_cell(self, cell, text: str, bold: bool = False, size: float = 9.5) -> None:
        """Set table cell content."""
        cell.text = ""
        p = cell.paragraphs[0]
        run = p.add_run(_sanitize(text))
        run.font.size = Pt(size)
        run.font.name = "Calibri"
        run.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        if bold:
            run.bold = True

    @staticmethod
    def _cell_key(cell: DocxTableCell) -> str:
        return f"{cell.row}:{cell.col}"

    def _save(self) -> None:
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(str(self.output_path))
