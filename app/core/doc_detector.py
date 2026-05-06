"""
文档检测器 (DocDetector)
- 文件类型检测：PDF / Word (.docx) / Excel (.xlsx) / 纯图片
- PDF 文字层检测：判断 PDF 是否包含可提取的文字层
- 复杂版式检测：流程图、文字框混排、工程图纸等自动识别
"""

import re
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF

# 支持的文件类型
SUPPORTED_EXTENSIONS = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".doc": "doc",
    ".xlsx": "xlsx",
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".tiff": "image",
    ".tif": "image",
    ".bmp": "image",
}

PDF_MAGIC = b"%PDF"
DOCX_MAGIC = b"PK\x03\x04"
OLE2_MAGIC = b"\xd0\xcf\x11\xe0"  # .doc / .xls 等旧格式
XLSX_MAGIC = b"PK\x03\x04"
IMAGE_MAGICS = {
    b"\xff\xd8\xff": "jpg",
    b"\x89PNG\r\n\x1a\n": "png",
    b"II*\x00": "tiff",
    b"MM\x00*": "tiff",
    b"BM": "bmp",
}


def detect_file_type(file_path: str) -> str:
    """根据扩展名和文件头检测文件类型。返回 'pdf' | 'docx' | 'xlsx' | 'image'。"""
    ext = Path(file_path).suffix.lower()
    if ext in SUPPORTED_EXTENSIONS:
        return SUPPORTED_EXTENSIONS[ext]
    # 尝试通过 magic bytes 检测
    try:
        with open(file_path, "rb") as f:
            header = f.read(8)
    except OSError:
        return "unknown"
    if header[:4] == PDF_MAGIC:
        return "pdf"
    if header[:4] == DOCX_MAGIC:
        return "docx"
    if header[:4] == OLE2_MAGIC:
        # 旧格式 .doc / .xls，按扩展名区分
        if ext in (".xls", ".xlt"):
            return "xlsx"
        return "doc"
    for magic, _ in IMAGE_MAGICS.items():
        if header.startswith(magic):
            return "image"
    return "unknown"


def detect_pdf_text_layer(file_path: str) -> str:
    """检测 PDF 的文字层类型。
    返回 'text' (有文字层) | 'scanned' (扫描件/无文字层)。

    判定逻辑：抽样前 N 页，若有任一页提取到 >= min_chars 的文本，
    即判定为文字型 PDF。
    """
    SAMPLE_PAGES = 5
    MIN_CHARS_PER_PAGE = 30

    try:
        doc = fitz.open(file_path)
    except Exception:
        return "scanned"

    total_pages = min(len(doc), SAMPLE_PAGES)
    if total_pages == 0:
        doc.close()
        return "scanned"

    text_chars = 0
    for i in range(total_pages):
        page = doc[i]
        text = page.get_text()
        text_chars += len(text.strip())

    doc.close()

    # 平均每页文字量足够则判定为文字型
    if text_chars >= MIN_CHARS_PER_PAGE * total_pages:
        return "text"
    return "scanned"


def detect_complex_layout(file_path: str) -> list[int]:
    """检测 PDF 中哪些页面为复杂版式（流程图、工程图纸等）。
    返回复杂版式页码列表（0-indexed）。

    判定特征：
    - 页面内存在大量非矩形路径（菱形、圆形等图形元素）
    - 文字块数量多但单块文字量少
    - 图形元素（线条/箭头）数量超过文字块数量
    - 误判控制：页面文字总字符数 > 500 则优先按常规文字处理
    """
    complex_pages: list[int] = []
    MIN_SHORT_BLOCKS = 8       # 短文字块数量阈值
    SHORT_BLOCK_MAX_CHARS = 30  # 短文字块最大字符数
    MIN_DRAWINGS = 4           # 路径/图形元素数量阈值
    TEXT_CHAR_THRESHOLD = 500  # 文字总量阈值（防误判）

    try:
        doc = fitz.open(file_path)
    except Exception:
        return []

    for i in range(len(doc)):
        page = doc[i]
        # 提取文字块
        blocks = page.get_text("blocks")
        text_blocks = [b for b in blocks if b[6] == 0]  # type 0 = text
        image_blocks = [b for b in blocks if b[6] == 1]  # type 1 = image

        total_chars = sum(len(b[4].strip()) for b in text_blocks if b[4].strip())

        # 文字总量超过阈值 → 按常规文字处理
        if total_chars > TEXT_CHAR_THRESHOLD:
            continue

        # 统计短文字块
        short_blocks = [b for b in text_blocks if 0 < len(b[4].strip()) <= SHORT_BLOCK_MAX_CHARS]

        # 获取页面路径数量（drawings）
        drawings = page.get_drawings()

        # 判定：短文字块多 + 图形元素多 + 文字总量不大
        if len(short_blocks) >= MIN_SHORT_BLOCKS and len(drawings) >= MIN_DRAWINGS:
            complex_pages.append(i)
        elif len(short_blocks) >= MIN_SHORT_BLOCKS * 2 and len(text_blocks) > len(short_blocks) * 0.8:
            # 绝大多数都是短碎片，即使没有图形也判定为复杂版式
            complex_pages.append(i)

    doc.close()
    return complex_pages
