"""
MiniMax 翻译适配器 (MiniMaxAdapter)
- 使用 MiniMax API（HTTP requests）
- 长文本能力强
- System Prompt 控制翻译腔调
"""

import json
from typing import Optional

import requests

from app.engines.base import BaseTranslateEngine, TranslatedSegment

MINIMAX_BASE = "https://api.minimax.chat/v1"
MINIMAX_CHAT = f"{MINIMAX_BASE}/text/chatcompletion_v2"

TONE_PROMPTS = {
    "formal": "请使用正式、专业的语言风格进行翻译。",
    "casual": "请使用口语化、自然的语言风格进行翻译。",
    "academic": "请使用学术论文的严谨风格进行翻译，保留专业术语的准确性。",
}

LANG_NAMES = {"en": "英文", "zh": "中文", "de": "德文", "ja": "日文", "fr": "法文", "ko": "韩文"}


class MiniMaxAdapter(BaseTranslateEngine):
    """MiniMax API 翻译引擎。"""

    def __init__(self, api_key: Optional[str] = None, group_id: Optional[str] = None) -> None:
        self._api_key = api_key
        self._group_id = group_id
        self._name = "minimax"

    @property
    def name(self) -> str:
        return self._name

    def set_api_key(self, key: str) -> None:
        self._api_key = key

    def set_group_id(self, gid: str) -> None:
        self._group_id = gid

    def translate(
        self,
        text: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
    ) -> TranslatedSegment:
        if not self._api_key:
            raise ValueError("MiniMax API Key 未配置")
        if not self._group_id:
            raise ValueError("MiniMax Group ID 未配置")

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
            "model": "abab6.5s-chat",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"请将以下{src_name}文本翻译为{tgt_name}：\n\n{text}"},
            ],
            "temperature": 0.3,
            "tokens_to_generate": min(4096, len(text) * 3),
        }

        try:
            resp = requests.post(
                MINIMAX_CHAT,
                headers=headers,
                json=payload,
                timeout=60,
                params={"GroupId": self._group_id},
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("base_resp", {}).get("status_code") != 0:
                raise RuntimeError(
                    f"MiniMax API 错误: {data['base_resp'].get('status_msg', 'unknown')}"
                )
            translated = data["choices"][0]["messages"][0]["content"].strip()
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"MiniMax API 请求失败: {e}") from e
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise RuntimeError(f"MiniMax API 响应解析失败: {e}") from e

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
            return False, "MiniMax API Key 未配置"
        if not self._group_id:
            return False, "MiniMax Group ID 未配置"
        try:
            headers = {
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": "abab6.5s-chat",
                "messages": [{"role": "user", "content": "test"}],
                "tokens_to_generate": 1,
            }
            resp = requests.post(
                MINIMAX_CHAT,
                headers=headers,
                json=payload,
                timeout=10,
                params={"GroupId": self._group_id},
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("base_resp", {}).get("status_code") == 0:
                    return True, "MiniMax API 可用"
            return False, f"MiniMax API 返回 {resp.status_code}"
        except Exception as e:
            return False, f"MiniMax 连接失败: {e}"

    def get_engine_info(self) -> dict:
        return {
            "name": self._name,
            "display_name": "MiniMax API",
            "type": "cloud",
            "online": self._api_key is not None,
            "supports_glossary": False,
            "supports_formality": True,
        }
