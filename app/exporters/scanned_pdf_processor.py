"""
扫描件 PDF 处理器 (ScannedPdfProcessor)

检测 PDF 是否为扫描件，并使用 OCRmyPDF 添加隐藏文字层。
"""

import logging
import os
import shutil
from pathlib import Path

import fitz

logger = logging.getLogger(__name__)

# OCRmyPDF 语言映射
LANG_MAP: dict[str, str] = {
    "en": "eng",
    "de": "deu",
    "zh": "chi_sim",
    "fr": "fra",
    "ja": "jpn",
    "ko": "kor",
    "es": "spa",
    "ru": "rus",
    "pt": "por",
    "ar": "ara",
}

SCANNED_THRESHOLD = 50  # 每页平均字符数低于此值判定为扫描件

# Ghostscript 常见安装路径 (Windows)
_GS_CANDIDATE_DIRS = [
    r"C:\Program Files\gs",
    r"C:\Program Files (x86)\gs",
]


def _find_ghostscript_bin() -> str | None:
    """查找 Ghostscript bin 目录，返回路径或 None。"""
    gs_exe = shutil.which("gswin64c") or shutil.which("gswin32c")
    if gs_exe:
        return str(Path(gs_exe).parent)

    for base in _GS_CANDIDATE_DIRS:
        base_p = Path(base)
        if base_p.is_dir():
            for child in sorted(base_p.iterdir(), reverse=True):
                if child.is_dir() and (child / "bin" / "gswin64c.exe").exists():
                    return str(child / "bin")
    return None


class ScannedPdfProcessor:

    @staticmethod
    def is_scanned(pdf_path: str | Path) -> bool:
        """
        检测 PDF 是否为扫描件。
        策略：用 PyMuPDF 统计全文字符数，每页平均少于 50 个字符 → 判定为扫描件。
        """
        doc = fitz.open(str(pdf_path))
        try:
            total_chars = sum(len(page.get_text()) for page in doc)
            page_count = len(doc)
            if page_count == 0:
                return False
            avg_chars = total_chars / page_count
            logger.debug("PDF 每页平均字符数: %.1f (阈值=%d)", avg_chars, SCANNED_THRESHOLD)
            return avg_chars < SCANNED_THRESHOLD
        finally:
            doc.close()

    @staticmethod
    def ocr_preprocess(
        input_path: str | Path,
        output_path: str | Path,
        src_lang: str = "en",
        progress_callback=None,
    ) -> str:
        """
        用 OCRmyPDF 将扫描件转为带文字层的可搜索 PDF。
        原始图片保持不变，只添加隐藏文字层。

        Args:
            input_path: 源 PDF 文件路径
            output_path: 输出 OCR 后的 PDF 路径
            src_lang: 源语言代码 (en/zh/de/fr/ja 等)
            progress_callback: 可选的回调函数 (status_msg: str)

        Returns:
            output_path
        """
        import ocrmypdf

        # Ghostscript 可能不在 PATH 中，检测并添加
        gs_bin = _find_ghostscript_bin()
        if gs_bin:
            os.environ["PATH"] = gs_bin + os.pathsep + os.environ.get("PATH", "")
        else:
            logger.warning("未找到 Ghostscript，OCRmyPDF 可能失败")

        tesseract_lang = LANG_MAP.get(src_lang, "eng")
        input_p = Path(input_path)
        output_p = Path(output_path)

        if progress_callback:
            progress_callback(f"OCR 识别中... (语言: {tesseract_lang})")

        ocrmypdf.ocr(
            str(input_p),
            str(output_p),
            language=tesseract_lang,
            deskew=True,
            rotate_pages=True,
            output_type="pdf",
            progress_bar=False,
            skip_text=True,  # 跳过已有文字层的页面
        )

        logger.info("OCRmyPDF 处理完成: %s → %s", input_p.name, output_p.name)
        return str(output_p)
