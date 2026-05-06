"""
OCR 引擎基类 (BaseOcrEngine)
- 定义统一 OCR 接口
- 子类实现：各本地/云端 OCR 引擎的具体识别逻辑
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class OcrTextBlock:
    """OCR 识别出的文字块。"""
    text: str
    bbox: tuple[float, float, float, float]  # (x0, y0, x1, y1) in pixels
    confidence: float = 0.0
    font_size: float = 12.0  # estimated font size
    language: str = ""


@dataclass
class OcrResult:
    """OCR 识别结果。"""
    blocks: list[OcrTextBlock] = field(default_factory=list)
    total_text: str = ""
    avg_confidence: float = 0.0
    image_width: int = 0
    image_height: int = 0


class BaseOcrEngine(ABC):
    """OCR 引擎抽象基类。"""

    @property
    @abstractmethod
    def name(self) -> str:
        """引擎标识名称，如 'paddle', 'glm_ocr_local'。"""
        ...

    @abstractmethod
    def recognize(self, image) -> OcrResult:
        """对图片执行 OCR 识别。

        Args:
            image: PIL Image 对象 或 bytes 或 numpy array

        Returns:
            OcrResult: 包含识别出的文字块列表
        """
        ...

    @abstractmethod
    def is_downloaded(self) -> bool:
        """检查本地模型是否已下载。"""
        ...

    def get_download_path(self) -> Path:
        """获取模型下载目录。"""
        import os
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "DocTranslator" / "models" / "ocr" / self.name

    def get_download_size_mb(self) -> int:
        """返回模型预估大小 (MB)，子类可覆盖。"""
        return 0

    def get_download_url(self) -> Optional[str]:
        """返回模型下载 URL，子类可覆盖。"""
        return None
