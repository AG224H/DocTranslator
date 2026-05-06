"""
PDF 解析器 (PdfParser)
- 使用 PyMuPDF (fitz) 按阅读顺序提取段落
- 识别标题层级（按字号/粗体推断）、正文、表格
- 提取文字块坐标、字体、颜色信息
- 嵌入图片提取与位置记录
"""

import re
from dataclasses import dataclass, field
from typing import Optional

import fitz  # PyMuPDF


@dataclass
class TextBlock:
    """PDF 文字块。"""
    text: str
    page_num: int           # 0-indexed
    bbox: tuple[float, float, float, float]  # (x0, y0, x1, y1)
    font_size: float = 10.0
    font_name: str = ""
    is_bold: bool = False
    is_italic: bool = False
    flags: int = 0          # PyMuPDF span flags
    color: int = 0          # sRGB packed int
    block_type: str = "body"  # body | heading | table_cell | header | footer | margin
    heading_level: int = 0   # 1-6 for heading, 0 for non-heading
    alignment: str = "left"  # left | center | right | justify
    zone: str = "main"       # main | header | footer | left_margin | right_margin
    block_group: int = 0     # 原始 PyMuPDF text block 编号（同行组强制合并）


@dataclass
class ParsedPage:
    """解析后的页面。"""
    page_num: int
    width: float
    height: float
    blocks: list[TextBlock] = field(default_factory=list)
    images: list[dict] = field(default_factory=list)  # [{bbox, bytes, ext}]
    is_complex: bool = False


@dataclass
class ParsedDocument:
    """解析后的完整文档。"""
    file_path: str
    total_pages: int
    pages: list[ParsedPage] = field(default_factory=list)
    has_text_layer: bool = True

    @property
    def all_blocks(self) -> list[TextBlock]:
        """返回所有页面的所有文字块（按页码+坐标排序）。"""
        result: list[TextBlock] = []
        for page in self.pages:
            result.extend(page.blocks)
        return result


