"""
DeepSeek 翻译适配器 (DeepSeekAdapter)
- 使用 DeepSeek API (OpenAI 兼容接口) 进行翻译
- System Prompt 控制翻译腔调
- 术语注入 Prompt
- API 预检：最小请求验证配额与连通性
"""

import json
from typing import Optional

import requests

from app.engines.base import BaseTranslateEngine, TranslatedSegment

DEEPSEEK_BASE = "https://api.deepseek.com/v1"
DEEPSEEK_CHAT = f"{DEEPSEEK_BASE}/chat/completions"

TONE_PROMPTS = {
    "formal": "请使用正式、专业的语言风格进行翻译。",
    "casual": "请使用口语化、自然的语言风格进行翻译。",
    "academic": "请使用学术论文的严谨风格进行翻译，保留专业术语的准确性。",
}


class DeepSeekAdapter(BaseTranslateEngine):
    """DeepSeek API 翻译引擎。"""

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key
        self._name = "deepseek"

    @property
    def name(self) -> str:
        return self._name

    def set_api_key(self, key: str) -> None:
        self._api_key = key

    @property
    def api_key(self) -> Optional[str]:
        return self._api_key

    def translate(
        self,
        text: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
    ) -> TranslatedSegment:
        if not self._api_key:
            raise ValueError("DeepSeek API Key 未配置")

        lang_names = {"en": "英文", "zh": "中文", "de": "德文", "ja": "日文", "fr": "法文", "ko": "韩文"}
        src_name = lang_names.get(src_lang, src_lang)
        tgt_name = lang_names.get(tgt_lang, tgt_lang)

        system_prompt = f"你是一个专业的{src_name}→{tgt_name}翻译引擎。{TONE_PROMPTS.get(tone, TONE_PROMPTS['formal'])}请只返回译文，不要添加任何解释、注释或原文。"
        system_prompt += self.build_glossary_prompt(glossary)

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"请将以下{src_name}文本翻译为{tgt_name}：\n\n{text}"},
            ],
            "temperature": 0.3,
            "max_tokens": 4096,
        }

        try:
            resp = requests.post(DEEPSEEK_CHAT, headers=headers, json=payload, timeout=60)
            resp.raise_for_status()
            data = resp.json()
            translated = data["choices"][0]["message"]["content"].strip()
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"DeepSeek API 请求失败: {e}") from e
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise RuntimeError(f"DeepSeek API 响应解析失败: {e}") from e

        glossary_applied = []
        if glossary:
            for src, tgt in glossary.items():
                if src.lower() in text.lower() and tgt in translated:
                    glossary_applied.append(src)

        return TranslatedSegment(
            source_text=text,
            target_text=translated,
            engine_name=self._name,
            glossary_applied=glossary_applied,
        )

    def check_quota(self) -> bool:
        """发送单个单词翻译请求以验证配额和连通性。"""
        if not self._api_key:
            return False
        try:
            result = self.translate("test", src_lang="en", tgt_lang="zh")
            return bool(result.target_text)
        except Exception:
            return False
