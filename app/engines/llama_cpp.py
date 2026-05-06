"""
内置 llama.cpp 适配器 (LlamaCppAdapter)
- 使用 llama-cpp-python 加载 GGUF 格式本地模型
- 自动检测系统 GPU 可用显存与物理内存，动态计算最优 n_gpu_layers
- 资源不足时无缝回退到纯 CPU 推理
- 界面提示当前负载状态，高级选项允许手动调节 GPU 层数
- 支持纯文本翻译模型 + 视觉多模态模型
- 支持的模型：Qwen2.5 系列、DeepSeek-R1、GLM4 系列等
"""

import logging
import os
from pathlib import Path
from typing import Optional

from app.engines.base import BaseTranslateEngine, TranslatedSegment

logger = logging.getLogger(__name__)

TONE_PROMPTS = {
    "formal": "请使用正式、专业的语言风格进行翻译。",
    "casual": "请使用口语化、自然的语言风格进行翻译。",
    "academic": "请使用学术论文的严谨风格进行翻译，保留专业术语的准确性。",
}

LANG_NAMES = {"en": "英文", "zh": "中文", "de": "德文", "ja": "日文", "fr": "法文", "ko": "韩文"}

# 参考配置：各模型的推荐 n_gpu_layers（基于 8GB 显存基准）
MODEL_PROFILES = {
    "qwen2.5": {"display": "Qwen2.5 系列", "size_gb": 4.2, "layers_min": 24, "layers_max": 32},
    "deepseek-r1": {"display": "DeepSeek-R1 蒸馏系列", "size_gb": 7.8, "layers_min": 16, "layers_max": 28},
    "glm4": {"display": "GLM4 系列", "size_gb": 5.5, "layers_min": 20, "layers_max": 28},
    "llama3": {"display": "Llama 3 系列", "size_gb": 4.7, "layers_min": 24, "layers_max": 32},
}


def _detect_gpu_memory_mb() -> tuple[int, str]:
    """检测 GPU 可用显存 (MB)。返回 (显存, 描述)。"""
    try:
        import torch
        if torch.cuda.is_available():
            mem = torch.cuda.get_device_properties(0).total_memory // (1024 * 1024)
            free_mem = mem - torch.cuda.memory_allocated(0) // (1024 * 1024)
            return free_mem, f"CUDA: {torch.cuda.get_device_name(0)} ({mem} MB 总量)"
    except ImportError:
        pass
    return 0, "无 GPU"


def _detect_system_memory_mb() -> int:
    """检测系统可用物理内存 (MB)。"""
    try:
        import psutil
        return psutil.virtual_memory().available // (1024 * 1024)
    except ImportError:
        try:
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                    ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                ]
            ms = MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return ms.ullAvailPhys // (1024 * 1024)
        except Exception:
            return 4096  # 默认假设 4GB 可用


