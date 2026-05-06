"""
Excel 解析器 (XlsxParser)
- 使用 openpyxl 解析 Excel 文件
- 自动判定单元格内容类型：文本 / 纯数字 / 日期 / 公式 / 编码 ID
- 仅对文本型单元格、图表标题、坐标轴标签、批注文字进行翻译
- 保留公式、数字格式、颜色、边框、合并单元格等非文字样式
- 支持用户手动锁定某些 Sheet 或单元格区域为"不翻译区域"
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from openpyxl import load_workbook
from openpyxl.cell import Cell as XlCell
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter


@dataclass
class XlsxCellInfo:
    """Excel 单元格（含样式和类型信息，仅翻译文本型）。"""
    text: str                     # 原始文本值（仅文本型非空）
    sheet_name: str
    row: int                      # 1-indexed
    col: int                      # 1-indexed
    cell_ref: str = ""            # eg "B3"
    content_type: str = "text"    # text | number | date | formula | id | empty
    font_name: str = "Calibri"
    font_size: float = 11.0
    bold: bool = False
    italic: bool = False
    color_rgb: str = ""
    bg_color_rgb: str = ""
    number_format: str = "General"
    alignment_h: str = "general"  # general | left | center | right
    alignment_v: str = "bottom"   # top | center | bottom
    border_style: str = ""        # 简化：边框描述
    fill_pattern: str = ""        # 简化：填充描述
    is_merged: bool = False
    merge_range: str = ""         # eg "B3:D5"
    locked: bool = False          # 用户锁定不翻译


@dataclass
class XlsxChartInfo:
    """Excel 图表信息。"""
    title: str = ""
    axis_labels: list[str] = field(default_factory=list)
    sheet_name: str = ""
    chart_index: int = 0


@dataclass
class XlsxCommentInfo:
    """Excel 批注。"""
    text: str
    sheet_name: str
    cell_ref: str
    author: str = ""


@dataclass
class XlsxSheetInfo:
    """Sheet 级别信息。"""
    name: str
    rows: int
    cols: int
    merged_cells: list[str] = field(default_factory=list)


@dataclass
class ParsedXlsx:
    """解析后的 Excel 文档。"""
    file_path: str
    sheets: list[XlsxSheetInfo] = field(default_factory=list)
    text_cells: list[XlsxCellInfo] = field(default_factory=list)  # 仅需翻译的文本单元格
    all_cells: list[XlsxCellInfo] = field(default_factory=list)   # 所有单元格（用于导出）
    charts: list[XlsxChartInfo] = field(default_factory=list)
    comments: list[XlsxCommentInfo] = field(default_factory=list)
    locked_ranges: list[str] = field(default_factory=list)  # eg ["Sheet1!A1:B10"]

    @property
    def translatable_cells(self) -> list[XlsxCellInfo]:
        """返回所有需要翻译且未被锁定的文本单元格。"""
        locked_refs = self._build_locked_refs()
        return [
            c for c in self.text_cells
            if c.content_type == "text" and not c.locked
            and c.cell_ref not in locked_refs
        ]

    def _build_locked_refs(self) -> set[str]:
        """构建被锁定单元格引用集合。"""
        refs: set[str] = set()
        for rng in self.locked_ranges:
            refs.update(_expand_range(rng))
        return refs


# ─── 内容类型判定 ──────────────────────────────────────────

# 纯数字模式（不含小数点则为纯整数）
RE_INT = re.compile(r'^-?\d+$')
RE_FLOAT = re.compile(r'^-?\d+\.\d*$|^-?\d*\.\d+$')  # Must have decimal point
# 日期格式（常见 Excel 日期数字格式）
DATE_FORMATS = {'m/d/yy', 'd-mmm-yy', 'd-mmm', 'mmm-yy', 'mm/dd/yy',
                'yyyy-mm-dd', 'yyyy/mm/dd', 'mm-dd-yy', 'dd/mm/yy',
                '[$-F800]dddd, mmmm dd, yyyy', '[$-804]yyyy"年"m"月"d"日"',
                'm/d/yyyy', 'd/m/yyyy'}
# 编码 ID 模式（如 ABC-123, PROD_001, REF#456）
RE_ID = re.compile(r'^[A-Z]{2,}[-_]\d+$|^[A-Z]+_[A-Z]+_\d+$|^[A-Z]+\d{4,}$|^\d{5,}$')
# 公式检测
RE_FORMULA = re.compile(r'^[A-Z]+\(')


def _classify_cell(cell: XlCell) -> str:
    """判定单元格内容类型。"""
    if cell.value is None:
        return "empty"
    val = cell.value

    # 公式优先
    if isinstance(val, str) and val.startswith("="):
        return "formula"

    # 数字
    if isinstance(val, (int, float)):
        # 检查日期格式
        fmt = (cell.number_format or "").lower()
        if fmt in DATE_FORMATS or 'yy' in fmt or 'mm' in fmt or 'dd' in fmt or '年' in fmt:
            return "date"
        return "number"

    # 文本
    if not isinstance(val, str):
        return "number"

    s = val.strip()
    if not s:
        return "empty"

    # 检测公式字符串
    if RE_FORMULA.match(s):
        return "formula"

    # 编码 ID（在数字检测前，因为纯数字 ID 如 "12345" 也会匹配 RE_INT）
    if RE_ID.match(s):
        return "id"

    # 纯数字文本
    if RE_INT.match(s) or RE_FLOAT.match(s):
        return "number"

    return "text"


def _expand_range(range_str: str) -> set[str]:
    """展开 'Sheet1!A1:B3' → {'Sheet1!A1', 'Sheet1!A2', ...}。"""
    refs: set[str] = set()
    try:
        parts = range_str.split("!")
        sheet = parts[0] if len(parts) > 1 else ""
        cell_range = parts[-1]

        from openpyxl.utils import range_boundaries
        min_col, min_row, max_col, max_row = range_boundaries(cell_range)

        for r in range(min_row, max_row + 1):
            for c in range(min_col, max_col + 1):
                ref = f"{get_column_letter(c)}{r}"
                refs.add(f"{sheet}!{ref}" if sheet else ref)
    except Exception:
        refs.add(range_str)
    return refs


class XlsxParser:
    """Excel 文档解析器。"""

    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self._workbook = None

    def open(self) -> None:
        self._workbook = load_workbook(self.file_path, data_only=False)

    def close(self) -> None:
        if self._workbook:
            self._workbook.close()
            self._workbook = None

    def parse(self) -> ParsedXlsx:
        """完整解析 Excel 文档。"""
        if self._workbook is None:
            self.open()
        wb = self._workbook

        parsed = ParsedXlsx(file_path=self.file_path)

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            max_row = ws.max_row or 0
            max_col = ws.max_column or 0

            sheet_info = XlsxSheetInfo(
                name=sheet_name,
                rows=max_row,
                cols=max_col,
                merged_cells=[str(m) for m in ws.merged_cells.ranges],
            )
            parsed.sheets.append(sheet_info)

            # 单元格
            for row in ws.iter_rows(min_row=1, max_row=max_row, max_col=max_col):
                for cell in row:
                    ci = self._parse_cell(cell, sheet_name)
                    if ci is None:
                        continue
                    parsed.all_cells.append(ci)
                    if ci.content_type == "text" and ci.text.strip():
                        parsed.text_cells.append(ci)

            # 图表
            for c_idx, chart in enumerate(ws._charts):
                parsed.charts.append(self._parse_chart(chart, sheet_name, c_idx))

            # 批注
            for row in ws.iter_rows(min_row=1, max_row=max_row, max_col=max_col):
                for cell in row:
                    if cell.comment:
                        parsed.comments.append(XlsxCommentInfo(
                            text=cell.comment.text.strip(),
                            sheet_name=sheet_name,
                            cell_ref=cell.coordinate,
                            author=cell.comment.author or "",
                        ))

        return parsed

    def _parse_cell(self, cell: XlCell, sheet_name: str) -> Optional[XlsxCellInfo]:
        """解析单个单元格的样式和类型。"""
        content_type = _classify_cell(cell)
        text = str(cell.value) if cell.value is not None else ""

        return XlsxCellInfo(
            text=text,
            sheet_name=sheet_name,
            row=cell.row,
            col=cell.column,
            cell_ref=f"{sheet_name}!{cell.coordinate}",
            content_type=content_type,
            font_name=cell.font.name or "Calibri",
            font_size=cell.font.size or 11.0,
            bold=cell.font.bold or False,
            italic=cell.font.italic or False,
            color_rgb=str(cell.font.color.rgb) if cell.font.color and cell.font.color.rgb else "",
            bg_color_rgb=str(cell.fill.fgColor.rgb) if cell.fill and cell.fill.fgColor and cell.fill.fgColor.rgb else "",
            number_format=cell.number_format or "General",
            alignment_h=str(cell.alignment.horizontal or "general"),
            alignment_v=str(cell.alignment.vertical or "bottom"),
        )

    def _parse_chart(self, chart, sheet_name: str, c_idx: int) -> XlsxChartInfo:
        """提取图表标题和坐标轴标签。"""
        info = XlsxChartInfo(sheet_name=sheet_name, chart_index=c_idx)

        try:
            if hasattr(chart, 'title') and chart.title:
                info.title = str(chart.title) if chart.title else ""

            # 提取坐标轴标签
            for ax in getattr(chart, '_axes', []):
                try:
                    if hasattr(ax, 'title') and ax.title:
                        info.axis_labels.append(str(ax.title))
                except Exception:
                    continue
        except Exception:
            pass

        return info

    def parse_meta_only(self) -> dict:
        """快速获取 Excel 结构元数据（用于预览）。"""
        if self._workbook is None:
            self.open()
        wb = self._workbook
        meta = {
            "sheets": [],
            "total_rows": 0,
            "total_cols": 0,
            "chart_count": 0,
            "comment_count": 0,
        }
        for name in wb.sheetnames:
            ws = wb[name]
            meta["sheets"].append({
                "name": name,
                "rows": ws.max_row or 0,
                "cols": ws.max_column or 0,
            })
            meta["total_rows"] += ws.max_row or 0
            meta["chart_count"] += len(ws._charts)
        return meta

    def set_locked_ranges(self, parsed: ParsedXlsx, ranges: list[str]) -> None:
        """设置不翻译的锁定区域。"""
        parsed.locked_ranges = ranges
        # 标记被锁定单元格
        locked_refs = parsed._build_locked_refs()
        for cell in parsed.text_cells:
            if cell.cell_ref in locked_refs:
                cell.locked = True
