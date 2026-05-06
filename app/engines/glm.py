"""
GLM 翻译适配器 (GLMAdapter)
- 智谱 ChatGLM API（OpenAI 兼容接口）
- 中文特化，有免费额度
- System Prompt 控制翻译腔调
"""

import json
from typing import Optional

import requests

from app.engines.base import BaseTranslateEngine, TranslatedSegment

GLM_BASE = "https://open.bigmodel.cn/api/paas/v4"
GLM_CHAT = f"{GLM_BASE}/chat/completions"

TONE_PROMPTS = {
    "formal": "请使用正式、专业的语言风格进行翻译。",
    "casual": "请使用口语化、自然的语言风格进行翻译。",
    "academic": "请使用学术论文的严谨风格进行翻译，保留专业术语的准确性。",
}

LANG_NAMES = {"en": "英文", "zh": "中文", "de": "德文", "ja": "日文", "fr": "法文", "ko": "韩文"}


class GLMAdapter(BaseTranslateEngine):
    """智谱 GLM API 翻译引擎。"""

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key
        self._name = "glm"

    @property
    def name(self) -> str:
        return self._name

    def set_api_key(self, key: str) -> None:
        self._api_key = key

    def translate(
        self,
        text: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
    ) -> TranslatedSegment:
        if not self._api_key:
            raise ValueError("GLM API Key 未配置")

        src_name = LANG_NAMES.get(src_lang, src_lang)
        tgt_name = LANG_NAMES.get(tgt_lang, tgt_lang)

        system_prompt = (
            f"你是一个专业的{src_name}→{tgt_name}翻译引擎。"
            f"{TONE_PROMPTS.get(tone, TONE_PROMPTS['formal'])}"
            "请只返回译文，不要添加任何解释、注释或原文。"
        )
        system_prompt += self.build_glossary_prompt(glossary)

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": "glm-4",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"请将以下{src_name}文本翻译为{tgt_name}：\n\n{text}"},
            ],
            "temperature": 0.3,
            "max_tokens": 4096,
        }

        try:
            resp = requests.post(GLM_CHAT, headers=headers, json=payload, timeout=60)
            resp.raise_for_status()
            data = resp.json()
            translated = data["choices"][0]["message"]["content"].strip()
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"GLM API 请求失败: {e}") from e
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise RuntimeError(f"GLM API 响应解析失败: {e}") from e

        glossary_applied: list[str] = []
        if glossary:
            for src in glossary:
                if src.lower() in text.lower():
                    glossary_applied.append(src)

        return TranslatedSegment(
            source_text=text,
            target_text=translated,
            engine_name=self._name,
            glossary_applied=glossary_applied,
        )

    def check_quota(self) -> bool:
        ok, _ = self.precheck()
        return ok

    def precheck(self) -> tuple[bool, str]:
        """预检 API 可用性。"""
        if not self._api_key:
            return False, "GLM API Key 未配置"
        try:
            headers = {
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": "glm-4",
                "messages": [{"role": "user", "content": "test"}],
                "max_tokens": 1,
            }
            resp = requests.post(GLM_CHAT, headers=headers, json=payload, timeout=10)
            if resp.status_code == 200:
                return True, "GLM API 可用"
            return False, f"GLM API 返回 {resp.status_code}: {resp.text[:100]}"
        except Exception as e:
            return False, f"GLM 连接失败: {e}"

    def get_engine_info(self) -> dict:
        return {
            "name": self._name,
            "display_name": "智谱 GLM API",
            "type": "cloud",
            "online": self._api_key is not None,
            "supports_glossary": False,
            "supports_formality": True,
        }
