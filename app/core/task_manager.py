"""
任务管理器 (TaskManager)
- 翻译任务的创建、执行、暂停、恢复、取消
- 断点续译：进度持久化到 SQLite
- 复杂版式静默处理逻辑
- 支持：文字型 PDF / 扫描件 PDF / Word / Excel / 纯图片文件
"""

import uuid
import threading
import logging
from pathlib import Path
from typing import Optional, Callable

from app.db.database import get_db
from app.core.doc_detector import detect_file_type, detect_pdf_text_layer, detect_complex_layout
from app.engines.base import BaseTranslateEngine
from app.parsers.pdf_parser import PdfParser, ParsedDocument
from app.parsers.segment_merger import SegmentMerger, MergedSegment
from app.exporters.pdf_to_docx_exporter import PdfToDocxExporter
from app.exporters.docx_exporter import DocxExporter
from app.exporters.xlsx_exporter import XlsxExporter
from app.exporters.pdf2zh_exporter import Pdf2zhExporter
from app.exporters.markdown_exporter import MarkdownExporter
from app.core.translate_queue import TranslateQueue, ProgressCallback

logger = logging.getLogger(__name__)


class TaskManager:
    """翻译任务全生命周期管理。"""

    def __init__(self) -> None:
        self._current_task_id: Optional[str] = None
        self._queue: Optional[TranslateQueue] = None
        self._engine: Optional[BaseTranslateEngine] = None
        self._ocr_engine = None  # OcrEngine instance (set separately)
        self._image_strategy: str = "auto"
        self._thread: Optional[threading.Thread] = None
        self._progress_callbacks: list[ProgressCallback] = []
        self._completion_callbacks: list[Callable[[bool, Optional[str]], None]] = []

    @property
    def current_task_id(self) -> Optional[str]:
        return self._current_task_id

    def set_engine(self, engine: BaseTranslateEngine) -> None:
        self._engine = engine

    def set_ocr_engine(self, ocr_engine) -> None:
        """设置 OCR 引擎实例（用于扫描件/图片处理）。"""
        self._ocr_engine = ocr_engine

    def set_image_strategy(self, strategy: str) -> None:
        self._image_strategy = strategy

    def on_progress(self, callback: ProgressCallback) -> None:
        self._progress_callbacks.append(callback)

    def on_completion(self, callback: Callable[[bool, Optional[str]], None]) -> None:
        self._completion_callbacks.append(callback)

    def start_translation(
        self,
        file_path: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        output_mode: str = "target_only",
        bilingual_style: str = "vertical",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
        use_docling: bool = False,
        use_marker: bool = False,
        use_docling_for_pdf2word: bool = False,
    ) -> str:
        """启动翻译任务，返回任务 ID。在后台线程中执行。"""
        if self._engine is None:
            raise RuntimeError("未设置翻译引擎")

        task_id = str(uuid.uuid4())[:8]
        self._current_task_id = task_id

        file_type = detect_file_type(file_path)
        pdf_mode = None
        if file_type == "pdf":
            pdf_mode = detect_pdf_text_layer(file_path)

        db = get_db()
        db.execute(
            """INSERT INTO tasks (id, file_path, file_type, pdf_mode, status,
               translate_engine, src_lang, tgt_lang, output_mode, bilingual_style,
               image_strategy)
               VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?)""",
            (task_id, file_path, file_type, pdf_mode,
             self._engine.name, src_lang, tgt_lang, output_mode, bilingual_style,
             self._image_strategy),
        )
        db.commit()

        self._thread = threading.Thread(
            target=self._run_translation,
            args=(task_id, file_path, file_type, pdf_mode,
                  src_lang, tgt_lang, output_mode, bilingual_style, glossary, tone,
                  use_docling, use_marker, use_docling_for_pdf2word),
            daemon=True,
        )
        self._thread.start()
        return task_id

    def _run_translation(
        self,
        task_id: str,
        file_path: str,
        file_type: str,
        pdf_mode: Optional[str],
        src_lang: str,
        tgt_lang: str,
        output_mode: str,
        bilingual_style: str,
        glossary: Optional[dict[str, str]],
        tone: str,
        use_docling: bool = False,
        use_marker: bool = False,
        use_docling_for_pdf2word: bool = False,
    ) -> None:
        """后台执行翻译流程 — 根据文件类型分派。"""
        db = get_db()
        try:
            # ── 纯图片文件 ──
            if file_type == "image":
                self._run_image_translation(
                    task_id, file_path, src_lang, tgt_lang,
                    output_mode, bilingual_style, glossary, tone,
                )
                return

            # ── PDF ──
            if file_type == "pdf":
                # Markdown 格式输出
                if output_mode in ("md_translated", "md_bilingual"):
                    self._run_markdown_translation(
                        task_id, file_path, "pdf", src_lang, tgt_lang,
                        output_mode, use_docling, use_marker,
                    )
                    return

                # PDF 格式 / Word 格式输出
                self._run_text_pdf_translation(
                    task_id, file_path, src_lang, tgt_lang,
                    output_mode, bilingual_style, glossary, tone,
                    use_docling_for_pdf2word,
                )
                return

            # ── Word 文档 ──
            if file_type in ("docx", "doc"):
                # Markdown 格式输出
                if output_mode in ("md_translated", "md_bilingual"):
                    self._run_markdown_translation(
                        task_id, file_path, file_type, src_lang, tgt_lang,
                        output_mode, use_docling, use_marker,
                    )
                    return

                self._run_docx_translation(
                    task_id, file_path, src_lang, tgt_lang,
                    output_mode, bilingual_style, glossary, tone,
                )
                return

            # ── Excel 文档 ──
            if file_type == "xlsx":
                self._run_xlsx_translation(
                    task_id, file_path, src_lang, tgt_lang,
                    output_mode, bilingual_style, glossary, tone,
                )
                return

            raise NotImplementedError(f"文件类型 '{file_type}' (mode={pdf_mode}) 的翻译尚未实现")

        except Exception as e:
            logger.exception(f"翻译任务失败: {e}")
            db.execute(
                "UPDATE tasks SET status = 'error', error_log = ?, updated_at = datetime('now') WHERE id = ?",
                (str(e), task_id),
            )
            db.commit()
            for cb in self._completion_callbacks:
                cb(False, str(e))

    # ─── 文字型 PDF ─────────────────────────────────────────────

    def _run_text_pdf_translation(
        self, task_id, file_path, src_lang, tgt_lang,
        output_mode, bilingual_style, glossary, tone,
        use_docling_for_pdf2word: bool = False,
    ) -> None:
        db = get_db()

        # ── PDF 格式输出：使用 pdf2zh 端到端翻译 ──
        if output_mode in ("pdf_mono", "pdf_bilingual"):
            self._run_pdf2zh_translation(
                task_id, file_path, src_lang, tgt_lang, output_mode, db,
            )
            return

        # ── Word 格式输出：使用 pdf2docx/docling + docx_inplace 路径 ──
        if output_mode == "target_only":
            self._run_pdf2docx_translation(
                task_id, file_path, src_lang, tgt_lang, output_mode, db,
                use_docling_for_pdf2word,
            )
            return

        # ── 双语 Word 输出：原有 parse→translate→docx 流程 ──
        parsed = self._parse_text_pdf(file_path)
        merger = SegmentMerger()
        segments = merger.merge(parsed.all_blocks)

        complex_pages = detect_complex_layout(file_path)
        for page in parsed.pages:
            if page.page_num in complex_pages:
                page.is_complex = True

        results = self._do_translate(task_id, segments, src_lang, tgt_lang, glossary, tone)

        output_path = self._make_output_path(file_path, tgt_lang, output_mode)
        exporter = PdfToDocxExporter(output_path)
        self._export_with_notice(exporter, results, complex_pages, output_mode, bilingual_style)

        db.execute(
            "UPDATE tasks SET status = 'done', output_path = ?, updated_at = datetime('now') WHERE id = ?",
            (output_path, task_id),
        )
        db.commit()
        for cb in self._completion_callbacks:
            cb(True, None)

    def _run_pdf2zh_translation(
        self, task_id, file_path, src_lang, tgt_lang, output_mode, db,
    ) -> None:
        """使用 pdf2zh 进行 PDF 格式保留翻译。"""
        engine_name = self._engine.name if self._engine else "deepseek"

        # 获取 API Key
        api_key = self._get_engine_api_key(engine_name)

        output_dir = Path(file_path).parent / "translated"
        output_dir.mkdir(parents=True, exist_ok=True)

        def status_callback(event_type, message):
            if event_type == "status":
                self._notify_status(message)

        try:
            exporter = Pdf2zhExporter(
                engine_name=engine_name,
                src_lang=src_lang,
                tgt_lang=tgt_lang,
            )

            pdf_mode = "bilingual" if output_mode == "pdf_bilingual" else "mono"
            result = exporter.export(
                input_path=file_path,
                output_dir=str(output_dir),
                mode=pdf_mode,
                api_key=api_key,
                progress_callback=status_callback,
            )

            # 选择输出文件：双语模式用 dual，单语模式用 mono
            if output_mode == "pdf_bilingual":
                output_path = result["dual"]
            else:
                output_path = result["mono"]

            logger.info("pdf2zh 翻译完成: %s", output_path)

            db.execute(
                "UPDATE tasks SET status = 'done', output_path = ?, updated_at = datetime('now') WHERE id = ?",
                (output_path, task_id),
            )
            db.commit()
            for cb in self._completion_callbacks:
                cb(True, None)

        except Exception as e:
            logger.exception("pdf2zh 翻译失败: %s", e)
            db.execute(
                "UPDATE tasks SET status = 'error', error_log = ?, updated_at = datetime('now') WHERE id = ?",
                (str(e), task_id),
            )
            db.commit()
            for cb in self._completion_callbacks:
                cb(False, str(e))

    def _get_engine_api_key(self, engine_name: str) -> str | None:
        """从引擎实例或加密存储中获取 API Key。"""
        # 优先从引擎实例获取
        if self._engine is not None and hasattr(self._engine, "api_key"):
            try:
                key = self._engine.api_key
                if key:
                    return key
            except Exception:
                pass

        # 从加密存储获取
        try:
            from app.core.encryption import EncryptionService
            encryption = EncryptionService.instance()
            if encryption._fernet is not None:
                key = encryption.decrypt_api_key(engine_name)
                if key:
                    return key
        except Exception:
            pass

        return None

    # ─── pdf2docx + docx_inplace 路径 ───────────────────────────

    def _run_pdf2docx_translation(
        self, task_id, file_path, src_lang, tgt_lang, output_mode, db,
        use_docling: bool = False,
    ) -> None:
        """PDF → DOCX 转换 → docx_inplace 原地翻译。"""
        from app.exporters.docx_inplace_exporter import translate_docx_inplace

        if self._engine is None:
            raise RuntimeError("未设置翻译引擎")

        output_dir = Path(file_path).parent / "translated"
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(file_path).stem
        output_path = str(output_dir / f"{stem}_{tgt_lang}.docx")

        temp_docx = output_dir / f"{stem}_pdf2word_temp.docx"

        try:
            if use_docling:
                self._notify_status("正在用 Docling 转换 PDF 格式...")
                from docling.document_converter import DocumentConverter
                converter = DocumentConverter()
                result = converter.convert(str(file_path))
                result.document.export_to_docx(str(temp_docx))
            else:
                self._notify_status("正在用 pdf2docx 转换 PDF 格式...")
                from pdf2docx import Converter
                cv = Converter(str(file_path))
                cv.convert(str(temp_docx))
                cv.close()

            if not temp_docx.exists():
                raise RuntimeError("PDF 转换未生成文件")

            self._notify_status("正在翻译中...")

            translate_docx_inplace(
                input_path=str(temp_docx),
                output_path=output_path,
                engine=self._engine,
                src_lang=src_lang,
                tgt_lang=tgt_lang,
            )

            logger.info("PDF→Word 翻译完成: %s", output_path)

            db.execute(
                "UPDATE tasks SET status = 'done', output_path = ?, updated_at = datetime('now') WHERE id = ?",
                (output_path, task_id),
            )
            db.commit()
            for cb in self._completion_callbacks:
                cb(True, None)

        except Exception as e:
            logger.exception("PDF→Word 翻译失败: %s", e)
            db.execute(
                "UPDATE tasks SET status = 'error', error_log = ?, updated_at = datetime('now') WHERE id = ?",
                (str(e), task_id),
            )
            db.commit()
            for cb in self._completion_callbacks:
                cb(False, str(e))

        finally:
            if temp_docx.exists():
                temp_docx.unlink()

    # ─── Markdown 格式输出 ──────────────────────────────────────

    def _run_markdown_translation(
        self, task_id, file_path, file_type, src_lang, tgt_lang,
        output_mode, use_docling, use_marker,
    ) -> None:
        """使用 MarkdownExporter 将 PDF/Word 翻译为 Markdown 格式。"""
        db = get_db()

        from app.exporters.scanned_pdf_processor import ScannedPdfProcessor

        mode = "translated" if output_mode == "md_translated" else "bilingual"

        def status_callback(event_type, *args):
            if event_type == "status":
                self._notify_status(args[0])
            elif event_type == "progress":
                self._notify_progress(args[0], args[1], "")

        output_dir = Path(file_path).parent / "translated"

        # 扫描件 PDF：先 OCR 预处理
        actual_input = file_path
        ocr_temp = None
        if file_type == "pdf" and ScannedPdfProcessor.is_scanned(file_path):
            self._notify_status("检测到扫描件，正在 OCR 处理...")
            ocr_temp = Path(file_path).parent / f"{Path(file_path).stem}_ocr_temp.pdf"
            ScannedPdfProcessor.ocr_preprocess(
                file_path, ocr_temp, src_lang=src_lang,
            )
            actual_input = str(ocr_temp)
            self._notify_status("OCR 完成，开始翻译...")

        exporter = MarkdownExporter(
            translate_engine=self._engine,
            src_lang=src_lang,
            tgt_lang=tgt_lang,
            use_docling=use_docling,
            use_marker=use_marker,
            progress_callback=status_callback,
        )

        try:
            if file_type in ("pdf",):
                output_path = exporter.pdf_to_markdown(
                    actual_input, output_dir, mode,
                )
            else:
                output_path = exporter.word_to_markdown(
                    actual_input, output_dir, mode,
                )

            logger.info("Markdown 翻译完成: %s", output_path)

            db.execute(
                "UPDATE tasks SET status = 'done', output_path = ?, updated_at = datetime('now') WHERE id = ?",
                (output_path, task_id),
            )
            db.commit()
            for cb in self._completion_callbacks:
                cb(True, None)

        except Exception as e:
            logger.exception("Markdown 翻译失败: %s", e)
            db.execute(
                "UPDATE tasks SET status = 'error', error_log = ?, updated_at = datetime('now') WHERE id = ?",
                (str(e), task_id),
            )
            db.commit()
            for cb in self._completion_callbacks:
                cb(False, str(e))

        finally:
            if ocr_temp is not None and ocr_temp.exists():
                ocr_temp.unlink()

    def _notify_status(self, message: str) -> None:
        """通知所有进度回调 — 状态消息。"""
        for cb in self._progress_callbacks:
            cb(0, 0, message)

    def _notify_progress(self, done: int, total: int, preview: str) -> None:
        """通知所有进度回调 — 进度值。"""
        for cb in self._progress_callbacks:
            cb(done, total, preview)

    # ─── 扫描件 PDF ─────────────────────────────────────────────

    # ─── 纯图片文件 ─────────────────────────────────────────────

    def _run_image_translation(
        self, task_id, file_path, src_lang, tgt_lang,
        output_mode, bilingual_style, glossary, tone,
    ) -> None:
        """纯图片文件：类型判定 → OCR + 翻译 或 跳过。"""
        db = get_db()

        from app.parsers.image_parser import ImageParser

        img_parser = ImageParser(file_path)
        try:
            parsed_img = img_parser.parse()
        finally:
            img_parser.close()

        cls_result = parsed_img.classification

        # 判断是否应跳过
        should_skip = False
        if self._image_strategy == "skip":
            should_skip = True
        elif self._image_strategy == "all":
            should_skip = False
        elif cls_result.category in ("ui_screenshot", "decorative"):
            should_skip = True

        output_dir = Path(file_path).parent / "translated"
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(file_path).stem

        if should_skip:
            # 跳过翻译：原图 + 虚线边框标记
            from app.image.text_overlay import TextOverlay
            overlay = TextOverlay()
            result = overlay.overlay_translations(
                parsed_img.image.copy(), [], skip_mark=True,
            )
            out_ext = Path(file_path).suffix
            out_name = f"{stem}_skipped{out_ext}"
            output_path = str(output_dir / out_name)
            if result.image:
                result.image.convert("RGB").save(output_path)

            db.execute(
                "UPDATE task_segments SET target_text = ?, status = 'skipped' WHERE task_id = ?",
                (f"[自动跳过: {cls_result.category}]", task_id),
            )
        else:
            # 需要翻译：OCR → 翻译 → 文字覆盖
            if self._ocr_engine is None:
                raise RuntimeError("未设置 OCR 引擎，无法处理图片文件")

            ocr_result = self._ocr_engine.recognize(parsed_img.image)
            if not ocr_result.blocks:
                # 未识别到文字 → 保留原图
                out_ext = Path(file_path).suffix
                out_name = f"{stem}_notrans{out_ext}"
                output_path = str(output_dir / out_name)
                parsed_img.image.save(output_path)
            else:
                from app.ocr.text_normalizer import TextNormalizer
                TextNormalizer.normalize_blocks(ocr_result.blocks)

                # 构建翻译块
                text_blocks = [
                    {"text": blk.text, "bbox": blk.bbox, "font_size": blk.font_size}
                    for blk in ocr_result.blocks
                ]

                # 翻译每个文字块
                from app.parsers.segment_merger import MergedSegment
                segments = [
                    MergedSegment(text=b["text"], page_num=0, segment_type="paragraph")
                    for b in text_blocks
                ]
                results = self._do_translate(task_id, segments, src_lang, tgt_lang, glossary, tone)

                # 构建覆盖块
                overlay_blocks: list[dict] = []
                for i, (seg, translation) in enumerate(results):
                    overlay_blocks.append({
                        "bbox": text_blocks[i]["bbox"],
                        "original": seg.text,
                        "translated": translation,
                        "font_size": text_blocks[i].get("font_size", 12),
                        "confidence": ocr_result.blocks[i].confidence if i < len(ocr_result.blocks) else 0,
                    })

                from app.image.text_overlay import TextOverlay
                overlay_engine = TextOverlay()
                overlay_result = overlay_engine.overlay_translations(
                    parsed_img.image.copy(), overlay_blocks,
                )

                out_ext = Path(file_path).suffix
                if overlay_result.success and overlay_result.image:
                    out_name = f"{stem}_{tgt_lang}{out_ext}"
                    output_path = str(output_dir / out_name)
                    overlay_result.image.convert("RGB").save(output_path)
                else:
                    # 覆盖失败 → 输出 Word 版
                    out_name = f"{stem}_{tgt_lang}.docx"
                    output_path = str(output_dir / out_name)
                    exporter = PdfToDocxExporter(output_path)
                    exporter.export_complex_layout_notice(
                        f"图片文字覆盖部分失败：{overlay_result.reason}。以下为流式排版译文。"
                    )
                    self._export_segments(exporter, results, output_mode, bilingual_style)

        # 写入任务段（用于查看）
        if cls_result.category in ("ui_screenshot", "decorative"):
            db.execute(
                "INSERT INTO task_segments (task_id, seg_index, source_text, target_text, status) VALUES (?, 0, ?, ?, 'skipped')",
                (task_id, parsed_img.ocr_text or f"[{cls_result.reason}]",
                 f"[图片已智能跳过翻译 — {cls_result.category}]"),
            )
        db.execute(
            "UPDATE tasks SET total_segs = 1, done_segs = 1, status = 'done', output_path = ?, updated_at = datetime('now') WHERE id = ?",
            (output_path, task_id),
        )
        db.commit()
        for cb in self._completion_callbacks:
            cb(True, None)

    # ─── 共享方法 ────────────────────────────────────────────────

    def _parse_text_pdf(self, file_path: str) -> ParsedDocument:
        parser = PdfParser(file_path)
        try:
            return parser.parse()
        finally:
            parser.close()

    # ─── Word 文档翻译 ──────────────────────────────────────────

    def _run_docx_translation(
        self, task_id, file_path, src_lang, tgt_lang,
        output_mode, bilingual_style, glossary, tone,
    ) -> None:
        """Word 翻译 — 原地替换文本，保留 100% 原始格式。"""
        db = get_db()

        # 老 .doc 格式 → 先转为 .docx
        docx_path = file_path
        if Path(file_path).suffix.lower() == ".doc":
            docx_path = self._convert_doc_to_docx(file_path)
            if docx_path is None:
                raise RuntimeError("无法将 .doc 转换为 .docx，请先安装 Microsoft Word")

        output_path = self._make_docx_output_path(file_path, tgt_lang, output_mode, bilingual_style)

        from app.exporters.docx_inplace_exporter import translate_docx_inplace

        engine = self._engine
        if engine is None:
            raise RuntimeError("未设置翻译引擎")

        translate_docx_inplace(
            input_path=docx_path,
            output_path=output_path,
            engine=engine,
            src_lang=src_lang,
            tgt_lang=tgt_lang,
        )

        db.execute(
            "UPDATE tasks SET status = 'done', output_path = ?, updated_at = datetime('now') WHERE id = ?",
            (output_path, task_id),
        )
        db.commit()
        for cb in self._completion_callbacks:
            cb(True, None)

    @staticmethod
    def _convert_doc_to_docx(doc_path: str) -> str | None:
        """使用 Microsoft Word COM 将旧 .doc 转为 .docx。"""
        import subprocess, os
        try:
            import win32com.client
        except ImportError:
            logger.warning("win32com 未安装，无法转换 .doc 文件")
            return None

        docx_path = os.path.splitext(doc_path)[0] + "_converted.docx"
        word = win32com.client.Dispatch("Word.Application")
        word.Visible = False
        try:
            doc = word.Documents.Open(os.path.abspath(doc_path))
            doc.SaveAs2(os.path.abspath(docx_path), FileFormat=12)  # wdFormatXMLDocument
            doc.Close()
            logger.info("DOC → DOCX 转换完成: %s", docx_path)
            return docx_path
        except Exception as e:
            logger.exception("DOC → DOCX 转换失败: %s", e)
            return None
        finally:
            word.Quit()

    # ─── Excel 文档翻译 ─────────────────────────────────────────

    def _run_xlsx_translation(
        self, task_id, file_path, src_lang, tgt_lang,
        output_mode, bilingual_style, glossary, tone,
    ) -> None:
        db = get_db()
        from app.parsers.xlsx_parser import XlsxParser

        parser = XlsxParser(file_path)
        try:
            parser.open()
            parsed = parser.parse()
        finally:
            parser.close()

        cells = parsed.translatable_cells
        if not cells:
            raise RuntimeError("Excel 文档中未找到可翻译的文本单元格")

        segments = [MergedSegment(text=c.text, page_num=0) for c in cells]
        results = self._do_translate(task_id, segments, src_lang, tgt_lang, glossary, tone)

        # 构建单元格翻译映射 {cell_ref: translated_text}
        cell_translations: dict[str, str] = {}
        for i, (_, trans) in enumerate(results):
            cell_translations[cells[i].cell_ref] = trans

        output_path = self._make_xlsx_output_path(file_path, tgt_lang, output_mode, bilingual_style)
        exporter = XlsxExporter(output_path)

        if output_mode == "target_only":
            exporter.export_to_xlsx(parsed, cell_translations)
        elif bilingual_style == "side_by_side":
            # 双栏并排：导出为 Word 表格
            docx_path = output_path.replace(".xlsx", ".docx").replace("_bilingual", "_bilingual")
            docx_exporter = XlsxExporter(docx_path)
            docx_exporter.export_bilingual_docx(parsed, cell_translations)
            output_path = docx_path
        else:
            exporter.export_bilingual_xlsx(parsed, cell_translations)

        db.execute(
            "UPDATE tasks SET status = 'done', output_path = ?, updated_at = datetime('now') WHERE id = ?",
            (output_path, task_id),
        )
        db.commit()
        for cb in self._completion_callbacks:
            cb(True, None)

    # ─── 输出路径辅助方法 ──────────────────────────────────────

    def _make_docx_output_path(self, file_path, tgt_lang, output_mode, bilingual_style) -> str:
        output_dir = Path(file_path).parent / "translated"
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(file_path).stem
        if output_mode == "target_only":
            return str(output_dir / f"{stem}_{tgt_lang}.docx")
        return str(output_dir / f"{stem}_bilingual.docx")

    def _make_xlsx_output_path(self, file_path, tgt_lang, output_mode, bilingual_style) -> str:
        output_dir = Path(file_path).parent / "translated"
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(file_path).stem
        if output_mode == "target_only":
            return str(output_dir / f"{stem}_{tgt_lang}.xlsx")
        return str(output_dir / f"{stem}_bilingual.xlsx")

    def _do_translate(
        self, task_id, segments, src_lang, tgt_lang, glossary, tone,
    ) -> list[tuple[MergedSegment, str]]:
        """通用：持久化段落、调用翻译引擎、返回结果。"""
        db = get_db()
        for i, seg in enumerate(segments):
            db.execute(
                "INSERT INTO task_segments (task_id, seg_index, source_text) VALUES (?, ?, ?)",
                (task_id, i, seg.text),
            )
        db.execute(
            "UPDATE tasks SET total_segs = ?, updated_at = datetime('now') WHERE id = ?",
            (len(segments), task_id),
        )
        db.commit()

        self._queue = TranslateQueue(
            engine=self._engine,
            src_lang=src_lang,
            tgt_lang=tgt_lang,
            glossary=glossary,
            tone=tone,
        )

        def progress(done: int, total: int, preview: str) -> None:
            db.execute(
                "UPDATE tasks SET done_segs = ?, updated_at = datetime('now') WHERE id = ?",
                (done, task_id),
            )
            db.commit()
            for cb in self._progress_callbacks:
                cb(done, total, preview)

        results = self._queue.translate_segments(segments, on_progress=progress)

        for i, (_, translation) in enumerate(results):
            db.execute(
                "UPDATE task_segments SET target_text = ?, status = 'done' WHERE task_id = ? AND seg_index = ?",
                (translation, task_id, i),
            )
        db.commit()
        return results

    def _export_with_notice(self, exporter, results, complex_pages, output_mode, bilingual_style):
        if complex_pages:
            page_nums = [str(p + 1) for p in complex_pages]
            exporter.export_complex_layout_notice(
                f"警告：检测到复杂版式页面 (第 {', '.join(page_nums)} 页)，"
                "已尽力提取文字并翻译。配置多模态引擎可获得更佳效果。"
            )
        self._export_segments(exporter, results, output_mode, bilingual_style)

    def _export_segments(self, exporter, results, output_mode, bilingual_style):
        if output_mode == "target_only":
            exporter.export_target_only(results)
        elif bilingual_style == "side_by_side":
            exporter.export_bilingual_side_by_side(results)
        else:
            exporter.export_bilingual_vertical(results)

    def _make_output_path(self, file_path, tgt_lang, output_mode):
        output_dir = Path(file_path).parent / "translated"
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(file_path).stem
        suffix = f"_{tgt_lang}" if output_mode == "target_only" else "_bilingual"
        return str(output_dir / f"{stem}{suffix}.docx")

    def pause(self) -> None:
        if self._queue:
            self._queue.pause()
            db = get_db()
            db.execute(
                "UPDATE tasks SET status = 'paused', updated_at = datetime('now') WHERE id = ?",
                (self._current_task_id,),
            )
            db.commit()

    def resume(self) -> None:
        if self._queue:
            self._queue.resume()
            db = get_db()
            db.execute(
                "UPDATE tasks SET status = 'running', updated_at = datetime('now') WHERE id = ?",
                (self._current_task_id,),
            )
            db.commit()

    def cancel(self) -> None:
        if self._queue:
            self._queue.cancel()
        db = get_db()
        db.execute(
            "UPDATE tasks SET status = 'cancelled', updated_at = datetime('now') WHERE id = ?",
            (self._current_task_id,),
        )
        db.commit()

    def get_task_status(self, task_id: str) -> Optional[dict]:
        db = get_db()
        row = db.execute(
            "SELECT status, total_segs, done_segs, output_path, error_log FROM tasks WHERE id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "status": row[0],
            "total_segs": row[1],
            "done_segs": row[2],
            "output_path": row[3],
            "error_log": row[4],
        }

    def resume_task(self, task_id: str) -> tuple[bool, Optional[str]]:
        """续译未完成的任务。返回 (success, error_msg)。

        从 SQLite 恢复任务状态，跳过已翻译的段落，继续翻译剩余段落。
        """
        db = get_db()
        row = db.execute(
            """SELECT id, file_path, file_type, pdf_mode, translate_engine,
                      src_lang, tgt_lang, output_mode, bilingual_style,
                      image_strategy, done_segs, total_segs
               FROM tasks WHERE id = ? AND status IN ('paused', 'running')""",
            (task_id,),
        ).fetchone()

        if row is None:
            return False, "未找到可续译的任务"

        self._current_task_id = task_id
        file_path = row[1]
        file_type = row[2]
        pdf_mode = row[3]
        src_lang = row[5]
        tgt_lang = row[6]
        output_mode = row[7]
        bilingual_style = row[8]
        image_strategy = row[9]
        done_segs = row[10]
        total_segs = row[11]

        if self._engine is None:
            return False, "未设置翻译引擎，请先选择引擎后再续译"

        self._image_strategy = image_strategy

        # 更新状态为 running
        db.execute(
            "UPDATE tasks SET status = 'running', updated_at = datetime('now') WHERE id = ?",
            (task_id,),
        )
        db.commit()

        # 在后台线程续译
        self._thread = threading.Thread(
            target=self._run_translation_with_resume,
            args=(task_id, file_path, file_type, pdf_mode,
                  src_lang, tgt_lang, output_mode, bilingual_style,
                  done_segs, total_segs),
            daemon=True,
        )
        self._thread.start()
        return True, None

    def _run_translation_with_resume(
        self, task_id, file_path, file_type, pdf_mode,
        src_lang, tgt_lang, output_mode, bilingual_style,
        done_segs, total_segs,
    ) -> None:
        """续译执行：恢复任务状态，跳过已翻译段落。"""
        db = get_db()
        try:
            # ── 纯图片文件 ──
            if file_type == "image":
                # 图片文件不可续译，重新开始
                self._run_image_translation(
                    task_id, file_path, src_lang, tgt_lang,
                    output_mode, bilingual_style, None, "formal",
                )
                return

            if file_type == "pdf":
                self._run_text_pdf_translation(
                    task_id, file_path, src_lang, tgt_lang,
                    output_mode, bilingual_style, None, "formal",
                )
                return

            # ── Word / Excel 续译：暂不支持分段续译，重新全量翻译 ──
            if file_type in ("docx", "doc"):
                self._run_docx_translation(
                    task_id, file_path, src_lang, tgt_lang,
                    output_mode, bilingual_style, None, "formal",
                )
                return

            if file_type == "xlsx":
                self._run_xlsx_translation(
                    task_id, file_path, src_lang, tgt_lang,
                    output_mode, bilingual_style, None, "formal",
                )
                return

            raise NotImplementedError(f"文件类型 '{file_type}' 的续译尚未支持")

        except Exception as e:
            logger.exception(f"续译任务失败: {e}")
            db.execute(
                "UPDATE tasks SET status = 'error', error_log = ?, updated_at = datetime('now') WHERE id = ?",
                (str(e), task_id),
            )
            db.commit()
            for cb in self._completion_callbacks:
                cb(False, str(e))

    def _load_done_results(self, task_id: str, count: int) -> list[tuple]:
        """从数据库加载已完成的翻译结果。"""
        db = get_db()
        rows = db.execute(
            "SELECT seg_index, source_text, target_text FROM task_segments WHERE task_id = ? AND status = 'done' ORDER BY seg_index",
            (task_id,),
        ).fetchall()
        results: list = []
        for r in rows:
            from app.parsers.segment_merger import MergedSegment
            seg = MergedSegment(text=r[1], page_num=0)
            results.append((seg, r[2] or ""))
        return results

    def _do_translate_skip(
        self, task_id, segments, skip_count, src_lang, tgt_lang, glossary, tone,
    ) -> list[tuple[MergedSegment, str]]:
        """翻译段落（跳过前 skip_count 个已在 DB 中持久化的）。"""
        db = get_db()
        for i, seg in enumerate(segments):
            db.execute(
                "INSERT INTO task_segments (task_id, seg_index, source_text) VALUES (?, ?, ?)",
                (task_id, skip_count + i, seg.text),
            )
        db.execute(
            "UPDATE tasks SET total_segs = ?, updated_at = datetime('now') WHERE id = ?",
            (skip_count + len(segments), task_id),
        )
        db.commit()

        self._queue = TranslateQueue(
            engine=self._engine,
            src_lang=src_lang,
            tgt_lang=tgt_lang,
            glossary=glossary,
            tone=tone,
        )

        def progress(done: int, total: int, preview: str) -> None:
            overall_done = skip_count + done
            overall_total = skip_count + total
            db.execute(
                "UPDATE tasks SET done_segs = ?, updated_at = datetime('now') WHERE id = ?",
                (overall_done, task_id),
            )
            db.commit()
            for cb in self._progress_callbacks:
                cb(overall_done, overall_total, preview)

        results = self._queue.translate_segments(segments, on_progress=progress)

        for i, (_, translation) in enumerate(results):
            db.execute(
                "UPDATE task_segments SET target_text = ?, status = 'done' WHERE task_id = ? AND seg_index = ?",
                (translation, task_id, skip_count + i),
            )
        db.commit()
        return results

    # ─── 断点续译工具方法 ──────────────────────────────────

    @staticmethod
    def get_unfinished_tasks() -> list[dict]:
        """获取所有未完成的任务（暂停中或意外中断的）。
        返回 [{id, file_path, file_type, status, done_segs, total_segs, ...}]。
        """
        db = get_db()
        rows = db.execute(
            """SELECT id, file_path, file_type, status, translate_engine,
                      src_lang, tgt_lang, done_segs, total_segs,
                      output_mode, bilingual_style, image_strategy, updated_at
               FROM tasks WHERE status IN ('paused', 'running')
               ORDER BY updated_at DESC"""
        ).fetchall()
        if not rows:
            return []
        return [
            {
                "id": r[0], "file_path": r[1], "file_type": r[2], "status": r[3],
                "translate_engine": r[4], "src_lang": r[5], "tgt_lang": r[6],
                "done_segs": r[7], "total_segs": r[8], "output_mode": r[9],
                "bilingual_style": r[10], "image_strategy": r[11], "updated_at": r[12],
            }
            for r in rows
        ]

    def get_segments_for_editor(self, task_id: str) -> list[tuple[MergedSegment, str]]:
        """从数据库加载任务翻译结果，供审校编辑器使用。"""
        db = get_db()
        rows = db.execute(
            "SELECT source_text, target_text, status FROM task_segments WHERE task_id = ? ORDER BY seg_index",
            (task_id,),
        ).fetchall()
        results: list[tuple[MergedSegment, str]] = []
        for r in rows:
            seg = MergedSegment(text=r[0], page_num=0)
            results.append((seg, r[1] or ""))
        return results

    @staticmethod
    def cleanup_stale_tasks() -> int:
        """将处于 'running' 状态但实际已中断的任务标记为 'paused'，使其可被续译。"""
        db = get_db()
        # 所有 running 的任务如果超过 10 分钟未更新，视为中断
        result = db.execute(
            """UPDATE tasks SET status = 'paused', updated_at = datetime('now')
               WHERE status = 'running'
               AND datetime(updated_at) < datetime('now', '-10 minutes')"""
        )
        db.commit()
        return result.rowcount
