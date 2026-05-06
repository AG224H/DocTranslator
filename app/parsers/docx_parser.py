"""Word document parser (DocxParser).

Uses python-docx to parse Word documents:
- Extract paragraph styles (heading level H1-H6, font, size, bold/italic, color, alignment)
- Extract table structure (rows/cols, merged cells, row height/col width)
- Extract header/footer text
- Extract embedded images and record position
- Word files naturally have no text fragmentation issues; segment merging is not needed.
"""

import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, Inches, Emu, RGBColor


@dataclass
class DocxParagraph:
    """Word paragraph with complete style information."""

    text: str
    para_index: int
    style_name: str = "Normal"
    heading_level: int = 0
    font_name: str = "Calibri"
    font_size_pt: float = 10.5
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color_rgb: str = ""
    alignment: str = "left"
    first_line_indent: Optional[float] = None
    line_spacing: float = 1.15
    section: str = "body"
    source: str = ""
    image_index: Optional[int] = None


@dataclass
class DocxTableCell:
    """Word table cell."""

    text: str
    row: int
    col: int
    rowspan: int = 1
    colspan: int = 1
    bold: bool = False
    font_size_pt: float = 10.0
    alignment: str = "left"


@dataclass
class DocxTable:
    """Word table structure."""

    table_index: int
    rows: int
    cols: int
    cells: list[DocxTableCell] = field(default_factory=list)


@dataclass
class DocxImage:
    """Word embedded image."""

    image_index: int
    bytes_data: bytes
    ext: str
    width_px: int
    height_px: int
    para_index: Optional[int]
    content_type: str = ""


@dataclass
class ParsedDocx:
    """Parsed Word document."""

    file_path: str
    paragraphs: list[DocxParagraph] = field(default_factory=list)
    tables: list[DocxTable] = field(default_factory=list)
    images: list[DocxImage] = field(default_factory=list)
    header_paragraphs: list[DocxParagraph] = field(default_factory=list)
    footer_paragraphs: list[DocxParagraph] = field(default_factory=list)

    @property
    def all_text_paragraphs(self) -> list[DocxParagraph]:
        """Return all translatable paragraphs (body + headers + footers)."""
        return self.paragraphs + self.header_paragraphs + self.footer_paragraphs


ALIGN_MAP = {
    WD_ALIGN_PARAGRAPH.LEFT: "left",
    WD_ALIGN_PARAGRAPH.CENTER: "center",
    WD_ALIGN_PARAGRAPH.RIGHT: "right",
    WD_ALIGN_PARAGRAPH.JUSTIFY: "justify",
}


