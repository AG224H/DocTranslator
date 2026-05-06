"""
Word 原地翻译导出器 (DocxInplaceExporter)

克隆原 .docx，遍历所有 run 原地替换文本，保留 100% 原始格式。
适用于 Word → Word 翻译场景。
"""

import copy
import logging
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

logger = logging.getLogger(__name__)


def _iter_text_elements(doc: Document):
    """遍历文档中所有可翻译的文本元素（run 级别）。"""
    # 正文段落
    for para in doc.paragraphs:
        for run in para.runs:
            if run.text.strip():
                yield run

    # 表格
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for run in para.runs:
                        if run.text.strip():
                            yield run

    # 页眉页脚
    for section in doc.sections:
        for header in (section.header, section.first_page_header, section.even_page_header):
            if header:
                for para in header.paragraphs:
                    for run in para.runs:
                        if run.text.strip():
                            yield run
        for footer in (section.footer, section.first_page_footer, section.even_page_footer):
            if footer:
                for para in footer.paragraphs:
                    for run in para.runs:
                        if run.text.strip():
                            yield run


def translate_docx_inplace(
    input_path: str,
    output_path: str,
    engine,  # BaseTranslateEngine
    src_lang: str = "en",
    tgt_lang: str = "zh",
) -> str:
    """
    克隆原始 .docx，原地翻译所有文本 run，保留全部格式。

    Args:
        input_path: 原始 .docx 路径
        output_path: 输出路径
        engine: 翻译引擎实例
        src_lang: 源语言
        tgt_lang: 目标语言

    Returns:
        输出文件路径
    """
    doc = Document(input_path)
    runs = list(_iter_text_elements(doc))

    # 去重：相同文本只翻译一次
    text_to_run: dict[str, list] = {}
    for run in runs:
        text = run.text.strip()
        if text:
            text_to_run.setdefault(text, []).append(run)

    unique_texts = list(text_to_run.keys())
    logger.info("Word 原地翻译: %d 个 run, %d 个唯一文本", len(runs), len(unique_texts))

    # 批量翻译
    translations: dict[str, str] = {}
    for i, text in enumerate(unique_texts):
        try:
            result = engine.translate(text, src_lang=src_lang, tgt_lang=tgt_lang)
            translations[text] = result.target_text
        except Exception as e:
            logger.warning("翻译失败 [%s]: %s", text[:50], e)
            translations[text] = text

        if (i + 1) % 20 == 0:
            logger.info("  翻译进度: %d/%d", i + 1, len(unique_texts))

    # 原地替换
    replaced = 0
    for src_text, tgt_text in translations.items():
        if tgt_text != src_text:
            for run in text_to_run[src_text]:
                run.text = run.text.replace(src_text, tgt_text)
                replaced += 1

    logger.info("  替换完成: %d 个 run", replaced)

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_path)
    return output_path
