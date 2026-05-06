"""
PDF → Word 输出器 (PdfToDocxExporter)
- PDF 翻译结果统一输出为 Word (.docx)
- 支持两种双语对照粒度：
  - 页级 (page)：原文整页 → 译文整页（默认）
  - 段级 (segment)：原文段 → 译文段交替
- 格式还原：字体映射、字号保留、粗斜体、对齐、标题层级
- 格式还原简报
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from app.parsers.segment_merger import MergedSegment

# XML 1.0 不允许的控制字符范围
_RE_XML_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

# 字体映射：PDF 字体 → Word 中文字体
FONT_FAMILY_SERIF = "宋体"
FONT_FAMILY_SANS = "微软雅黑"
FONT_FAMILY_DEFAULT = "微软雅黑"

# 字号缩放上限（中文适配，最多缩小 15%）
SIZE_MIN_RATIO = 0.85

# 对齐映射
ALIGN_MAP = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


def _sanitize(text: str) -> str:
    """移除 XML 不允许的控制字符。"""
    return _RE_XML_ILLEGAL.sub("", text)


def _is_serif_font(font_name: str) -> bool:
    """判断字体名是否属于衬线字体。"""
    fn = font_name.lower()
    serif_keywords = ("times", "georgia", "garamond", "cambria", "palatino",
                      "advot", "baskerville", "caslon", "bookman", "century")
    return any(kw in fn for kw in serif_keywords)


def _map_font(font_name: str) -> str:
    """将 PDF 字体映射到 Word 中文字体。"""
    if _is_serif_font(font_name):
        return FONT_FAMILY_SERIF
    return FONT_FAMILY_SANS


@dataclass
class FormatBriefing:
    """格式还原简报。"""
    headings_preserved: int = 0
    font_names_mapped: int = 0
    font_sizes_preserved: int = 0
    bold_preserved: int = 0
    italic_preserved: int = 0
    alignments_preserved: int = 0
    degraded_fonts: int = 0
    degraded_sizes: int = 0
    lost_elements: int = 0
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"格式还原简报",
            f"  标题层级保留: {self.headings_preserved}",
            f"  字体映射: {self.font_names_mapped} (降级: {self.degraded_fonts})",
            f"  字号保留: {self.font_sizes_preserved} (降级: {self.degraded_sizes})",
            f"  粗体保留: {self.bold_preserved}",
            f"  斜体保留: {self.italic_preserved}",
            f"  对齐保留: {self.alignments_preserved}",
            f"  格式丢失: {self.lost_elements}",
        ]
        if self.warnings:
            lines.append(f"  警告: {len(self.warnings)} 条")
            for w in self.warnings[:5]:
                lines.append(f"    - {w}")
        return "\n".join(lines)


class PdfToDocxExporter:
    """PDF 翻译结果 → Word 文档输出器。"""

    def __init__(self, output_path: str) -> None:
        self.output_path = Path(output_path)
        self.doc = Document()
        self._briefing = FormatBriefing()

        # 设置默认样式
        style = self.doc.styles["Normal"]
        style.font.size = Pt(10.5)
        style.font.name = "Calibri"
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

    def export_target_only(self, segments: list[MergedSegment]) -> None:
        """仅译文模式：只输出翻译后内容。"""
        for seg in segments:
            text = getattr(seg, 'target_text', seg.text)
            src_blocks = seg.source_blocks
            if seg.segment_type == "heading":
                level = min(src_blocks[0].heading_level or 2, 6) if src_blocks else 2
                self._add_heading(text, level=level)
            else:
                self._add_paragraph_with_format(text, src_blocks[0] if src_blocks else None)
        self._save()

    def export_bilingual_vertical(
        self,
        segments: list[tuple[MergedSegment, str]],  # [(原文段, 译文), ...]
        granularity: str = "page",
    ) -> None:
        """双语对照-上下排列。"""
        if granularity == "page":
            self._export_page_level(segments, is_vertical=True)
        else:
            self._export_segment_level(segments, is_vertical=True)

    def export_bilingual_side_by_side(
        self,
        segments: list[tuple[MergedSegment, str]],
        granularity: str = "page",
    ) -> None:
        """双语对照-双栏并排。"""
        if granularity == "page":
            self._export_page_level(segments, is_vertical=False)
        else:
            self._export_segment_level(segments, is_vertical=False)

    # ─── 页级对照 ─────────────────────────────────────────

    def _export_page_level(
        self,
        segments: list[tuple[MergedSegment, str]],
        is_vertical: bool = True,
    ) -> None:
        """页级对照：每页先输出所有原文，再输出所有译文。"""
        pages: dict[int, list[tuple[MergedSegment, str]]] = {}
        for seg, translation in segments:
            page = seg.page_num
            pages.setdefault(page, []).append((seg, translation))

        first_page = True
        for page_num in sorted(pages.keys()):
            if not first_page:
                self.doc.add_page_break()
            first_page = False

            items = pages[page_num]

            # 页分隔标题
            self._add_page_separator(page_num, is_source=True)

            # 原文部分
            for orig_seg, _translation in items:
                self._add_original_segment(orig_seg)

            self.doc.add_page_break()

            # 页分隔标题
            self._add_page_separator(page_num, is_source=False)

            # 译文部分
            for orig_seg, translation in items:
                self._add_translated_segment(orig_seg, translation, is_vertical)

        self._save()

    def _add_page_separator(self, page_num: int, is_source: bool) -> None:
        """添加页级别分隔线。"""
        page_display = page_num + 1  # 转为 1-indexed
        label = f"— 第 {page_display} 页 {'原文' if is_source else '译文'} —"
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(_sanitize(label))
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(100, 100, 100)
        run.italic = True

        # 细横线
        from docx.oxml import OxmlElement
        pPr = p._element.get_or_add_pPr()
        pBdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "2")
        bottom.set(qn("w:space"), "1")
        bottom.set(qn("w:color"), "999999")
        pBdr.append(bottom)
        pPr.append(pBdr)

    def _add_original_segment(self, seg: MergedSegment) -> None:
        """输出原文段落（保留原始格式）。"""
        if seg.segment_type == "heading":
            level = min(seg.source_blocks[0].heading_level or 2, 6) if seg.source_blocks else 2
            self._add_heading(seg.text, level=level)
        else:
            blk = seg.source_blocks[0] if seg.source_blocks else None
            self._add_paragraph_with_format(
                f"[EN] {seg.text}",
                blk,
                italic=True,
                color=RGBColor(100, 100, 100),
            )

    def _add_translated_segment(
        self,
        seg: MergedSegment,
        translation: str,
        is_vertical: bool = True,
    ) -> None:
        """输出译文段落。"""
        if seg.segment_type == "heading":
            level = min(seg.source_blocks[0].heading_level or 2, 6) if seg.source_blocks else 2
            self._add_heading(translation, level=level)
        else:
            blk = seg.source_blocks[0] if seg.source_blocks else None
            self._add_paragraph_with_format(translation, blk)

    # ─── 段级对照 ─────────────────────────────────────────

    def _export_segment_level(
        self,
        segments: list[tuple[MergedSegment, str]],
        is_vertical: bool = True,
    ) -> None:
        """段级对照：原文段 → 译文段交替排列。"""
        if is_vertical:
            for orig_seg, translation in segments:
                if orig_seg.segment_type == "heading":
                    level = min(orig_seg.source_blocks[0].heading_level or 2, 6) if orig_seg.source_blocks else 2
                    self._add_heading(translation, level=level)
                    self._add_paragraph(
                        f"[原文] {orig_seg.text}",
                        italic=True, color=RGBColor(128, 128, 128),
                    )
                else:
                    blk = orig_seg.source_blocks[0] if orig_seg.source_blocks else None
                    self._add_paragraph_with_format(
                        f"[原文] {orig_seg.text}", blk,
                        italic=True, color=RGBColor(128, 128, 128),
                    )
                    self._add_paragraph_with_format(
                        f"[译文] {translation}", blk,
                    )
                    self._add_paragraph("")
        else:
            table = self.doc.add_table(rows=1, cols=2)
            table.style = "Table Grid"
            hdr = table.rows[0]
            self._set_cell(hdr.cells[0], "原文 (Original)", bold=True)
            self._set_cell(hdr.cells[1], "译文 (Translation)", bold=True)
            for orig_seg, translation in segments:
                row = table.add_row()
                self._set_cell(row.cells[0], orig_seg.text)
                self._set_cell(row.cells[1], translation)

        self._save()

    def export_complex_layout_notice(self, message: str) -> None:
        """在文档顶部插入复杂版式提示框。"""
        para = self.doc.add_paragraph()
        run = para.add_run(message)
        run.bold = True
        run.font.size = Pt(11)
        run.font.color.rgb = RGBColor(200, 120, 0)
        self.doc.add_paragraph("")

    # ─── 格式感知输出 ─────────────────────────────────────

    def _add_heading(self, text: str, level: int = 2) -> None:
        p = self.doc.add_heading(text, level=level)
        for run in p.runs:
            run.font.name = "Calibri"
            run.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        self._briefing.headings_preserved += 1

    def _add_paragraph(
        self,
        text: str,
        italic: bool = False,
        color: Optional[RGBColor] = None,
    ) -> None:
        p = self.doc.add_paragraph()
        run = p.add_run(_sanitize(text))
        run.font.size = Pt(10.5)
        run.font.name = "Calibri"
        run.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        if italic:
            run.italic = True
        if color:
            run.font.color.rgb = color

    def _add_paragraph_with_format(
        self,
        text: str,
        source_block,  # TextBlock or None
        italic: bool = False,
        color: Optional[RGBColor] = None,
    ) -> None:
        """按源格式添加段落。"""
        p = self.doc.add_paragraph()
        run = p.add_run(_sanitize(text))

        if source_block is not None:
            # 字体映射
            cn_font = _map_font(source_block.font_name)
            run.font.name = "Calibri"
            run.element.rPr.rFonts.set(qn("w:eastAsia"), cn_font)
            self._briefing.font_names_mapped += 1

            # 字号保留（允许缩小最多 15%）
            orig_size = source_block.font_size
            if orig_size > 3.0:
                target_size = max(orig_size * SIZE_MIN_RATIO, 7.0)
                run.font.size = Pt(target_size)
                if abs(target_size - orig_size) > 0.5:
                    self._briefing.degraded_sizes += 1
                else:
                    self._briefing.font_sizes_preserved += 1
            else:
                run.font.size = Pt(10.5)

            # 粗体
            if source_block.is_bold:
                run.bold = True
                self._briefing.bold_preserved += 1

            # 斜体
            if source_block.is_italic:
                run.italic = True
                self._briefing.italic_preserved += 1

            # 对齐方式
            if source_block.alignment in ALIGN_MAP:
                p.alignment = ALIGN_MAP[source_block.alignment]
                self._briefing.alignments_preserved += 1
        else:
            run.font.size = Pt(10.5)
            run.font.name = "Calibri"
            run.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_FAMILY_DEFAULT)

        # 覆盖样式
        if italic:
            run.italic = True
        if color:
            run.font.color.rgb = color

    def _set_cell(self, cell, text: str, bold: bool = False) -> None:
        cell.text = ""
        p = cell.paragraphs[0]
        run = p.add_run(_sanitize(text))
        run.font.size = Pt(9.5)
        run.font.name = "Calibri"
        run.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        if bold:
            run.bold = True

    def add_skipped_image_marker(
        self,
        image_bytes: bytes,
        image_ext: str = "png",
        reason: str = "此图已智能跳过翻译",
    ) -> None:
        """在 Word 中插入带虚线边框标记的图片（自动跳过模式）。"""
        import io
        from docx.oxml import OxmlElement

        p = self.doc.add_paragraph()
        run = p.add_run(f"[图片] {reason}")
        run.italic = True
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(200, 120, 0)

        try:
            stream = io.BytesIO(image_bytes)
            img_para = self.doc.add_paragraph()
            run = img_para.add_run()
            run.add_picture(stream, width=Inches(5.0))

            pPr = img_para._element.get_or_add_pPr()
            pBdr = OxmlElement("w:pBdr")
            for side in ("top", "left", "bottom", "right"):
                border = OxmlElement(f"w:{side}")
                border.set(qn("w:val"), "dashed")
                border.set(qn("w:sz"), "6")
                border.set(qn("w:space"), "4")
                border.set(qn("w:color"), "FF9800")
                pBdr.append(border)
            pPr.append(pBdr)
        except Exception:
            pass

    def get_briefing(self) -> FormatBriefing:
        return self._briefing

    def _save(self) -> None:
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(str(self.output_path))
