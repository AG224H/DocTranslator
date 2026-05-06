"""
Ollama 外连适配器 (OllamaAdapter)
- 通过 HTTP REST API 连接本地 Ollama 服务
- 配置项：Ollama 地址（默认 http://localhost:11434）
- 自动拉取 Ollama 已安装模型列表供用户选择
- System Prompt 控制翻译腔调
"""

import json
from typing import Optional

import requests

from app.engines.base import BaseTranslateEngine, TranslatedSegment

DEFAULT_OLLAMA_HOST = "http://localhost:11434"

TONE_PROMPTS = {
    "formal": "请使用正式、专业的语言风格进行翻译。",
    "casual": "请使用口语化、自然的语言风格进行翻译。",
    "academic": "请使用学术论文的严谨风格进行翻译，保留专业术语的准确性。",
}

LANG_NAMES = {"en": "英文", "zh": "中文", "de": "德文", "ja": "日文", "fr": "法文", "ko": "韩文"}


class OllamaAdapter(BaseTranslateEngine):
    """Ollama 本地 LLM 翻译引擎。"""

    def __init__(self, host: Optional[str] = None, model: str = "qwen2.5:7b") -> None:
        self._host = host or DEFAULT_OLLAMA_HOST
        self._model = model
        self._name = "ollama"

    @property
    def name(self) -> str:
        return self._name

    @property
    def model(self) -> str:
        return self._model

    def set_model(self, model: str) -> None:
        self._model = model

    def set_host(self, host: str) -> None:
        self._host = host.rstrip("/")

    def list_models(self) -> list[dict]:
        """从 Ollama 拉取已安装的模型列表。

        返回: [{"name": str, "size": int, "modified_at": str}, ...]
        """
        try:
            resp = requests.get(f"{self._host}/api/tags", timeout=5)
            resp.raise_for_status()
            data = resp.json()
            return data.get("models", [])
        except Exception:
            return []

    def list_running_models(self) -> list[dict]:
        """列出当前正在运行的模型。"""
        try:
            resp = requests.get(f"{self._host}/api/ps", timeout=5)
            resp.raise_for_status()
            data = resp.json()
            return data.get("models", [])
        except Exception:
            return []

    def translate(
        self,
        text: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
    ) -> TranslatedSegment:
        src_name = LANG_NAMES.get(src_lang, src_lang)
        tgt_name = LANG_NAMES.get(tgt_lang, tgt_lang)

        system_prompt = (
            f"你是一个专业的{src_name}→{tgt_name}翻译引擎。"
            f"{TONE_PROMPTS.get(tone, TONE_PROMPTS['formal'])}"
            "请只返回译文，不要添加任何解释、注释或原文。"
        )
        system_prompt += self.build_glossary_prompt(glossary)

        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"请将以下{src_name}文本翻译为{tgt_name}：\n\n{text}"},
            ],
            "stream": False,
            "options": {
                "temperature": 0.3,
                "num_predict": min(4096, len(text) * 3),
            },
        }

        try:
            resp = requests.post(
                f"{self._host}/api/chat",
                headers={"Content-Type": "application/json"},
                json=payload,
                timeout=120,
            )
            resp.raise_for_status()
            data = resp.json()
            translated = data["message"]["content"].strip()
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"Ollama 请求失败: {e}") from e
        except (KeyError, json.JSONDecodeError) as e:
            raise RuntimeError(f"Ollama 响应解析失败: {e}") from e

        glossary_applied: list[str] = []
        if glossary:
            for src in glossary:
                if src.lower() in text.lower():
                    glossary_applied.append(src)

        return TranslatedSegment(
            source_text=text,
            target_text=translated,
            engine_name=f"{self._name}/{self._model}",
            glossary_applied=glossary_applied,
        )

    def check_quota(self) -> bool:
        """Ollama 本地无配额概念，仅检查服务连通性。"""
        ok, _ = self.precheck()
        return ok

    def precheck(self) -> tuple[bool, str]:
        """预检 Ollama 服务可用性及模型是否存在。"""
        try:
            # 检查服务连通性
            resp = requests.get(f"{self._host}/api/tags", timeout=5)
            if resp.status_code != 200:
                return False, f"Ollama 服务异常 (HTTP {resp.status_code})"

            # 检查模型是否存在
            models = resp.json().get("models", [])
            model_names = [m.get("name", "") for m in models]
            # 支持带 tag 和不带 tag 的模型名
            base_name = self._model.split(":")[0]
            found = any(
                m == self._model or m.startswith(base_name + ":") or m == base_name
                for m in model_names
            )
            if not found:
                return False, f"模型 '{self._model}' 未在 Ollama 中安装。可用模型: {model_names}"
            return True, f"Ollama 可用，模型 '{self._model}' 已就绪"
        except requests.exceptions.ConnectionError:
            return False, f"Ollama 服务未运行 ({self._host})"
        except Exception as e:
            return False, f"Ollama 连接失败: {e}"

    def get_engine_info(self) -> dict:
        return {
            "name": self._name,
            "display_name": f"Ollama ({self._model})",
            "type": "local",
            "online": True,
            "host": self._host,
            "model": self._model,
            "supports_glossary": False,
            "supports_formality": True,
        }
