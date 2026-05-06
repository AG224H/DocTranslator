"""
Markdown 导出器 (MarkdownExporter)

将 PDF/Word 翻译为 Markdown 格式。
PDF 用 PyMuPDF4LLM（文字版）或 Marker（扫描件/高精度模式）提取。
Word 用 pandoc 提取。
"""

import logging
import subprocess
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)


class MarkdownExporter:
    """将文档翻译为 Markdown 格式输出。"""

    def __init__(
        self,
        translate_engine,
        src_lang: str,
        tgt_lang: str,
        use_docling: bool = False,
        use_marker: bool = False,
        progress_callback: Callable | None = None,
    ) -> None:
        self.engine = translate_engine
        self.src_lang = src_lang
        self.tgt_lang = tgt_lang
        self.use_docling = use_docling
        self.use_marker = use_marker
        self.progress_callback = progress_callback

    # ─── PDF → Markdown ─────────────────────────────────────────

    def pdf_to_markdown(
        self,
        input_path: str | Path,
        output_dir: str | Path,
        mode: str = "translated",
    ) -> str:
        """
        将 PDF 翻译为 Markdown。

        Args:
            input_path: 源 PDF 文件路径
            output_dir: 输出目录
            mode: "translated"=仅译文, "bilingual"=双语对照

        Returns:
            输出 Markdown 文件路径
        """
        input_p = Path(input_path)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        images_dir = output_dir / "images"
        images_dir.mkdir(exist_ok=True)

        if self.progress_callback:
            self.progress_callback("status", "正在提取 PDF 内容...")

        if self.use_marker:
            content = self._extract_with_marker(input_p, images_dir)
        elif self.use_docling:
            content = self._extract_with_docling(input_p, images_dir)
        else:
            content = self._extract_with_pymupdf4llm(input_p, images_dir)

        if self.progress_callback:
            self.progress_callback("status", f"提取完成，共 {len(content)} 个段落，开始翻译...")

        translated = self._translate_content(content)

        output_path = output_dir / f"{input_p.stem}.md"
        self._write_markdown(content, translated, output_path, images_dir, mode)

        if self.progress_callback:
            self.progress_callback("status", "Markdown 生成完成")

        return str(output_path)

    def _extract_with_pymupdf4llm(
        self, input_path: Path, images_dir: Path
    ) -> list[dict]:
        """使用 PyMuPDF4LLM 提取，适合文字版 PDF。"""
        import pymupdf4llm

        md_text = pymupdf4llm.to_markdown(
            str(input_path),
            write_images=True,
            image_path=str(images_dir),
            image_format="png",
        )
        return self._parse_markdown_to_segments(md_text)

    def _extract_with_docling(
        self, input_path: Path, images_dir: Path
    ) -> list[dict]:
        """使用 Docling 提取，适合文字版 PDF，表格和标题识别准确。"""
        from docling.document_converter import DocumentConverter

        converter = DocumentConverter()
        result = converter.convert(str(input_path))
        md_text = result.document.export_to_markdown()

        # 提取图片到 images_dir
        for item, _level in result.document.iterate_items():
            if hasattr(item, 'image') and item.image is not None:
                try:
                    img = item.image
                    if hasattr(img, 'uri') and img.uri:
                        import shutil
                        src = Path(img.uri)
                        if src.exists():
                            shutil.copy(src, images_dir / src.name)
                except Exception:
                    pass

        return self._parse_markdown_to_segments(md_text)

    def _extract_with_marker(
        self, input_path: Path, images_dir: Path
    ) -> list[dict]:
        """使用 Marker 提取，适合扫描件或高精度需求。"""
        from marker.convert import convert_single_pdf
        from marker.models import load_all_models

        models = load_all_models()
        full_text, images, _metadata = convert_single_pdf(
            str(input_path),
            models,
            langs=[self.src_lang.upper()],
        )

        for img_name, img_data in images.items():
            img_path = images_dir / img_name
            img_path.write_bytes(img_data)

        return self._parse_markdown_to_segments(full_text)

    @staticmethod
    def _parse_markdown_to_segments(md_text: str) -> list[dict]:
        """将 Markdown 文本解析为结构化段落列表。"""
        segments: list[dict] = []
        lines = md_text.split("\n")
        current_para: list[str] = []

        def flush_para() -> None:
            if current_para:
                segments.append({
                    "type": "text",
                    "content": "\n".join(current_para),
                })
                current_para.clear()

        for line in lines:
            if line.startswith("#"):
                flush_para()
                level = len(line) - len(line.lstrip("#"))
                segments.append({
                    "type": "heading",
                    "content": line.lstrip("# ").strip(),
                    "level": level,
                })
            elif line.startswith("!["):
                flush_para()
                segments.append({"type": "image", "content": line})
            elif line.startswith("|"):
                flush_para()
                if segments and segments[-1]["type"] == "table":
                    segments[-1]["content"] += "\n" + line
                else:
                    segments.append({"type": "table", "content": line})
            elif line.strip() == "":
                flush_para()
            else:
                current_para.append(line)

        flush_para()
        return segments

    def _translate_content(self, segments: list[dict]) -> list[str]:
        """翻译所有需要翻译的段落。图片引用不翻译，保留原始路径。"""
        translated: list[str] = []
        translatable = [s for s in segments if s["type"] in ("text", "heading", "table")]
        total = len(translatable)
        done = 0

        for seg in segments:
            if seg["type"] == "image":
                translated.append(seg["content"])
            elif seg["type"] in ("text", "heading", "table"):
                result = self.engine.translate(
                    seg["content"],
                    self.src_lang,
                    self.tgt_lang,
                )
                translated.append(result)
                done += 1
                if self.progress_callback:
                    self.progress_callback("progress", done, total)
            else:
                translated.append(seg["content"])

        return translated

    @staticmethod
    def _write_markdown(
        segments: list[dict],
        translated: list[str],
        output_path: Path,
        images_dir: Path,
        mode: str,
    ) -> None:
        """
        写入最终 Markdown 文件。
        mode="translated"：只写译文
        mode="bilingual"：原文和译文交替，原文用引用块标注
        """
        lines: list[str] = []

        for seg, trans in zip(segments, translated):
            if seg["type"] == "image":
                lines.append(seg["content"])
                lines.append("")

            elif seg["type"] == "heading":
                prefix = "#" * seg["level"]
                if mode == "bilingual":
                    lines.append(f"> {prefix} {seg['content']}")
                    lines.append("")
                lines.append(f"{prefix} {trans}")
                lines.append("")

            elif seg["type"] == "table":
                if mode == "bilingual":
                    lines.append("> **原文表格：**")
                    for tline in seg["content"].split("\n"):
                        lines.append(f"> {tline}")
                    lines.append("")
                    lines.append("**译文表格：**")
                lines.append(trans)
                lines.append("")

            else:
                if mode == "bilingual":
                    lines.append(f"> {seg['content']}")
                    lines.append("")
                lines.append(trans)
                lines.append("")

        output_path.write_text("\n".join(lines), encoding="utf-8")

    # ─── Word → Markdown ────────────────────────────────────────

    def word_to_markdown(
        self,
        input_path: str | Path,
        output_dir: str | Path,
        mode: str = "translated",
    ) -> str:
        """
        将 Word 翻译为 Markdown，使用 pandoc 提取。

        Args:
            input_path: 源 .docx 文件路径
            output_dir: 输出目录
            mode: "translated"=仅译文, "bilingual"=双语对照

        Returns:
            输出 Markdown 文件路径
        """
        input_p = Path(input_path)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        images_dir = output_dir / "images"
        images_dir.mkdir(exist_ok=True)

        pandoc_path = self._get_pandoc_path()

        if self.progress_callback:
            self.progress_callback("status", "正在用 pandoc 提取 Word 内容...")

        temp_md = output_dir / f"{input_p.stem}_temp.md"
        result = subprocess.run(
            [
                str(pandoc_path),
                str(input_p),
                "-t", "markdown",
                "--extract-media", str(images_dir),
                "-o", str(temp_md),
            ],
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            raise RuntimeError(f"pandoc 转换失败: {result.stderr}")

        md_text = temp_md.read_text(encoding="utf-8")
        temp_md.unlink()

        segments = self._parse_markdown_to_segments(md_text)

        if self.progress_callback:
            self.progress_callback("status", f"提取完成，共 {len(segments)} 个段落，开始翻译...")

        translated = self._translate_content(segments)

        output_path = output_dir / f"{input_p.stem}.md"
        self._write_markdown(segments, translated, output_path, images_dir, mode)

        if self.progress_callback:
            self.progress_callback("status", "Markdown 生成完成")

        return str(output_path)

    @staticmethod
    def _get_pandoc_path() -> Path:
        """查找 pandoc 可执行文件。"""
        import shutil

        bundled = Path("resources/pandoc/pandoc.exe")
        if bundled.exists():
            return bundled

        system_pandoc = shutil.which("pandoc")
        if system_pandoc:
            return Path(system_pandoc)

        raise FileNotFoundError(
            "未找到 pandoc。请确认 resources/pandoc/pandoc.exe 存在"
            " 或已安装系统 pandoc。"
        )