class PdfParser:
    """PDF 文档解析器。"""

    # 字号阈值：超过此值判定为标题
    HEADING_SIZE_RATIO = 1.2   # 相对于正文平均字号的倍数
    MIN_HEADING_SIZE = 13.0    # 最小标题字号 (pt)

    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self._doc: Optional[fitz.Document] = None
        self._global_bg_counter: int = 0

    def open(self) -> None:
        self._doc = fitz.open(self.file_path)

    def close(self) -> None:
        if self._doc:
            self._doc.close()
            self._doc = None

    def parse(self) -> ParsedDocument:
        """完整解析 PDF 文档。"""
        if not self._doc:
            self.open()
        doc = self._doc
        parsed = ParsedDocument(
            file_path=self.file_path,
            total_pages=len(doc),
        )

        # 全局 block_group 计数器（跨页唯一）
        self._global_bg_counter = 0

        # 计算正文平均字号（用于标题判定）
        all_sizes: list[float] = []
        page_blocks: list[list[TextBlock]] = []

        for i in range(len(doc)):
            page = doc[i]
            blocks = self._extract_page_blocks(page, i)
            page_blocks.append(blocks)
            for b in blocks:
                all_sizes.append(b.font_size)

        avg_size = sum(all_sizes) / max(len(all_sizes), 1)

        # 标题判定
        for blocks in page_blocks:
            for b in blocks:
                if b.block_type == "body":
                    if self._is_heading(b, avg_size):
                        b.block_type = "heading"
                        b.heading_level = self._guess_heading_level(b, avg_size)

        # 组装页面
        for i in range(len(doc)):
            page = doc[i]
            parsed.pages.append(ParsedPage(
                page_num=i,
                width=page.rect.width,
                height=page.rect.height,
                blocks=page_blocks[i],
                images=self._extract_page_images(page),
            ))

        return parsed

    # 页面分区阈值（相对于页面宽/高的比例）
    HEADER_ZONE_RATIO = 0.08   # y < 8% 视为页眉区
    FOOTER_ZONE_RATIO = 0.92   # y > 92% 视为页脚区
    LEFT_MARGIN_RATIO = 0.15   # x < 15% 视为左边距区
    RIGHT_MARGIN_RATIO = 0.80  # x > 80% 视为右边距区
    JUSTIFY_WIDTH_RATIO = 0.55  # 宽度 > 55% 页面宽度判定为两端对齐

    def _extract_page_blocks(self, page: fitz.Page, page_num: int) -> list[TextBlock]:
        """提取单页文字块，按阅读顺序排序。

        改进：
        - 使用行级 (line) bbox，精确到每行坐标
        - 按原始文本块分组分析对齐方式
        - 按页面区域分类（页眉/页脚/左边距/右边距/主文本区）
        """
        blocks: list[TextBlock] = []
        raw_blocks = page.get_text("dict")["blocks"]
        page_w = page.rect.width
        page_h = page.rect.height

        # 先收集每个原始块的所有行信息，用于块级对齐分析
        block_group_id = 0
        for b in raw_blocks:
            if b.get("type") != 0:
                continue  # 跳过图片块

            block_bbox = b.get("bbox", (0, 0, 0, 0))
            lines_data: list[dict] = []

            for line in b.get("lines", []):
                text_parts: list[str] = []
                font_size = 10.0
                font_name = ""
                is_bold = False
                is_italic = False
                flags = 0
                color = 0

                for span in line.get("spans", []):
                    text_parts.append(span.get("text", ""))
                    font_size = span.get("size", 10.0)
                    font_name = re.sub(r'\+[0-9]+$', '', span.get("font", ""))
                    flags = span.get("flags", 0)
                    fn_lower = font_name.lower()
                    is_bold = ("bold" in fn_lower or "heavy" in fn_lower
                               or fn_lower.endswith(".b"))
                    is_italic = bool(flags & 2) or fn_lower.endswith(".i")
                    color = span.get("color", 0)

                text = "".join(text_parts).strip()
                if not text:
                    continue

                # 使用行级 bbox（精确坐标）
                line_bbox = line.get("bbox", block_bbox)

                lines_data.append({
                    "text": text,
                    "bbox": line_bbox,
                    "font_size": font_size,
                    "font_name": font_name,
                    "is_bold": is_bold,
                    "is_italic": is_italic,
                    "flags": flags,
                    "color": color,
                })

            if not lines_data:
                block_group_id += 1
                continue

            # ── 块级对齐分析：基于行 x 坐标的一致性 ──
            block_alignment = self._compute_block_alignment(lines_data, page_w)

            # ── 为每行创建 TextBlock（同一原始块的所有行共享 block_group）──
            for ld in lines_data:
                lx0, ly0, lx1, ly1 = ld["bbox"]

                # 区域分类
                zone = "main"
                block_type = "body"
                if ly0 < page_h * self.HEADER_ZONE_RATIO:
                    zone = "header"
                    block_type = "header"
                elif ly1 > page_h * self.FOOTER_ZONE_RATIO:
                    zone = "footer"
                    block_type = "footer"
                elif lx1 < page_w * self.LEFT_MARGIN_RATIO:
                    zone = "left_margin"
                    block_type = "margin"
                elif lx0 > page_w * self.RIGHT_MARGIN_RATIO:
                    zone = "right_margin"
                    block_type = "margin"

                blocks.append(TextBlock(
                    text=ld["text"],
                    page_num=page_num,
                    bbox=ld["bbox"],
                    font_size=ld["font_size"],
                    font_name=ld["font_name"],
                    is_bold=ld["is_bold"],
                    is_italic=ld["is_italic"],
                    flags=ld["flags"],
                    color=ld["color"],
                    block_type=block_type,
                    alignment=block_alignment,
                    zone=zone,
                    block_group=self._global_bg_counter,
                ))

            self._global_bg_counter += 1
            block_group_id += 1

        blocks.sort(key=lambda blk: (blk.bbox[1], blk.bbox[0]))
        return blocks

    def _compute_block_alignment(
        self, lines_data: list[dict], page_w: float
    ) -> str:
        """基于块内多行的 x 坐标一致性推断对齐方式。"""
        if not lines_data:
            return "left"

        x0s = [ld["bbox"][0] for ld in lines_data]
        x1s = [ld["bbox"][2] for ld in lines_data]

        avg_x0 = sum(x0s) / len(x0s)
        avg_x1 = sum(x1s) / len(x1s)
        center_x = (avg_x0 + avg_x1) / 2
        avg_width = avg_x1 - avg_x0

        x0_range = max(x0s) - min(x0s) if len(x0s) > 1 else 0
        x1_range = max(x1s) - min(x1s) if len(x1s) > 1 else 0

        # 居中判定：行中心都在页面中心附近
        center_range = max(abs((ld["bbox"][0] + ld["bbox"][2]) / 2 - page_w / 2)
                           for ld in lines_data)
        if center_range < page_w * 0.06 and avg_width < page_w * 0.7:
            return "center"

        # 右对齐：x1 一致，x0 不一致
        if x1_range < 5.0 and x0_range > 10.0:
            return "right"

        # 左对齐：x0 一致，x1 不一致
        if x0_range < 5.0 and x1_range > 10.0:
            return "left"

        # 两端对齐：宽度超过页面 55%，且 x0/x1 都较一致
        if avg_width > page_w * self.JUSTIFY_WIDTH_RATIO and x0_range < 10.0 and x1_range < 10.0:
            return "justify"

        # 窄行靠右视为右对齐
        if avg_x0 > page_w * 0.55:
            return "right"

        # 默认正文左对齐
        return "left"

    def _extract_page_images(self, page: fitz.Page) -> list[dict]:
        """提取页面中的嵌入图片。"""
        images: list[dict] = []
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            try:
                base_image = self._doc.extract_image(xref)
                img_bytes = base_image.get("image")
                ext = base_image.get("ext", "png")
                # 查找图片在页面上的位置
                bboxes = page.get_image_bboxes(img_info)
                bbox = bboxes[0] if bboxes else (0, 0, 0, 0)
                images.append({
                    "bbox": bbox,
                    "bytes": img_bytes,
                    "ext": ext,
                    "xref": xref,
                })
            except Exception:
                continue
        return images

    def _is_heading(self, block: TextBlock, avg_size: float) -> bool:
        """判定文字块是否为标题。"""
        # 字号明显大于正文平均值
        if block.font_size >= avg_size * self.HEADING_SIZE_RATIO:
            return True
        # 字号超过绝对阈值且为粗体
        if block.font_size >= self.MIN_HEADING_SIZE and block.is_bold:
            return True
        # 短文本 + 粗体 + 大字号
        if len(block.text) < 80 and block.is_bold and block.font_size > avg_size:
            return True
        # 编号开头的短文本（如 "1.1 Introduction"）
        if len(block.text) < 100 and block.font_size > avg_size:
            if re.match(r'^[\d.]+\s', block.text):
                return True
        return False

    def _guess_heading_level(self, block: TextBlock, avg_size: float) -> int:
        """根据字号比例推断标题层级 (1-6)。"""
        ratio = block.font_size / max(avg_size, 1)
        if ratio >= 2.0:
            return 1
        if ratio >= 1.7:
            return 2
        if ratio >= 1.4:
            return 3
        if ratio >= 1.2:
            return 4
        return 5

    def parse_text_only(self) -> str:
        """快速提取所有文本（用于快速预览模式）。"""
        if not self._doc:
            self.open()
        texts: list[str] = []
        for page in self._doc:
            texts.append(page.get_text())
        return "\n".join(texts)

    def render_page_as_image(self, page_num: int, dpi: int = 200) -> "Image.Image":
        """将指定页面渲染为 PIL Image（用于扫描件 OCR）。

        Args:
            page_num: 0-indexed page number
            dpi: 渲染分辨率
        """
        from PIL import Image
        if not self._doc:
            self.open()
        page = self._doc[page_num]
        mat = fitz.Matrix(dpi / 72, dpi / 72)
        pix = page.get_pixmap(matrix=mat)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    def parse_scanned(self) -> list[dict]:
        """为扫描件 PDF 将每页渲染为图片，返回 OCR 就绪的页面列表。

        返回: [{"page_num": int, "image": PIL.Image, "width": int, "height": int}, ...]
        """
        if not self._doc:
            self.open()
        pages: list[dict] = []
        for i in range(len(self._doc)):
            img = self.render_page_as_image(i)
            pages.append({
                "page_num": i,
                "image": img,
                "width": img.width,
                "height": img.height,
            })
        return pages
