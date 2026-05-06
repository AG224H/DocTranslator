"""
翻译引擎基类 (BaseTranslateEngine)
- 定义统一翻译接口
- 定义 API 预检接口
- 子类实现各云端 API / 本地模型的具体翻译逻辑
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class TranslatedSegment:
    """翻译结果段。"""
    source_text: str
    target_text: str
    engine_name: str = ""
    tm_match: bool = False         # 是否来自翻译记忆
    tm_score: float = 0.0          # TM 匹配分数 (0-100)
    glossary_applied: list[str] = field(default_factory=list)  # 被应用的术语


class BaseTranslateEngine(ABC):
    """翻译引擎抽象基类。"""

    @property
    @abstractmethod
    def name(self) -> str:
        """引擎标识名称，如 'deepseek', 'deepl' 等。"""
        ...

    @abstractmethod
    def translate(
        self,
        text: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
    ) -> TranslatedSegment:
        """翻译单段文本。

        Args:
            text: 待翻译文本
            src_lang: 源语言代码
            tgt_lang: 目标语言代码
            glossary: 术语表 {原文: 译文}
            tone: 翻译腔调 (formal/casual/academic)

        Returns:
            TranslatedSegment 包含译文和元信息
        """
        ...

    def check_quota(self) -> bool:
        """API 预检：发送最小请求验证配额与连通性。默认返回 True。"""
        return True

    def build_glossary_prompt(self, glossary: Optional[dict[str, str]]) -> str:
        """将术语表转换为 Prompt 指令。"""
        if not glossary:
            return ""
        lines = ["\n术语表（请严格遵循以下翻译）："]
        for src, tgt in glossary.items():
            lines.append(f'  "{src}" → "{tgt}"')
        return "\n".join(lines)

    def build_exclusion_prompt(self, exclusions: Optional[list[str]]) -> str:
        """将排除规则转换为 Prompt 指令。"""
        if not exclusions:
            return ""
        lines = ["\n以下内容请保持原文不翻译："]
        for pattern in exclusions:
            lines.append(f"  - 匹配模式: {pattern}")
        return "\n".join(lines)
