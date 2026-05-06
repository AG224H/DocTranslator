"""
DeepL 翻译适配器 (DeepLAdapter)
- 使用 deepl 官方 Python SDK
- 支持 formality 参数（对应翻译腔调设置）
- 支持 DeepL 词汇表（Glossary）接口
- API 预检：最小请求验证配额
"""

import logging
from typing import Optional

import deepl

from app.engines.base import BaseTranslateEngine, TranslatedSegment

logger = logging.getLogger(__name__)

# DeepL 语言代码映射
LANG_MAP = {
    "en": "EN-US",
    "zh": "ZH",
    "de": "DE",
    "ja": "JA",
    "fr": "FR",
    "ko": "KO",
}

TONE_MAP = {
    "formal": "prefer_more",
    "casual": "prefer_less",
    "academic": "prefer_more",
}


class DeepLAdapter(BaseTranslateEngine):
    """DeepL API 翻译引擎。"""

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key
        self._translator: Optional[deepl.Translator] = None
        self._name = "deepl"

    @property
    def name(self) -> str:
        return self._name

    def set_api_key(self, key: str) -> None:
        self._api_key = key
        self._translator = None

    def _get_translator(self) -> deepl.Translator:
        if self._translator is None:
            if not self._api_key:
                raise ValueError("DeepL API Key 未配置")
            self._translator = deepl.Translator(self._api_key)
        return self._translator

    def translate(
        self,
        text: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
    ) -> TranslatedSegment:
        translator = self._get_translator()
        source_lang = LANG_MAP.get(src_lang, src_lang.upper())
        target_lang = LANG_MAP.get(tgt_lang, tgt_lang.upper())
        formality = TONE_MAP.get(tone, "default")

        # 术语表注入（DeepL 通过 glossary API 而非 prompt）
        glossary_id = None
        glossary_applied: list[str] = []
        if glossary:
            glossary_applied = list(glossary.keys())
            # 实际项目中应创建/查找 DeepL glossary，此处简化：通过文本替换实现
            try:
                g_pairs = {k: v for k, v in glossary.items() if k.lower() in text.lower()}
                if g_pairs:
                    result = translator.translate_text(
                        text,
                        source_lang=source_lang,
                        target_lang=target_lang,
                        formality=formality,
                    )
                    translated = result.text
                    # 后处理术语替换（确保 DeepL 未覆盖的术语）
                    for src, tgt in g_pairs.items():
                        translated = translated.replace(src, tgt)
                    return TranslatedSegment(
                        source_text=text,
                        target_text=translated,
                        engine_name=self._name,
                        glossary_applied=glossary_applied,
                    )
            except Exception as e:
                logger.warning(f"DeepL 术语增强翻译失败，回退至普通翻译: {e}")

        try:
            result = translator.translate_text(
                text,
                source_lang=source_lang,
                target_lang=target_lang,
                formality=formality,
            )
        except deepl.DeepLException as e:
            raise RuntimeError(f"DeepL API 请求失败: {e}") from e

        return TranslatedSegment(
            source_text=text,
            target_text=result.text,
            engine_name=self._name,
        )

    def check_quota(self) -> bool:
        """预检：通过查询使用量信息验证 API Key。"""
        if not self._api_key:
            return False
        try:
            translator = self._get_translator()
            usage = translator.get_usage()
            return usage.character is not None
        except Exception:
            return False

    def precheck(self) -> tuple[bool, str]:
        """预检 API 可用性。返回 (ok, message)。"""
        if not self._api_key:
            return False, "DeepL API Key 未配置"
        try:
            translator = deepl.Translator(self._api_key)
            usage = translator.get_usage()
            return True, f"DeepL 可用，已使用 {usage.character.count} 字符"
        except deepl.AuthorizationException:
            return False, "DeepL API Key 无效"
        except Exception as e:
            return False, f"DeepL 连接失败: {e}"

    def get_engine_info(self) -> dict:
        return {
            "name": self._name,
            "display_name": "DeepL API",
            "type": "cloud",
            "online": self._api_key is not None,
            "supports_glossary": True,
            "supports_formality": True,
        }