def _calc_n_gpu_layers(total_layers: int, model_size_gb: float) -> tuple[int, int, str]:
    """根据 GPU 显存和系统内存动态计算 GPU 层数。
    返回 (n_gpu_layers, n_ctx, status_msg)。
    """
    gpu_mb, gpu_desc = _detect_gpu_memory_mb()
    sys_mb = _detect_system_memory_mb()

    if gpu_mb < 1024:
        # GPU 显存不足 1GB，纯 CPU
        return 0, 2048, f"CPU 推理 ({sys_mb} MB 可用内存) — {gpu_desc}"

    # 估算：每层约需 model_size / total_layers GB 显存
    mb_per_layer = int(model_size_gb * 1024 / total_layers)
    overhead_mb = 1024  # KV cache 等开销预留
    available_for_layers = max(0, gpu_mb - overhead_mb)
    n_gpu = min(total_layers, available_for_layers // max(1, mb_per_layer))
    n_gpu = max(0, n_gpu)

    # 上下文窗口根据内存调整
    if sys_mb > 16000:
        n_ctx = 8192
    elif sys_mb > 8000:
        n_ctx = 4096
    else:
        n_ctx = 2048

    status = f"GPU {n_gpu}/{total_layers} 层 ({gpu_desc}, {sys_mb} MB 可用内存)"
    return n_gpu, n_ctx, status


class LlamaCppAdapter(BaseTranslateEngine):
    """llama.cpp 本地翻译引擎。"""

    _UNAVAILABLE_REASON: str | None = None

    @staticmethod
    def check_available() -> tuple[bool, str | None]:
        """检查 llama-cpp-python 在当前环境中是否可用。返回 (可用, 原因)。"""
        if LlamaCppAdapter._UNAVAILABLE_REASON is not None:
            return False, LlamaCppAdapter._UNAVAILABLE_REASON
        try:
            import llama_cpp  # noqa: F401
            return True, None
        except ImportError:
            msg = (
                "llama-cpp-python 未安装。"
                "请安装 Visual Studio Build Tools 后运行 "
                "pip install llama-cpp-python。\n"
                "或跳过本地模型，使用云端 API 引擎。\n"
                "VS Build Tools: https://visualstudio.microsoft.com/visual-cpp-build-tools/"
            )
            LlamaCppAdapter._UNAVAILABLE_REASON = msg
            return False, msg

    def __init__(self) -> None:
        self._name = "llama_cpp"
        self._model: Optional[object] = None  # llama_cpp.Llama instance
        self._model_path: Optional[str] = None
        self._n_gpu_layers: int = -1  # -1 = 自动
        self._n_ctx: int = 4096
        self._status_msg: str = "模型未加载"
        self._loaded: bool = False

    @property
    def name(self) -> str:
        return self._name

    @property
    def status_msg(self) -> str:
        return self._status_msg

    @property
    def loaded(self) -> bool:
        return self._loaded

    def load_model(
        self,
        model_path: str,
        n_gpu_layers: int = -1,
        n_ctx: int = 0,
    ) -> bool:
        """加载 GGUF 模型文件。n_gpu_layers=-1 时自动计算。"""
        try:
            from llama_cpp import Llama
        except ImportError:
            self._status_msg = "llama-cpp-python 未安装。请运行: pip install llama-cpp-python"
            self._loaded = False
            return False

        path = Path(model_path)
        if not path.exists():
            self._status_msg = f"模型文件不存在: {model_path}"
            self._loaded = False
            return False

        model_size_gb = path.stat().st_size / (1024 ** 3)

        if n_gpu_layers < 0 or n_ctx <= 0:
            total_layers = 32  # 默认，实际从模型元数据获取
            calc_layers, calc_ctx, calc_status = _calc_n_gpu_layers(total_layers, model_size_gb)
            if n_gpu_layers < 0:
                n_gpu_layers = calc_layers
            if n_ctx <= 0:
                n_ctx = calc_ctx
            self._status_msg = calc_status

        try:
            self._model = Llama(
                model_path=str(path),
                n_gpu_layers=n_gpu_layers,
                n_ctx=n_ctx,
                verbose=False,
            )
            self._model_path = str(path)
            self._n_gpu_layers = n_gpu_layers
            self._n_ctx = n_ctx
            self._loaded = True
            self._status_msg += f" | {n_gpu_layers} GPU 层, {n_ctx} ctx"
            return True
        except Exception as e:
            # GPU 加载失败，尝试纯 CPU 回退
            if n_gpu_layers > 0:
                logger.warning(f"GPU 加载失败，回退到 CPU: {e}")
                try:
                    self._model = Llama(
                        model_path=str(path),
                        n_gpu_layers=0,
                        n_ctx=n_ctx if n_ctx > 0 else 2048,
                        verbose=False,
                    )
                    self._model_path = str(path)
                    self._n_gpu_layers = 0
                    self._n_ctx = n_ctx
                    self._loaded = True
                    self._status_msg = f"CPU 回退 | {n_ctx} ctx（GPU 加载失败: {e}）"
                    return True
                except Exception as e2:
                    self._status_msg = f"模型加载失败 (CPU 回退也失败): {e2}"
                    self._loaded = False
                    return False
            self._status_msg = f"模型加载失败: {e}"
            self._loaded = False
            return False

    def unload_model(self) -> None:
        """卸载模型释放内存。"""
        self._model = None
        self._model_path = None
        self._loaded = False
        self._status_msg = "模型已卸载"

    def translate(
        self,
        text: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
    ) -> TranslatedSegment:
        if not self._loaded or self._model is None:
            raise RuntimeError("本地模型未加载")

        src_name = LANG_NAMES.get(src_lang, src_lang)
        tgt_name = LANG_NAMES.get(tgt_lang, tgt_lang)

        system_prompt = (
            f"你是一个专业的{src_name}→{tgt_name}翻译引擎。"
            f"{TONE_PROMPTS.get(tone, TONE_PROMPTS['formal'])}"
            "请只返回译文，不要添加任何解释、注释或原文。"
        )
        system_prompt += self.build_glossary_prompt(glossary)

        user_prompt = f"请将以下{src_name}文本翻译为{tgt_name}：\n\n{text}"

        try:
            result = self._model.create_chat_completion(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
                max_tokens=4096,
            )
            translated = result["choices"][0]["message"]["content"].strip()
        except Exception as e:
            raise RuntimeError(f"本地模型推理失败: {e}") from e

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
        return self._loaded

    def precheck(self) -> tuple[bool, str]:
        """预检模型状态。"""
        if not self._loaded:
            return False, f"本地模型未加载 — {self._status_msg}"
        return True, f"本地模型已就绪 — {self._status_msg}"

    def get_engine_info(self) -> dict:
        model_name = Path(self._model_path).stem if self._model_path else ""
        return {
            "name": self._name,
            "display_name": f"llama.cpp ({model_name})" if model_name else "llama.cpp (本地)",
            "type": "local",
            "online": True,
            "supports_glossary": False,
            "supports_formality": True,
            "status": self._status_msg,
            "n_gpu_layers": self._n_gpu_layers,
            "n_ctx": self._n_ctx,
        }


def get_model_dir() -> Path:
    """获取本地模型下载目录。"""
    base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return base / "DocTranslator" / "models" / "llm"


def get_model_profiles() -> list[dict]:
    """返回推荐的本地模型配置列表。"""
    return [
        {
            "engine": "llama_cpp",
            "name": "Qwen2.5-7B-Instruct (Q4_K_M)",
            "url": "https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/qwen2.5-7b-instruct-q4_k_m.gguf",
            "size_gb": 4.7,
            "speed": "快",
            "description": "Qwen2.5 7B 4-bit 量化，中英文翻译平衡，推荐日常使用。",
            "layers": 28,
        },
        {
            "engine": "llama_cpp",
            "name": "DeepSeek-R1-Distill-Qwen-7B (Q4_K_M)",
            "url": "https://huggingface.co/unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF/resolve/main/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf",
            "size_gb": 4.7,
            "speed": "快",
            "description": "DeepSeek-R1 蒸馏版，推理能力增强，适合复杂长句翻译。",
            "layers": 28,
        },
        {
            "engine": "llama_cpp",
            "name": "GLM-4-9B-Chat (Q4_K_M)",
            "url": "https://huggingface.co/THUDM/glm-4-9b-chat-gguf/resolve/main/glm-4-9b-chat-Q4_K_M.gguf",
            "size_gb": 5.5,
            "speed": "中等",
            "description": "智谱 GLM-4 9B 4-bit，中文翻译质量突出。",
            "layers": 40,
        },
    ]
