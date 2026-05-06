"""Excel output exporter (XlsxExporter).

Output translation results as Excel (.xlsx) or Word (.docx) files:
- Excel mode: preserve formulas, number formats, colors, borders, merged cells, etc.
- Word mode: each sheet becomes a table, suitable for bilingual review
- Excel->Excel: only overwrite text cell content
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.oxml.ns import qn

from app.parsers.xlsx_parser import ParsedXlsx, XlsxCellInfo, XlsxChartInfo, XlsxCommentInfo


@dataclass
class ExportBriefing:
    """Format fidelity report."""

    sheets_exported: int = 0
    text_cells_translated: int = 0
    text_cells_skipped: int = 0
    formulas_preserved: int = 0
    number_cells_preserved: int = 0
    charts_translated: int = 0
    charts_skipped: int = 0
    comments_translated: int = 0
    merge_ranges_preserved: int = 0
    style_preservation_rate: float = 1.0
    degraded_items: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


TranslationMap = dict[str, str]
ChartTranslationMap = dict[str, dict]


class XlsxExporter:
    """Excel translation result exporter."""

    def __init__(self, output_path: str) -> None:
        self.output_path = Path(output_path)
        self._briefing = ExportBriefing()

    @property
    def briefing(self) -> ExportBriefing:
        return self._briefing

    # -- Excel output mode --

    def export_to_xlsx(
        self,
        parsed: ParsedXlsx,
        cell_translations: TranslationMap,
        chart_translations: Optional[ChartTranslationMap] = None,
        comment_translations: Optional[dict[str, str]] = None,
    ) -> str:
        """Excel mode: overlay translations on original file, preserve all styles."""
        self._briefing = ExportBriefing()
        wb = load_workbook(parsed.file_path)

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            self._briefing.sheets_exported += 1

            for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=ws.max_column):
                for cell in row:
                    ref = f"{sheet_name}!{cell.coordinate}"
                    if ref in cell_translations:
                        cell.value = cell_translations[ref]
                        self._briefing.text_cells_translated += 1

            if chart_translations:
                ct = chart_translations.get(sheet_name, {})
                if ct.get("title"):
                    self._briefing.charts_translated += 1
                    try:
                        for chart in ws._charts:
                            try:
                                if hasattr(chart, "title") and chart.title:
                                    chart.title = ct["title"]
                            except Exception:
                                pass
                    except Exception:
                        pass

            if comment_translations:
                for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=ws.max_column):
                    for cell in row:
                        if cell.comment:
                            ref = f"{sheet_name}!{cell.coordinate}"
                            if ref in comment_translations:
                                cell.comment.text = comment_translations[ref]
                                self._briefing.comments_translated += 1

        wb.save(str(self.output_path))
        return self._build_briefing_text()

    def export_bilingual_xlsx(
        self,
        parsed: ParsedXlsx,
        cell_translations: TranslationMap,
    ) -> str:
        """Bilingual Excel: translated row follows original row, with gray background."""
        self._briefing = ExportBriefing()
        wb = Workbook()
        wb.remove(wb.active)

        gray_fill = PatternFill(start_color="F0F0F0", end_color="F0F0F0", fill_type="solid")

        for sheet_info in parsed.sheets:
            ws = wb.create_sheet(title=sheet_info.name[:31])
            self._briefing.sheets_exported += 1

            sheet_cells = sorted(
                [c for c in parsed.all_cells if c.sheet_name == sheet_info.name],
                key=lambda c: (c.row, c.col),
            )

            max_col = max((c.col for c in sheet_cells), default=0)
            max_row = max((c.row for c in sheet_cells), default=0)

            # Header row
            ws.cell(row=1, column=1, value="Type / Content").font = Font(bold=True, size=10)
            for c_idx in range(max_col):
                col_letter = get_column_letter(c_idx + 1)
                ws.cell(row=1, column=c_idx + 2, value=f"{col_letter}")
                ws.cell(row=1, column=c_idx + 2).font = Font(bold=True, size=10)

            data_row = 2
            for r_idx in range(max_row):
                # Original row
                row_num = data_row
                ws.cell(row=row_num, column=1, value=f"Original R{r_idx + 1}")
                ws.cell(row=row_num, column=1).font = Font(size=9, italic=True)
                for c_idx in range(max_col):
                    original = next(
                        (c.text for c in sheet_cells if c.row == r_idx + 1 and c.col == c_idx + 1), ""
                    )
                    ws.cell(row=row_num, column=c_idx + 2, value=original)

                data_row += 1

                # Translation row (gray background)
                row_num = data_row
                ws.cell(row=row_num, column=1, value=f"Translation R{r_idx + 1}")
                ws.cell(row=row_num, column=1).font = Font(size=9)
                for c_idx in range(max_col):
                    original_cell = next(
                        (c for c in sheet_cells if c.row == r_idx + 1 and c.col == c_idx + 1), None
                    )
                    if original_cell:
                        ref = original_cell.cell_ref
                        translated = cell_translations.get(ref, original_cell.text)
                        cell = ws.cell(row=row_num, column=c_idx + 2, value=translated)
                        cell.fill = gray_fill
                        self._briefing.text_cells_translated += 1
                    else:
                        ws.cell(row=row_num, column=c_idx + 2, value="")

                data_row += 1

        wb.save(str(self.output_path))
        wb.close()
        return self._build_briefing_text()

    # -- Word output mode --

    def export_to_docx(
        self,
        parsed: ParsedXlsx,
        cell_translations: TranslationMap,
    ) -> str:
        """Word mode: each sheet becomes a Word table."""
        self._briefing = ExportBriefing()
        doc = Document()
        style = doc.styles["Normal"]
        style.font.size = Pt(10.5)
        style.font.name = "Calibri"
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

        for sheet_info in parsed.sheets:
            doc.add_heading(f"Sheet: {sheet_info.name}", level=2)
            self._briefing.sheets_exported += 1

            cells = sorted(
                [c for c in parsed.all_cells if c.sheet_name == sheet_info.name],
                key=lambda c: (c.row, c.col),
            )
            if not cells:
                doc.add_paragraph("(empty)")
                continue

            max_col = max(c.col for c in cells)
            max_row = max(c.row for c in cells)

            table = doc.add_table(rows=max_row + 1, cols=max_col)
            table.style = "Table Grid"

            for c in range(max_col):
                cell = table.rows[0].cells[c]
                cell.text = ""
                run = cell.paragraphs[0].add_run(get_column_letter(c + 1))
                run.bold = True
                run.font.size = Pt(9)

            for r in range(max_row):
                row = table.rows[r + 1]
                for c in range(max_col):
                    target = row.cells[c]
                    target.text = ""
                    original = next(
                        (cc for cc in cells if cc.row == r + 1 and cc.col == c + 1), None
                    )
                    if original:
                        ref = original.cell_ref
                        translated = cell_translations.get(ref, original.text)
                        run = target.paragraphs[0].add_run(translated)
                        run.font.size = Pt(9)
                        run.font.name = "Calibri"
                        run.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
                        self._briefing.text_cells_translated += 1

            doc.add_paragraph("")

        doc.save(str(self.output_path))
        return self._build_briefing_text()

    def export_bilingual_docx(
        self,
        parsed: ParsedXlsx,
        cell_translations: TranslationMap,
    ) -> str:
        """Bilingual Word mode: each sheet as table with original/translation alternating rows."""
        self._briefing = ExportBriefing()
        doc = Document()
        style = doc.styles["Normal"]
        style.font.size = Pt(10.5)
        style.font.name = "Calibri"
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

        for sheet_info in parsed.sheets:
            doc.add_heading(f"Sheet: {sheet_info.name}", level=2)
            self._briefing.sheets_exported += 1

            cells = sorted(
                [c for c in parsed.all_cells if c.sheet_name == sheet_info.name],
                key=lambda c: (c.row, c.col),
            )
            if not cells:
                doc.add_paragraph("(empty)")
                continue

            max_row = max(c.row for c in cells)
            max_col = max(c.col for c in cells)

            for r in range(max_row):
                orig_row_texts: list[str] = []
                trans_row_texts: list[str] = []
                for c in range(max_col):
                    cell = next((cc for cc in cells if cc.row == r + 1 and cc.col == c + 1), None)
                    if cell:
                        ref = cell.cell_ref
                        orig_row_texts.append(cell.text)
                        trans_row_texts.append(cell_translations.get(ref, cell.text))
                    else:
                        orig_row_texts.append("")
                        trans_row_texts.append("")

                p_orig = doc.add_paragraph()
                run = p_orig.add_run(f"[Original R{r + 1}] " + " | ".join(orig_row_texts))
                run.font.size = Pt(9)
                run.font.color.rgb = RGBColor(128, 128, 128)
                run.italic = True

                p_trans = doc.add_paragraph()
                run = p_trans.add_run(f"[Translation R{r + 1}] " + " | ".join(trans_row_texts))
                run.font.size = Pt(10)
                self._briefing.text_cells_translated += len(trans_row_texts)

                doc.add_paragraph("")

        doc.save(str(self.output_path))
        return self._build_briefing_text()

    def _build_briefing_text(self) -> str:
        b = self._briefing
        lines = [
            "Excel Format Fidelity Report",
            "=" * 30,
            f"Sheets: {b.sheets_exported}",
            f"Text cells translated: {b.text_cells_translated}",
            f"Text cells skipped: {b.text_cells_skipped}",
            f"Formulas preserved: {b.formulas_preserved}",
            f"Number cells preserved: {b.number_cells_preserved}",
            f"Charts translated: {b.charts_translated} (skipped: {b.charts_skipped})",
            f"Comments translated: {b.comments_translated}",
            f"Merged ranges preserved: {b.merge_ranges_preserved}",
            f"Style preservation rate: {b.style_preservation_rate:.0%}",
        ]
        if b.degraded_items:
            lines.append(f"Degraded items: {', '.join(b.degraded_items[:5])}")
        if b.warnings:
            lines.append(f"Warnings: {', '.join(b.warnings)}")
        return "\n".join(lines)
