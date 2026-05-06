"""
图片文字覆盖 (TextOverlay)
- OCR 定位 → 覆盖原文 → 渲染译文到图片对应位置
- 使用 Pillow 进行图片绘制
- 失败自动回退（保留原图），记录失败原因
- 支持虚线边框标记（自动跳过的图片）
"""

import logging
from dataclasses import dataclass
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)


@dataclass
class OverlayResult:
    """文字覆盖结果。"""
    success: bool
    image: Optional[Image.Image] = None
    failed_blocks: list[int] = None  # 覆盖失败的块索引
    reason: Optional[str] = None     # 失败原因

    def __post_init__(self):
        if self.failed_blocks is None:
            self.failed_blocks = []


class TextOverlay:
    """图片文字覆盖处理器。"""

    # 最小文字区域尺寸（像素），过小则跳过覆盖
    MIN_BLOCK_WIDTH = 20
    MIN_BLOCK_HEIGHT = 12

    # 覆盖用背景色容差（略大于文本区域，避免边缘残留）
    PADDING = 4

    def __init__(
        self,
        font_path: Optional[str] = None,
        default_font_size: int = 12,
    ) -> None:
        self.font_path = font_path
        self.default_font_size = default_font_size
        self._font_cache: dict[int, ImageFont.FreeTypeFont] = {}

    def overlay_translations(
        self,
        image: Image.Image,
        blocks: list[dict],  # [{bbox: (x0,y0,x1,y1), translated: str, confidence: float}]
        skip_mark: bool = False,
    ) -> OverlayResult:
        """在图片上覆盖翻译后的文字。

        Args:
            image: 原始 PIL Image
            blocks: 翻译后的文字块列表，每个包含 bbox 和 translated 文本
            skip_mark: 若为 True，添加虚线边框标记（自动跳过模式）

        Returns:
            OverlayResult: 覆盖结果
        """
        if skip_mark:
            return self._add_skip_marker(image)

        result_img = image.copy().convert("RGBA")
        draw = ImageDraw.Draw(result_img)
        failed: list[int] = []

        for idx, block in enumerate(blocks):
            bbox = block.get("bbox", (0, 0, 0, 0))
            translated = block.get("translated", "")
            original = block.get("original", "")
            font_size = block.get("font_size", self.default_font_size)

            if not translated:
                continue

            try:
                self._overlay_block(draw, result_img, bbox, translated,
                                    original, font_size, idx)
            except Exception as e:
                logger.warning(f"文字覆盖失败 (块 #{idx}): {e}")
                failed.append(idx)

        if failed:
            logger.info(f"{len(failed)}/{len(blocks)} 块覆盖失败，保留原图对应区域")
            # 对失败块回退：在原图对应区域不做任何处理
            if len(failed) == len(blocks):
                return OverlayResult(
                    success=False,
                    image=image,
                    failed_blocks=failed,
                    reason=f"全部 {len(blocks)} 块覆盖失败: 文字区域过小或字体不匹配",
                )

        return OverlayResult(
            success=len(failed) < len(blocks),
            image=result_img,
            failed_blocks=failed,
            reason=f"{len(failed)} 块失败" if failed else None,
        )

    def _overlay_block(
        self,
        draw: ImageDraw.Draw,
        image: Image.Image,
        bbox: tuple,
        translated: str,
        original: str,
        font_size: float,
        idx: int,
    ) -> None:
        """覆盖单个文字块。"""
        x0, y0, x1, y1 = bbox
        block_w = x1 - x0
        block_h = y1 - y0

        # 检查最小尺寸
        if block_w < self.MIN_BLOCK_WIDTH or block_h < self.MIN_BLOCK_HEIGHT:
            raise ValueError(f"文字区域过小 ({block_w:.0f}x{block_h:.0f})")

        # 1. 用白色矩形覆盖原文区域（略大于原文区）
        pad = self.PADDING
        overlay_bbox = (
            max(0, x0 - pad),
            max(0, y0 - pad),
            min(image.width, x1 + pad),
            min(image.height, y1 + pad),
        )
        draw.rectangle(overlay_bbox, fill=(255, 255, 255, 255))

        # 2. 计算译文渲染字体大小
        est_font_size = max(8, min(int(font_size * 0.9), int(block_h * 0.8)))
        font = self._get_font(est_font_size)

        # 3. 文字换行以适应块宽度
        lines = self._wrap_text(translated, font, draw, block_w - pad * 2)
        # 如果译文行数超出可用空间，缩小字号
        line_height = est_font_size + 2
        if len(lines) * line_height > block_h:
            est_font_size = max(7, int((block_h - pad * 2) / max(len(lines), 1)))
            font = self._get_font(min(est_font_size, int(block_h * 0.6)))

        # 4. 渲染译文文字
        text_y = y0 + pad
        for line in lines:
            draw.text((x0 + pad, text_y), line, fill=(0, 0, 0, 255), font=font)
            text_y += line_height

    def _wrap_text(self, text: str, font: ImageFont.FreeTypeFont,
                   draw: ImageDraw.Draw, max_width: float) -> list[str]:
        """按可用宽度换行文本。"""
        if max_width <= 0:
            return [text]

        lines: list[str] = []
        current_line = ""
        for ch in text:
            test_line = current_line + ch
            bbox = draw.textbbox((0, 0), test_line, font=font)
            if bbox[2] - bbox[0] > max_width and current_line:
                lines.append(current_line)
                current_line = ch
            else:
                current_line = test_line
        if current_line:
            lines.append(current_line)
        return lines or [text]

    def _get_font(self, size: int) -> ImageFont.FreeTypeFont:
        """获取指定字号字体（带缓存）。"""
        if size in self._font_cache:
            return self._font_cache[size]

        font: ImageFont.FreeTypeFont
        if self.font_path:
            try:
                font = ImageFont.truetype(self.font_path, size)
            except Exception:
                font = ImageFont.load_default()
        else:
            font = ImageFont.load_default()

        self._font_cache[size] = font
        return font

    def _add_skip_marker(self, image: Image.Image) -> OverlayResult:
        """为自动跳过的图片添加虚线边框标记。"""
        result = image.copy().convert("RGBA")
        draw = ImageDraw.Draw(result)
        w, h = result.size

        # 绘制虚线边框（橙色）
        dash_len = 12
        gap_len = 6
        color = (255, 152, 0, 200)

        # 简化虚线：沿边绘制短线段
        def draw_dashed_line(xy_start, xy_end):
            x1, y1 = xy_start
            x2, y2 = xy_end
            total = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
            if total == 0:
                return
            dx = (x2 - x1) / total
            dy = (y2 - y1) / total
            pos = 0.0
            drawing = True
            while pos < total:
                seg_len = dash_len if drawing else gap_len
                end_pos = min(pos + seg_len, total)
                if drawing:
                    draw.line(
                        (x1 + dx * pos, y1 + dy * pos, x1 + dx * end_pos, y1 + dy * end_pos),
                        fill=color, width=3,
                    )
                pos = end_pos
                drawing = not drawing

        margin = 8
        draw_dashed_line((margin, margin), (w - margin, margin))
        draw_dashed_line((w - margin, margin), (w - margin, h - margin))
        draw_dashed_line((w - margin, h - margin), (margin, h - margin))
        draw_dashed_line((margin, h - margin), (margin, margin))

        # 角落图标标记
        corner_size = 24
        draw.rectangle(
            (w - corner_size - 12, 8, w - 8, 8 + corner_size),
            fill=(255, 152, 0, 220),
        )
        return OverlayResult(
            success=True,
            image=result,
            reason="skipped_by_auto_detect",
        )
