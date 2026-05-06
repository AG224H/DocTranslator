"""
Pdf2zh 导出器 (Pdf2zhExporter)

将 pdf2zh-next (PDFMathTranslate v2, BabelDOC 后端) 作为子进程调用，
封装为 DocTranslator 统一导出接口。
pdf2zh 在保留 PDF 原始排版的基础上进行翻译，输出译文 PDF 或双语对照 PDF。

需要独立的 Python 3.12 虚拟环境：
  .venv_pdf2zh/Scripts/pdf2zh_next.exe

v2.8.2 引擎映射 (--<engine> flag + --<engine>-api-key):
  DocTranslator 引擎 → pdf2zh-next flag
  deepseek           → --deepseek
  qwen               → --qwenmt
  glm                → --zhipu
  deepl              → --deepl
  ollama             → --ollama
"""

import logging
import os
import subprocess
from pathlib import Path
from typing import Callable, Optional

import fitz

logger = logging.getLogger(__name__)

# Engine → pdf2zh-next CLI flag (boolean flag, not --service <name>)
ENGINE_TO_FLAG: dict[str, str] = {
    "deepseek": "--deepseek",
    "qwen": "--qwenmt",
    "glm": "--zhipu",
    "deepl": "--deepl",
    "ollama": "--ollama",
}

ENGINE_TO_APIKEY_FLAG: dict[str, str] = {
    "deepseek": "--deepseek-api-key",
    "qwen": "--qwenmt-api-key",
    "glm": "--zhipu-api-key",
    "deepl": "--deepl-auth-key",
}

# 仍保留环境变量作为后备方式（ollama 等无 CLI key 参数的引擎）
ENGINE_TO_ENV_VAR: dict[str, str] = {
    "deepseek": "DEEPSEEK_API_KEY",
    "qwen": "ALI_API_KEY",
    "glm": "ZHIPU_API_KEY",
    "deepl": "DEEPL_API_KEY",
    "ollama": "",
}

LANG_MAP: dict[str, str] = {
    "en": "en", "zh": "zh", "ja": "ja", "ko": "ko",
    "fr": "fr", "de": "de", "es": "es", "ru": "ru",
    "pt": "pt", "ar": "ar",
}


def _compress_pdf(filepath: str) -> None:
    """子集化字体 + 最大压缩，原地替换。BabelDOC 原始输出 ~19MB → ~300KB。"""
    doc = fitz.open(filepath)
    try:
        doc.subset_fonts(fallback=True)
    except Exception:
        pass
    tmp = filepath + ".tmp"
    doc.save(tmp, deflate=True, garbage=4, clean=True)
    doc.close()
    os.replace(tmp, filepath)


def _find_pdf2zh_cli() -> str:
    """找到 pdf2zh-next CLI 可执行文件路径。"""
    project_root = Path(__file__).resolve().parent.parent.parent
    candidates = [
        project_root / ".venv_pdf2zh" / "Scripts" / "pdf2zh_next.exe",
        project_root / ".venv_pdf2zh" / "bin" / "pdf2zh_next",
    ]
    for c in candidates:
        if c.exists():
            return str(c)

    return "pdf2zh_next"


