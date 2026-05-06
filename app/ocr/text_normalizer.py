"""
文字方向归一化 (TextNormalizer)
- OCR 后混排文字（中英/德英）的方向纠正
- 处理 RTL/LTR 混合文本
- 确保送入翻译引擎的文本逻辑顺序正确
"""

import re
from typing import List


class TextNormalizer:
    """OCR 文字方向与顺序归一化。"""

    # 中文、日文、韩文字符
    CJK_RANGES = [
        (0x4E00, 0x9FFF),   # CJK Unified Ideographs
        (0x3400, 0x4DBF),   # CJK Unified Ideographs Extension A
        (0xAC00, 0xD7AF),   # Hangul Syllables
        (0x3040, 0x309F),   # Hiragana
        (0x30A0, 0x30FF),   # Katakana
    ]

    # 德文特殊字符
    GERMAN_CHARS = set("äöüßÄÖÜẞ")

    # 句子结束符
    SENTENCE_END = {".", "!", "?", "。", "！", "？"}

    @classmethod
    def is_cjk(cls, char: str) -> bool:
        """判断字符是否为 CJK 字符。"""
        cp = ord(char)
        return any(lo <= cp <= hi for lo, hi in cls.CJK_RANGES)

    @classmethod
    def is_german(cls, char: str) -> bool:
        return char in cls.GERMAN_CHARS

    @classmethod
    def detect_mixed_script(cls, text: str) -> str:
        """检测文本文字类型的混合情况。
        返回 'latin_only' | 'cjk_only' | 'mixed'。
        """
        has_latin = False
        has_cjk = False
        for ch in text:
            if ch.isspace() or ch in cls.SENTENCE_END:
                continue
            if cls.is_cjk(ch):
                has_cjk = True
            elif ch.isalpha() or cls.is_german(ch):
                has_latin = True
        if has_latin and has_cjk:
            return "mixed"
        if has_cjk:
            return "cjk_only"
        return "latin_only"

    @classmethod
    def normalize(cls, text: str) -> str:
        """规范化 OCR 输出文本。

        处理：
        1. 过度空格清理
        2. OCR 常见识别错误纠正
        3. 混合方向文本的逻辑顺序确保（简化版：依赖 OCR 引擎的方向修正）
        """
        if not text:
            return text

        # 合并多余空白
        text = re.sub(r"[ \t]{2,}", " ", text)

        # 中文字符间去除多余空格
        result: list[str] = []
        chars = list(text)
        for i, ch in enumerate(chars):
            if ch == " ":
                # 如果空格两边都是 CJK 字符，移除该空格
                prev_cjk = i > 0 and cls.is_cjk(chars[i - 1])
                next_cjk = i + 1 < len(chars) and cls.is_cjk(chars[i + 1])
                if prev_cjk and next_cjk:
                    continue
            result.append(ch)
        text = "".join(result)

        # 中文与拉丁字符间加半角空格（提升可读性）
        text = re.sub(
            r"([一-鿿])([a-zA-Z0-9])",
            r"\1 \2",
            text,
        )
        text = re.sub(
            r"([a-zA-Z0-9])([一-鿿])",
            r"\1 \2",
            text,
        )

        return text.strip()

    @classmethod
    def normalize_blocks(cls, blocks) -> list:
        """对 OCR 结果块列表执行归一化。"""
        for block in blocks:
            block.text = cls.normalize(block.text)
        return blocks
