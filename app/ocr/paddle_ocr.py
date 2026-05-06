"""
PaddleOCR 适配器 (PaddleOcrAdapter)
- 基于 PaddleOCR 的本地 OCR 引擎
- 支持中英德混合识别
- 模型存放于 %APPDATA%/DocTranslator/models/ocr/paddle/
- 首次使用引导下载
"""

import logging
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

from app.ocr.base import BaseOcrEngine, OcrTextBlock, OcrResult

logger = logging.getLogger(__name__)


class PaddleOcrAdapter(BaseOcrEngine):
    """PaddleOCR 本地 OCR 引擎。"""

    DOWNLOAD_SIZE_MB = 100
    SUPPORTED_LANGS = {"ch", "en", "german"}

    # 检测当前 Python 版本是否支持 PaddlePaddle
    _UNAVAILABLE_REASON: str | None = None

    @staticmethod
    def check_available() -> tuple[bool, str | None]:
        """检查 PaddleOCR 在当前环境中是否可用。返回 (可用, 原因)。"""
        if PaddleOcrAdapter._UNAVAILABLE_REASON is not None:
            return False, PaddleOcrAdapter._UNAVAILABLE_REASON
        try:
            from paddleocr import PaddleOCR  # noqa: F401
            return True, None
        except ImportError:
            import sys
            msg = (
                "PaddleOCR 需要 Python 3.11/3.12，当前 Python "
                f"{sys.version_info.major}.{sys.version_info.minor} 不支持。"
                "请使用云端 OCR 引擎替代。"
            )
            PaddleOcrAdapter._UNAVAILABLE_REASON = msg
            return False, msg

    def __init__(self, lang: str = "ch") -> None:
        self._lang = lang if lang in self.SUPPORTED_LANGS else "ch"
        self._ocr = None
        self._name = "paddle"

    @property
    def name(self) -> str:
        return self._name

    def is_downloaded(self) -> bool:
        """PaddleOCR 的模型由 paddleocr 库自动管理。
        这里检查库是否可用作为替代判断。"""
        ok, _ = self.check_available()
        return ok

    def get_download_size_mb(self) -> int:
        return self.DOWNLOAD_SIZE_MB

    def _lazy_init(self):
        """延迟初始化 PaddleOCR 实例。"""
        if self._ocr is not None:
            return
        try:
            from paddleocr import PaddleOCR
            self._ocr = PaddleOCR(
                use_angle_cls=True,
                lang=self._lang,
                use_gpu=False,
                show_log=False,
            )
        except ImportError:
            import sys
            raise RuntimeError(
                f"PaddleOCR 需要 Python 3.11/3.12，当前 Python "
                f"{sys.version_info.major}.{sys.version_info.minor} 不支持。\n"
                "请使用云端 OCR 引擎（百度/腾讯/GLM）替代，"
                "或在 Python 3.11/3.12 环境中使用 PaddleOCR。"
            )

    def recognize(self, image) -> OcrResult:
        """对图片执行 OCR 识别。

        Args:
            image: PIL Image, bytes, numpy array, 或文件路径
        """
        self._lazy_init()

        # 统一转为 numpy array
        if isinstance(image, Image.Image):
            img_array = np.array(image.convert("RGB"))
        elif isinstance(image, bytes):
            pil_img = Image.open(__import__("io").BytesIO(image)).convert("RGB")
            img_array = np.array(pil_img)
        elif isinstance(image, np.ndarray):
            img_array = image
        elif isinstance(image, (str, Path)):
            pil_img = Image.open(str(image)).convert("RGB")
            img_array = np.array(pil_img)
        else:
            raise ValueError(f"不支持的图片类型: {type(image)}")

        height, width = img_array.shape[:2]

        try:
            raw_results = self._ocr.ocr(img_array, cls=True)
        except Exception as e:
            logger.error(f"PaddleOCR 识别失败: {e}")
            raise RuntimeError(f"PaddleOCR 识别失败: {e}") from e

        blocks: list[OcrTextBlock] = []
        total_conf = 0.0

        if raw_results and raw_results[0]:
            for line in raw_results[0]:
                if len(line) != 2:
                    continue
                points, (text, confidence) = line
                xs = [p[0] for p in points]
                ys = [p[1] for p in points]
                bbox = (min(xs), min(ys), max(xs), max(ys))
                est_size = abs(ys[0] - ys[2]) * 0.7 if len(ys) >= 4 else 12.0

                blocks.append(OcrTextBlock(
                    text=text.strip(),
                    bbox=bbox,
                    confidence=confidence,
                    font_size=est_size,
                ))
                total_conf += confidence

        # 按 y 坐标排序（阅读顺序）
        blocks.sort(key=lambda b: (b.bbox[1], b.bbox[0]))

        total_text = "\n".join(b.text for b in blocks)
        avg_conf = total_conf / max(len(blocks), 1)

        return OcrResult(
            blocks=blocks,
            total_text=total_text,
            avg_confidence=avg_conf,
            image_width=width,
            image_height=height,
        )