class Pdf2zhExporter:
    """PDF 格式保留翻译导出器 — 通过 subprocess 调用 pdf2zh-next CLI。"""

    def __init__(
        self,
        engine_name: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
    ) -> None:
        if engine_name not in ENGINE_TO_FLAG:
            raise ValueError(
                f"引擎 '{engine_name}' 不支持 pdf2zh 集成，可用: {list(ENGINE_TO_FLAG)}"
            )
        self._engine = engine_name
        self._engine_flag = ENGINE_TO_FLAG[engine_name]
        self._apikey_flag = ENGINE_TO_APIKEY_FLAG.get(engine_name)
        self._src_lang = LANG_MAP.get(src_lang, src_lang)
        self._tgt_lang = LANG_MAP.get(tgt_lang, tgt_lang)

    @property
    def engine_name(self) -> str:
        return self._engine

    def export(
        self,
        input_path: str,
        output_dir: str,
        mode: str = "bilingual",
        api_key: str | None = None,
        progress_callback: Callable[[str, str], None] | None = None,
    ) -> dict[str, str]:
        """
        导出译文 PDF（通过 subprocess 调用 pdf2zh-next CLI）。

        Args:
            input_path: 源 PDF 文件路径
            output_dir: 输出目录
            mode: "bilingual" 输出双语对照, "mono" 仅译文
            api_key: API Key（可选）
            progress_callback: 可选的回调函数 (event_type, message)

        Returns:
            {"mono": 译文PDF路径, "dual": 双语PDF路径}
        """
        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)

        from app.exporters.scanned_pdf_processor import ScannedPdfProcessor

        processor = ScannedPdfProcessor()
        actual_input = input_path
        ocr_temp = None

        if processor.is_scanned(input_path):
            if progress_callback:
                progress_callback("status", "检测到扫描件，正在 OCR 处理...")

            ocr_temp = Path(input_path).parent / f"{Path(input_path).stem}_ocr_temp.pdf"
            processor.ocr_preprocess(
                input_path,
                ocr_temp,
                src_lang=self._src_lang,
            )

            actual_input = str(ocr_temp)
            if progress_callback:
                progress_callback("status", "OCR 完成，开始翻译...")

        cli = _find_pdf2zh_cli()
        input_abs = os.path.abspath(actual_input)

        cmd = [
            cli,
            input_abs,
            self._engine_flag,
            "--lang-in", self._src_lang,
            "--lang-out", self._tgt_lang,
            "--output", str(out_path.resolve()),
            "--enhance-compatibility",
            "--auto-enable-ocr-workaround",
            "--watermark-output-mode", "no_watermark",
        ]

        # API key via CLI flag (preferred for v2)
        if self._apikey_flag and api_key:
            cmd.extend([self._apikey_flag, api_key])

        if mode == "mono":
            cmd.append("--no-dual")

        # 构建环境变量（作为后备，部分引擎仍需要）
        env = os.environ.copy()
        env_var = ENGINE_TO_ENV_VAR.get(self._engine, "")
        if env_var and api_key:
            env[env_var] = api_key

        logger.info("pdf2zh-next: %s", " ".join(cmd))
        if api_key:
            logger.debug("pdf2zh-next api_key: %s***", api_key[:8])

        try:
            result = subprocess.run(
                cmd,
                env=env,
                capture_output=True,
                text=True,
                timeout=600,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("pdf2zh-next 翻译超时（10 分钟）")

        if result.returncode != 0:
            stderr = result.stderr.strip()
            logger.error("pdf2zh-next 返回非零退出码 %d: %s", result.returncode, stderr)
            raise RuntimeError(f"pdf2zh-next 失败 (exit {result.returncode}): {stderr[:500]}")

        # 构建输出文件路径
        # v2 no_watermark 命名: {stem}.no_watermark.{lang}.{type}.pdf
        # v2 默认命名: {stem}.{lang}.{type}.pdf
        # v1 命名: {stem}-{type}.pdf
        filename = Path(input_path).stem
        candidates = {
            "mono": [
                out_path / f"{filename}.no_watermark.{self._tgt_lang}.mono.pdf",
                out_path / f"{filename}.{self._tgt_lang}.mono.pdf",
                out_path / f"{filename}-mono.pdf",
            ],
            "dual": [
                out_path / f"{filename}.no_watermark.{self._tgt_lang}.dual.pdf",
                out_path / f"{filename}.{self._tgt_lang}.dual.pdf",
                out_path / f"{filename}-dual.pdf",
            ],
        }

        found = {}
        for key, paths in candidates.items():
            for p in paths:
                if p.exists():
                    found[key] = str(p)
                    break

        if not found:
            stdout = result.stdout.strip()[:500]
            raise RuntimeError(
                f"pdf2zh-next 未生成输出文件。stdout: {stdout}\nstderr: {result.stderr.strip()[:500]}"
            )

        # 压缩输出文件（BabelDOC 嵌入完整字体，~19MB → ~300KB）
        for path in found.values():
            _compress_pdf(path)

        # 清理临时 OCR 文件
        if ocr_temp is not None and ocr_temp.exists():
            ocr_temp.unlink()

        return found

    @staticmethod
    def get_output_paths(input_path: str, output_dir: str, tgt_lang: str = "zh") -> dict[str, str]:
        """提前计算输出文件路径（不实际运行翻译）。v2 no_watermark 命名: {stem}.no_watermark.{lang}.{type}.pdf"""
        filename = Path(input_path).stem
        out = Path(output_dir)
        return {
            "mono": str(out / f"{filename}.no_watermark.{tgt_lang}.mono.pdf"),
            "dual": str(out / f"{filename}.no_watermark.{tgt_lang}.dual.pdf"),
        }
