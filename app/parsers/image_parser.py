"""
纯图片文件处理 (ImageParser)
- 输入：.jpg / .png / .tiff 等纯图片文件
- 图片类型判定：跳过 UI 截图/装饰图；翻译含文字的业务图片
- 输出模式：图片覆盖译文 或 Word 流式排版
"""

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PIL import Image


@dataclass
class ImageClassification:
    """图片类型判定结果。"""
    category: str  # ui_screenshot | decorative | business | unknown
    confidence: float  # 0.0 - 1.0
    reason: str = ""
    has_text: bool = False


@dataclass
class ParsedImage:
    """解析后的图片文件。"""
    file_path: str
    image: Image.Image
    width: int
    height: int
    format: str  # JPEG / PNG / TIFF
    classification: ImageClassification = field(
        default_factory=lambda: ImageClassification("unknown", 0.0)
    )
    # OCR 结果（执行 OCR 后填充）
    ocr_blocks: list = field(default_factory=list)
    ocr_text: str = ""


class ImageParser:
    """纯图片文件解析器。"""

    # UI 截图判定特征颜色（Windows 标准配色范围）
    UI_COLORS = {
        "title_bar_blue": ((0, 50, 120), (60, 120, 220)),
        "office_gray": ((200, 205, 210), (240, 245, 250)),
        "ribbon_white": ((245, 245, 250), (255, 255, 255)),
    }

    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self._image: Optional[Image.Image] = None

    def open(self) -> Image.Image:
        self._image = Image.open(self.file_path)
        return self._image

    def close(self) -> None:
        if self._image:
            self._image.close()
            self._image = None

    def parse(self) -> ParsedImage:
        """解析图片文件，执行类型判定。"""
        if not self._image:
            self.open()
        img = self._image

        parsed = ParsedImage(
            file_path=self.file_path,
            image=img.copy(),
            width=img.width,
            height=img.height,
            format=img.format or "PNG",
        )
        parsed.classification = self._classify(img)
        return parsed

    def _classify(self, image: Image.Image) -> ImageClassification:
        """判定图片类型：ui_screenshot | decorative | business | unknown。

        判定策略（简化版）：
        - 采样图片边缘和中心区域，分析颜色分布
        - 存在大量 Windows 标准 UI 配色 → ui_screenshot
        - 颜色种类少、大面积单色 → decorative
        - 有文字特征区域 → business
        - 不确定 → unknown（默认需要翻译）
        """
        w, h = image.size
        # 缩略图分析（大图采样）
        sample = image.resize((200, min(200, int(200 * h / w)))).convert("RGB")
        pixels = list(sample.getdata())

        # 统计颜色分布
        unique_colors = len(set(pixels))
        total = len(pixels)
        unique_ratio = unique_colors / total

        # 检查标准 UI 颜色占比
        ui_pixel_count = 0
        for r, g, b in pixels:
            if self._is_office_gray(r, g, b) or self._is_title_blue(r, g, b):
                ui_pixel_count += 1
        ui_ratio = ui_pixel_count / total

        # 判定
        if ui_ratio > 0.25:
            # 存在大量标准 Windows 配色区域
            return ImageClassification(
                category="ui_screenshot",
                confidence=min(ui_ratio + 0.1, 1.0),
                reason="检测到 Windows 标准 UI 配色特征（标题栏/Office 工具栏）",
                has_text=True,
            )

        if unique_ratio < 0.05:
            # 颜色种类很少 → 装饰图/照片
            return ImageClassification(
                category="decorative",
                confidence=0.7,
                reason="颜色种类少，判定为装饰图/照片",
                has_text=False,
            )

        # 默认：含文字的业务图片，需要翻译
        if unique_ratio > 0.3:
            return ImageClassification(
                category="business",
                confidence=0.6,
                reason="颜色分布多样，可能包含业务文字",
                has_text=True,
            )

        # 不确定 → 默认需要翻译（宁可多翻不漏）
        return ImageClassification(
            category="unknown",
            confidence=0.3,
            reason="无法自动判定，默认按需要翻译处理",
            has_text=True,
        )

    @staticmethod
    def _is_office_gray(r: int, g: int, b: int) -> bool:
        return 200 <= r <= 250 and 205 <= g <= 255 and 210 <= b <= 255

    @staticmethod
    def _is_title_blue(r: int, g: int, b: int) -> bool:
        return 0 <= r <= 60 and 50 <= g <= 130 and 100 <= b <= 220

    def should_skip_translation(self, category: str) -> bool:
        """判断该类别的图片是否应跳过翻译。"""
        return category in ("ui_screenshot", "decorative")

    def get_image_bytes(self, image: Image.Image, fmt: str = "PNG") -> bytes:
        """将 PIL Image 转为字节流。"""
        buf = io.BytesIO()
        save_fmt = self.format if fmt == "PNG" and self.format else fmt
        image.save(buf, format=save_fmt)
        return buf.getvalue()