class DocxParser:
    """Word document parser."""

    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self._doc: Optional[DocxDocument] = None

    def open(self) -> None:
        self._doc = DocxDocument(self.file_path)

    def close(self) -> None:
        self._doc = None

    def parse(self) -> ParsedDocx:
        """Fully parse a Word document."""
        if self._doc is None:
            self.open()
        doc = self._doc

        parsed = ParsedDocx(file_path=self.file_path)
        para_idx = 0
        image_idx = 0

        for para in doc.paragraphs:
            dp = self._parse_paragraph(para, para_idx, "body")
            parsed.paragraphs.append(dp)
            para_idx += 1

            for run in para.runs:
                imgs = self._extract_run_images(run, para_idx - 1, image_idx)
                for img in imgs:
                    parsed.images.append(img)
                    image_idx += 1

        for t_idx, table in enumerate(doc.tables):
            parsed.tables.append(self._parse_table(table, t_idx, para_idx))
            para_idx += len(table.rows) * len(table.columns)

        for section in doc.sections:
            header = section.header
            if header and not header.is_linked_to_previous:
                for para in header.paragraphs:
                    dp = self._parse_paragraph(para, para_idx, "header")
                    parsed.header_paragraphs.append(dp)
                    para_idx += 1

            footer = section.footer
            if footer and not footer.is_linked_to_previous:
                for para in footer.paragraphs:
                    dp = self._parse_paragraph(para, para_idx, "footer")
                    parsed.footer_paragraphs.append(dp)
                    para_idx += 1

        return parsed

    def _parse_paragraph(self, para, idx: int, section: str) -> DocxParagraph:
        """Parse a single paragraph with all style information."""
        text = para.text.strip()
        style_name = para.style.name if para.style else "Normal"
        heading_level = self._get_heading_level(style_name)

        font_name = "Calibri"
        font_size_pt = 10.5
        bold = False
        italic = False
        underline = False
        color_rgb = "000000"

        for run in para.runs:
            if run.font.name:
                font_name = run.font.name
            if run.font.size:
                font_size_pt = run.font.size.pt
            if run.bold is not None:
                bold = run.bold
            if run.italic is not None:
                italic = run.italic
            if run.underline is not None:
                underline = run.underline
            if run.font.color and run.font.color.rgb:
                color_rgb = str(run.font.color.rgb)

        alignment = "left"
        if para.alignment is not None:
            alignment = ALIGN_MAP.get(para.alignment, "left")
        elif para.paragraph_format.alignment is not None:
            alignment = ALIGN_MAP.get(para.paragraph_format.alignment, "left")

        first_line_indent = None
        fmt = para.paragraph_format
        if fmt.first_line_indent:
            first_line_indent = fmt.first_line_indent.pt

        line_spacing = 1.15
        if fmt.line_spacing:
            line_spacing = fmt.line_spacing

        return DocxParagraph(
            text=text,
            para_index=idx,
            style_name=style_name,
            heading_level=heading_level,
            font_name=font_name,
            font_size_pt=font_size_pt,
            bold=bold,
            italic=italic,
            underline=underline,
            color_rgb=color_rgb,
            alignment=alignment,
            first_line_indent=first_line_indent,
            line_spacing=line_spacing,
            section=section,
        )

    def _get_heading_level(self, style_name: str) -> int:
        """Infer heading level from style name."""
        m = re.search(r"heading\s*(\d)", style_name, re.IGNORECASE)
        if m:
            return int(m.group(1))
        m = re.search(r"title\s*(\d)", style_name, re.IGNORECASE)
        if m:
            return int(m.group(1))
        return 0

    def _parse_table(self, table, t_idx: int, start_para_idx: int) -> DocxTable:
        """Parse table structure."""
        rows = len(table.rows)
        cols = max(len(row.cells) for row in table.rows) if rows > 0 else 0

        cells: list[DocxTableCell] = []
        vmerge_active: dict[int, tuple[int, int]] = {}

        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                text = cell.text.strip()
                bold = False
                size = 10.0
                align = "left"
                for para in cell.paragraphs:
                    for run in para.runs:
                        if run.bold:
                            bold = True
                        if run.font.size:
                            size = run.font.size.pt

                tc_pr = cell._tc.tcPr
                colspan = 1
                if tc_pr is not None:
                    gridspan = tc_pr.find(qn("w:gridSpan"))
                    if gridspan is not None:
                        colspan = int(gridspan.get(qn("w:val"), "1"))
                    vmerge = tc_pr.find(qn("w:vMerge"))
                    if vmerge is not None:
                        val = vmerge.get(qn("w:val"))
                        if val == "restart":
                            vmerge_active[c_idx] = (r_idx, r_idx)
                        elif c_idx in vmerge_active:
                            start_r, _ = vmerge_active[c_idx]
                            vmerge_active[c_idx] = (start_r, r_idx)

                cells.append(DocxTableCell(
                    text=text,
                    row=r_idx,
                    col=c_idx,
                    colspan=colspan,
                    bold=bold,
                    font_size_pt=size,
                    alignment=align,
                ))

        for col, (start_r, end_r) in vmerge_active.items():
            actual_rowspan = end_r - start_r + 1
            if actual_rowspan > 1:
                for cell in cells:
                    if cell.col == col and cell.row == start_r:
                        cell.rowspan = actual_rowspan
                        break

        return DocxTable(table_index=t_idx, rows=rows, cols=cols, cells=cells)

    def _extract_run_images(self, run, para_idx: int, start_idx: int) -> list[DocxImage]:
        """Extract embedded images from a run."""
        images: list[DocxImage] = []
        drawing_elements = run._element.findall(qn("w:drawing"))
        for draw in drawing_elements:
            blip = draw.find(f'.//{qn("a:blip")}')
            ext_elem = draw.find(f'.//{qn("wp:extent")}')
            if blip is not None:
                embed_id = blip.get(qn("r:embed"))
                if embed_id and self._doc:
                    try:
                        image_part = self._doc.part.related_parts[embed_id]
                        img_bytes = image_part.blob
                        ext = Path(image_part.partname).suffix.lstrip(".")
                    except Exception:
                        continue

                    width_px = 100
                    height_px = 100
                    if ext_elem is not None:
                        cx = int(ext_elem.get("cx", "0"))
                        cy = int(ext_elem.get("cy", "0"))
                        width_px = cx // 9525
                        height_px = cy // 9525

                    images.append(DocxImage(
                        image_index=start_idx + len(images),
                        bytes_data=img_bytes,
                        ext=ext,
                        width_px=width_px,
                        height_px=height_px,
                        para_index=para_idx,
                    ))
        return images

    def parse_text_only(self) -> str:
        """Quickly extract all text (for preview)."""
        if self._doc is None:
            self.open()
        texts: list[str] = []
        for para in self._doc.paragraphs:
            if para.text.strip():
                texts.append(para.text.strip())
        for table in self._doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        texts.append(cell.text.strip())
        return "\n".join(texts)
