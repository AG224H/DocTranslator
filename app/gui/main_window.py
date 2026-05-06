"""
主窗口 (MainWindow)
- 文件拖拽/选择区域
- 翻译方向、引擎、OCR 引擎、图片策略、输出格式、版式模式选择
- 进度条与实时状态面板
- 快速预览入口
"""

import os
import sys
from pathlib import Path
from typing import Optional

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QComboBox, QPushButton, QProgressBar, QFileDialog, QFrame,
    QRadioButton, QButtonGroup, QTextEdit, QSplitter, QMessageBox,
    QGroupBox, QGridLayout, QLineEdit,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QFont, QIcon

from app.core.task_manager import TaskManager
from app.core.encryption import EncryptionService
from app.core.doc_detector import detect_file_type, detect_pdf_text_layer
from app.db.database import get_db, DATA_DIR


LANG_OPTIONS = {
    "en": "英文 (English)",
    "zh": "中文 (Chinese)",
    "de": "德文 (Deutsch)",
    "ja": "日文 (Japanese)",
    "fr": "法文 (Français)",
    "ko": "韩文 (한국어)",
}

ENGINE_OPTIONS = {
    "deepseek": "DeepSeek API",
    "deepl": "DeepL API",
    "qwen": "通义千问 API",
    "glm": "智谱 GLM API",
    "minimax": "MiniMax API",
    "llama_cpp": "本地 llama.cpp",
    "ollama": "Ollama (本地)",
}

OUTPUT_MODE_OPTIONS = {
    "target_only": "仅译文",
    "bilingual": "双语对照",
}

BILINGUAL_STYLE_OPTIONS = {
    "vertical": "上下排列",
    "side_by_side": "双栏并排",
}


class DropFrame(QFrame):
    """文件拖放区域。"""
    file_dropped = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumHeight(160)
        self.setFrameStyle(QFrame.Shape.Box | QFrame.Shadow.Sunken)
        self.setStyleSheet("""
            QFrame {
                background-color: #f8f9fa;
                border: 2px dashed #ccc;
                border-radius: 8px;
            }
            QFrame:hover {
                border-color: #4a90d9;
                background-color: #eef4fb;
            }
        """)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_label = QLabel("📄")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setStyleSheet("font-size: 36px; border: none;")
        layout.addWidget(icon_label)

        hint = QLabel("拖拽文件到此处，或点击选择文件\n支持 PDF / Word / Excel / 图片")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: #666; font-size: 13px; border: none;")
        layout.addWidget(hint)

        self._file_path: Optional[str] = None

    def mousePressEvent(self, event) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择文件", "",
            "文档文件 (*.pdf *.doc *.docx *.xlsx *.jpg *.jpeg *.png *.tiff *.tif *.bmp);;所有文件 (*)"
        )
        if file_path:
            self.set_file(file_path)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setStyleSheet(self.styleSheet().replace("#ccc", "#4a90d9"))

    def dragLeaveEvent(self, event) -> None:
        self.setStyleSheet(self.styleSheet().replace("#4a90d9", "#ccc"))

    def dropEvent(self, event: QDropEvent) -> None:
        self.setStyleSheet(self.styleSheet().replace("#4a90d9", "#ccc"))
        urls = event.mimeData().urls()
        if urls:
            file_path = urls[0].toLocalFile()
            self.set_file(file_path)

    def set_file(self, file_path: str) -> None:
        self._file_path = file_path
        self.file_dropped.emit(file_path)
        # Update display
        name = Path(file_path).name
        for i in range(self.layout().count()):
            w = self.layout().itemAt(i).widget()
            if isinstance(w, QLabel):
                w.setText(f"已选择: {name}")
                break


class MainWindow(QMainWindow):
    """DocTranslator 主窗口。"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DocTranslator v2.5")
        self.setMinimumSize(800, 650)
        self.setAcceptDrops(True)

        self._task_manager = TaskManager()
        self._file_path: Optional[str] = None
        self._file_type: Optional[str] = None
        self._last_task_id: Optional[str] = None
        self._encryption = EncryptionService.instance()

        # 初始化加密与数据库
        db = get_db()
        self._encryption.initialize(db)

        self._setup_ui()
        self._connect_signals()
        self._check_unfinished_tasks()
        self._check_first_run()

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(24, 16, 24, 16)
        main_layout.setSpacing(12)

        # 标题栏
        title_layout = QHBoxLayout()
        title = QLabel("DocTranslator v2.5")
        title_font = QFont()
        title_font.setPointSize(16)
        title_font.setBold(True)
        title.setFont(title_font)
        title_layout.addWidget(title)
        title_layout.addStretch()

        self._preview_btn = QPushButton("快速预览")
        self._preview_btn.setEnabled(False)
        title_layout.addWidget(self._preview_btn)

        models_btn = QPushButton("模型管理")
        models_btn.clicked.connect(self._open_model_manager)
        title_layout.addWidget(models_btn)

        settings_btn = QPushButton("设置")
        settings_btn.clicked.connect(self._open_settings)
        title_layout.addWidget(settings_btn)

        glossary_btn = QPushButton("术语表")
        glossary_btn.clicked.connect(self._open_glossary)
        title_layout.addWidget(glossary_btn)

        history_btn = QPushButton("历史")
        history_btn.clicked.connect(self._open_history)
        title_layout.addWidget(history_btn)

        main_layout.addLayout(title_layout)

        # 拖放区域
        self._drop_frame = DropFrame()
        main_layout.addWidget(self._drop_frame)

        # 文件信息标签
        self._file_info = QLabel("")
        self._file_info.setStyleSheet("color: #888; font-size: 12px;")
        main_layout.addWidget(self._file_info)

        # 设置面板
        settings_group = QGroupBox("翻译设置")
        grid = QGridLayout(settings_group)
        grid.setSpacing(10)

        # 翻译方向
        grid.addWidget(QLabel("翻译方向:"), 0, 0)
        dir_layout = QHBoxLayout()
        self._src_lang = QComboBox()
        for code, name in LANG_OPTIONS.items():
            self._src_lang.addItem(name, code)
        self._src_lang.setCurrentIndex(0)  # en
        dir_layout.addWidget(self._src_lang)
        dir_layout.addWidget(QLabel("→"))
        self._tgt_lang = QComboBox()
        for code, name in LANG_OPTIONS.items():
            self._tgt_lang.addItem(name, code)
        self._tgt_lang.setCurrentIndex(1)  # zh
        dir_layout.addWidget(self._tgt_lang)
        grid.addLayout(dir_layout, 0, 1)

        # 翻译引擎
        grid.addWidget(QLabel("翻译引擎:"), 1, 0)
        self._engine_combo = QComboBox()
        for code, name in ENGINE_OPTIONS.items():
            self._engine_combo.addItem(name, code)
        self._apply_engine_availability()
        grid.addWidget(self._engine_combo, 1, 1)

        # OCR 引擎
        grid.addWidget(QLabel("OCR 引擎:"), 2, 0)
        self._ocr_combo = QComboBox()
        self._ocr_combo.addItem("PaddleOCR（本地）", "paddle")
        self._ocr_combo.addItem("GLM OCR（本地）", "glm_local")
        self._ocr_combo.addItem("百度 OCR API", "baidu")
        self._ocr_combo.addItem("腾讯 OCR API", "tencent")
        self._ocr_combo.addItem("GLM OCR API（智谱云端）", "glm_api")
        self._apply_ocr_availability()
        self._ocr_combo.setEnabled(False)  # 文字型 PDF 时灰显
        grid.addWidget(self._ocr_combo, 2, 1)

        # 图片策略
        grid.addWidget(QLabel("图片策略:"), 3, 0)
        self._image_strategy = QComboBox()
        self._image_strategy.addItem("自动判定", "auto")
        self._image_strategy.addItem("全部翻译", "all")
        self._image_strategy.addItem("全部跳过", "skip")
        grid.addWidget(self._image_strategy, 3, 1)

        # 输出格式（根据文件类型动态填充）
        grid.addWidget(QLabel("输出格式:"), 4, 0)
        self._output_format = QComboBox()
        grid.addWidget(self._output_format, 4, 1)

        # 版式模式
        grid.addWidget(QLabel("版式模式:"), 5, 0)
        mode_layout = QHBoxLayout()
        self._mode_group = QButtonGroup(self)
        self._target_only_radio = QRadioButton("仅译文")
        self._bilingual_radio = QRadioButton("双语对照")
        self._target_only_radio.setChecked(True)
        self._mode_group.addButton(self._target_only_radio, 0)
        self._mode_group.addButton(self._bilingual_radio, 1)
        mode_layout.addWidget(self._target_only_radio)
        mode_layout.addWidget(self._bilingual_radio)
        self._bilingual_style = QComboBox()
        self._bilingual_style.addItem("上下排列", "vertical")
        self._bilingual_style.addItem("双栏并排", "side_by_side")
        self._bilingual_style.setEnabled(False)
        mode_layout.addWidget(self._bilingual_style)
        mode_layout.addStretch()
        grid.addLayout(mode_layout, 5, 1)

        main_layout.addWidget(settings_group)

        # 进度面板
        self._status_frame = QFrame()
        self._status_frame.setFrameStyle(QFrame.Shape.Box | QFrame.Shadow.Sunken)
        self._status_frame.setStyleSheet("QFrame { background-color: #f0f8f0; border: 1px solid #c0d0c0; border-radius: 4px; padding: 8px; }")
        status_layout = QVBoxLayout(self._status_frame)
        status_layout.setContentsMargins(12, 8, 12, 8)

        self._status_label = QLabel("就绪")
        self._status_label.setStyleSheet("font-weight: bold; border: none;")
        status_layout.addWidget(self._status_label)

        self._progress_bar = QProgressBar()
        self._progress_bar.setVisible(False)
        status_layout.addWidget(self._progress_bar)

        self._detail_status = QLabel("")
        self._detail_status.setStyleSheet("color: #555; font-size: 11px; border: none;")
        status_layout.addWidget(self._detail_status)

        main_layout.addWidget(self._status_frame)

        # 操作按钮
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self._start_btn = QPushButton("开始翻译")
        self._start_btn.setMinimumWidth(120)
        self._start_btn.setMinimumHeight(36)
        self._start_btn.setEnabled(False)
        self._start_btn.setStyleSheet("""
            QPushButton {
                background-color: #4a90d9;
                color: white;
                font-size: 14px;
                font-weight: bold;
                border-radius: 4px;
            }
            QPushButton:hover { background-color: #357abd; }
            QPushButton:disabled { background-color: #ccc; }
        """)
        btn_layout.addWidget(self._start_btn)

        self._pause_btn = QPushButton("暂停")
        self._pause_btn.setMinimumWidth(80)
        self._pause_btn.setMinimumHeight(36)
        self._pause_btn.setEnabled(False)
        btn_layout.addWidget(self._pause_btn)

        self._cancel_btn = QPushButton("取消")
        self._cancel_btn.setMinimumWidth(80)
        self._cancel_btn.setMinimumHeight(36)
        self._cancel_btn.setEnabled(False)
        btn_layout.addWidget(self._cancel_btn)

        self._view_btn = QPushButton("查看/编辑译文")
        self._view_btn.setMinimumWidth(120)
        self._view_btn.setMinimumHeight(36)
        self._view_btn.setEnabled(False)
        btn_layout.addWidget(self._view_btn)

        btn_layout.addStretch()
        main_layout.addLayout(btn_layout)

        # 断点续译提示横幅（初始隐藏）
        self._resume_banner = QFrame()
        self._resume_banner.setFrameStyle(QFrame.Shape.Box | QFrame.Shadow.Plain)
        self._resume_banner.setStyleSheet(
            "QFrame { background-color: #fff3cd; border: 1px solid #ffc107; border-radius: 4px; padding: 8px; }"
        )
        self._resume_banner.setVisible(False)
        banner_layout = QHBoxLayout(self._resume_banner)
        banner_layout.setContentsMargins(12, 8, 12, 8)
        self._resume_banner_label = QLabel("")
        self._resume_banner_label.setStyleSheet("color: #856404; font-size: 12px; border: none;")
        banner_layout.addWidget(self._resume_banner_label, stretch=1)
        self._resume_banner_btn = QPushButton("续译")
        self._resume_banner_btn.setMinimumWidth(80)
        self._resume_banner_btn.setStyleSheet(
            "QPushButton { background: #ffc107; color: #333; font-weight: bold; border-radius: 4px; padding: 4px 12px; }"
            "QPushButton:hover { background: #e0a800; }"
        )
        banner_layout.addWidget(self._resume_banner_btn)
        dismiss_btn = QPushButton("忽略")
        dismiss_btn.clicked.connect(lambda: self._resume_banner.setVisible(False))
        banner_layout.addWidget(dismiss_btn)
        main_layout.addWidget(self._resume_banner)

    def _connect_signals(self) -> None:
        self._drop_frame.file_dropped.connect(self._on_file_selected)
        self._bilingual_radio.toggled.connect(
            lambda checked: self._bilingual_style.setEnabled(checked)
        )
        self._output_format.currentIndexChanged.connect(self._on_format_changed)
        self._start_btn.clicked.connect(self._on_start)
        self._pause_btn.clicked.connect(self._on_pause)
        self._cancel_btn.clicked.connect(self._on_cancel)
        self._preview_btn.clicked.connect(self._on_preview)
        self._view_btn.clicked.connect(self._open_editor)

        self._task_manager.on_progress(self._on_progress)
        self._task_manager.on_completion(self._on_completion)

    @pyqtSlot(str)
    def _on_file_selected(self, file_path: str) -> None:
        self._file_path = file_path
        self._file_type = detect_file_type(file_path)

        self._start_btn.setEnabled(True)
        self._preview_btn.setEnabled(True)

        info_parts = [f"文件: {Path(file_path).name}", f"类型: {self._file_type.upper()}"]

        # 根据文件类型动态填充输出格式选项
        self._output_format.blockSignals(True)
        self._output_format.clear()
        if self._file_type == "pdf":
            self._output_format.addItem("PDF 仅译文 (.pdf)", "pdf_mono")
            self._output_format.addItem("PDF 双语对照 (.pdf)", "pdf_bilingual")
            self._output_format.addItem("Markdown 仅译文 (.md)", "md_translated")
            self._output_format.addItem("Markdown 双语 (.md)", "md_bilingual")
        elif self._file_type in ("docx", "doc"):
            self._output_format.addItem("Word 仅译文 (.docx)", "target_only")
            self._output_format.addItem("Word 双语对照 (.docx)", "bilingual")
            self._output_format.addItem("Markdown 仅译文 (.md)", "md_translated")
            self._output_format.addItem("Markdown 双语 (.md)", "md_bilingual")
        else:
            self._output_format.addItem("Word (.docx)", "docx")
            self._output_format.addItem("PDF 仅译文 (.pdf)", "pdf_mono")
            self._output_format.addItem("PDF 双语 (.pdf)", "pdf_bilingual")
        self._output_format.blockSignals(False)

        if self._file_type == "pdf":
            pdf_mode = detect_pdf_text_layer(file_path)
            if pdf_mode == "text":
                info_parts.append("✅ 已检测到文字层，无需 OCR")
                self._ocr_combo.setEnabled(False)
            else:
                info_parts.append("🔍 未检测到文字层（扫描件），将使用 OCR")
                self._ocr_combo.setEnabled(True)

        self._file_info.setText("  |  ".join(info_parts))

    def _on_start(self) -> None:
        if not self._file_path:
            return

        engine_code = self._engine_combo.currentData()
        engine = self._create_engine(engine_code)
        if engine is None:
            return  # 用户取消或配置缺失

        self._task_manager.set_engine(engine)
        self._task_manager.set_image_strategy(self._image_strategy.currentData())

        # 若需要 OCR（扫描件 PDF / 图片文件），尝试初始化 OCR 引擎
        # 注意: pdf_mono/pdf_bilingual/md_translated/md_bilingual 路径使用 OCRmyPDF，不需要 PaddleOCR
        fmt = self._output_format.currentData()
        needs_paddle_ocr = (
            self._file_type == "image"
            or (
                self._file_type == "pdf"
                and detect_pdf_text_layer(self._file_path) == "scanned"
                and fmt not in ("pdf_mono", "pdf_bilingual", "md_translated", "md_bilingual")
            )
        )
        if needs_paddle_ocr:
            from app.ocr.paddle_ocr import PaddleOcrAdapter
            try:
                ocr_engine = PaddleOcrAdapter(lang="ch")
                self._task_manager.set_ocr_engine(ocr_engine)
            except Exception as e:
                QMessageBox.warning(self, "OCR 初始化失败",
                    f"PaddleOCR 未就绪: {e}\n\n请确保已安装 paddlepaddle 和 paddleocr。\n"
                    "扫描件 PDF 和图片文件需要 OCR 支持。")
                self._set_ui_running(False)
                return

        src_lang = self._src_lang.currentData()
        tgt_lang = self._tgt_lang.currentData()
        fmt = self._output_format.currentData()
        if fmt in ("pdf_mono", "pdf_bilingual", "md_translated", "md_bilingual"):
            output_mode = fmt
            bilingual_style = "vertical"  # pdf2zh / markdown 有自己的布局
        else:
            output_mode = "target_only" if self._target_only_radio.isChecked() else "bilingual"
            bilingual_style = self._bilingual_style.currentData() if output_mode == "bilingual" else "vertical"

        # Markdown 提取引擎从设置读取
        use_docling = False
        use_marker = False
        if fmt in ("md_translated", "md_bilingual"):
            row = get_db().execute("SELECT value FROM settings WHERE key = ?", ("markdown_mode",)).fetchone()
            mode_val = row[0] if row else "standard"
            if mode_val == "docling":
                use_docling = True
            elif mode_val == "marker":
                use_marker = True

        # PDF→Word 转换引擎从设置读取
        use_docling_for_pdf2word = False
        if self._file_type == "pdf" and fmt in ("target_only", "bilingual"):
            row = get_db().execute("SELECT value FROM settings WHERE key = ?", ("pdf2word_mode",)).fetchone()
            use_docling_for_pdf2word = (row[0] == "docling") if row else False

        self._set_ui_running(True)
        self._status_label.setText("正在翻译中...")
        self._progress_bar.setVisible(True)
        self._progress_bar.setValue(0)

        self._task_manager.start_translation(
            file_path=self._file_path,
            src_lang=src_lang,
            tgt_lang=tgt_lang,
            output_mode=output_mode,
            bilingual_style=bilingual_style,
            use_docling=use_docling,
            use_marker=use_marker,
            use_docling_for_pdf2word=use_docling_for_pdf2word,
        )

    def _on_pause(self) -> None:
        if self._task_manager:
            self._task_manager.pause()
            self._pause_btn.setText("继续")
            self._pause_btn.clicked.disconnect()
            self._pause_btn.clicked.connect(self._on_resume)

    def _on_resume(self) -> None:
        if self._task_manager:
            self._task_manager.resume()
            self._pause_btn.setText("暂停")
            self._pause_btn.clicked.disconnect()
            self._pause_btn.clicked.connect(self._on_pause)

    def _on_cancel(self) -> None:
        if self._task_manager:
            self._task_manager.cancel()
            self._set_ui_running(False)
            self._status_label.setText("已取消")

    def _on_preview(self) -> None:
        if not self._file_path or self._file_type != "pdf":
            QMessageBox.information(self, "提示", "快速预览目前仅支持 PDF 文件。")
            return

        from app.parsers.pdf_parser import PdfParser
        parser = PdfParser(self._file_path)
        try:
            text = parser.parse_text_only()
            preview = text[:5000]
            if len(text) > 5000:
                preview += f"\n\n...（共 {len(text)} 字符，仅显示前 5000 字符）"

            dialog = QMessageBox(self)
            dialog.setWindowTitle(f"快速预览 — {Path(self._file_path).name}")
            dialog.setText(preview)
            dialog.exec()
        finally:
            parser.close()

    def _on_progress(self, done: int, total: int, preview: str) -> None:
        if total == 0:
            # 状态消息（非进度计数）
            self._detail_status.setText(preview)
        else:
            self._progress_bar.setMaximum(total)
            self._progress_bar.setValue(done)
            self._detail_status.setText(f"进度：第 {done} / {total} 段  |  当前：{preview}...")

    def _on_completion(self, success: bool, error: Optional[str]) -> None:
        self._set_ui_running(False)
        if success:
            self._status_label.setText("✅ 翻译完成")
            self._status_label.setStyleSheet("font-weight: bold; color: green;")
            task_id = self._task_manager.current_task_id
            if task_id:
                self._last_task_id = task_id
                status = self._task_manager.get_task_status(task_id)
                if status and status.get("output_path"):
                    self._detail_status.setText(f"输出文件: {status['output_path']}")
                    self._view_btn.setEnabled(True)
        else:
            self._status_label.setText("❌ 翻译失败")
            self._status_label.setStyleSheet("font-weight: bold; color: red;")
            self._detail_status.setText(f"错误: {error}")

    def _on_format_changed(self) -> None:
        """当输出格式切换时，控制版式选项的可用性。"""
        fmt = self._output_format.currentData()
        is_builtin = fmt in ("pdf_mono", "pdf_bilingual", "md_translated", "md_bilingual")
        self._target_only_radio.setEnabled(not is_builtin)
        self._bilingual_radio.setEnabled(not is_builtin)
        self._bilingual_style.setEnabled(not is_builtin and self._bilingual_radio.isChecked())

    def _set_ui_running(self, running: bool) -> None:
        self._start_btn.setEnabled(not running)
        self._pause_btn.setEnabled(running)
        self._cancel_btn.setEnabled(running)
        self._engine_combo.setEnabled(not running)
        self._src_lang.setEnabled(not running)
        self._tgt_lang.setEnabled(not running)
        self._image_strategy.setEnabled(not running)
        self._output_format.setEnabled(not running)
        self._target_only_radio.setEnabled(not running)
        self._bilingual_radio.setEnabled(not running)

    def _apply_engine_availability(self) -> None:
        """灰显不可用的翻译引擎并添加悬停提示。"""
        unavailable = {
            "llama_cpp": self._check_llama_available,
            "ollama": self._check_ollama_available,
        }
        model = self._engine_combo.model()
        for i in range(self._engine_combo.count()):
            code = self._engine_combo.itemData(i)
            if code in unavailable:
                ok, reason = unavailable[code]()
                if not ok:
                    item = model.item(i)
                    item.setEnabled(False)
                    item.setToolTip(reason)

    @staticmethod
    def _check_llama_available() -> tuple[bool, str | None]:
        try:
            from app.engines.llama_cpp import LlamaCppAdapter
            return LlamaCppAdapter.check_available()
        except ImportError:
            return False, "llama.cpp 引擎模块不可用"

    @staticmethod
    def _check_ollama_available() -> tuple[bool, str | None]:
        try:
            import requests
            requests.get("http://localhost:11434/api/tags", timeout=2)
            return True, None
        except Exception:
            return False, "Ollama 服务未运行。请先启动 Ollama 或安装后重试。"

    def _apply_ocr_availability(self) -> None:
        """灰显不可用的 OCR 引擎并添加悬停提示。"""
        model = self._ocr_combo.model()
        for i in range(self._ocr_combo.count()):
            code = self._ocr_combo.itemData(i)
            item = model.item(i)
            if code == "paddle":
                ok, reason = self._check_paddle_available()
                if not ok:
                    item.setEnabled(False)
                    item.setToolTip(reason)

    @staticmethod
    def _check_paddle_available() -> tuple[bool, str | None]:
        try:
            from app.ocr.paddle_ocr import PaddleOcrAdapter
            return PaddleOcrAdapter.check_available()
        except ImportError:
            return False, "PaddleOCR 模块不可用"

    def _create_engine(self, engine_code: str):
        """根据引擎代码创建对应的翻译引擎实例。返回 None 表示用户取消。"""
        encryption = self._encryption

        if engine_code == "deepseek":
            api_key = encryption.decrypt_api_key("deepseek")
            if not api_key:
                QMessageBox.warning(self, "未配置 API Key", "请在设置页配置 DeepSeek API Key。")
                self._open_settings()
                return None
            from app.engines.deepseek import DeepSeekAdapter
            return DeepSeekAdapter(api_key)

        elif engine_code == "deepl":
            api_key = encryption.decrypt_api_key("deepl")
            if not api_key:
                QMessageBox.warning(self, "未配置 API Key", "请在设置页配置 DeepL API Key。")
                self._open_settings()
                return None
            from app.engines.deepl import DeepLAdapter
            return DeepLAdapter(api_key)

        elif engine_code == "qwen":
            api_key = encryption.decrypt_api_key("qwen")
            if not api_key:
                QMessageBox.warning(self, "未配置 API Key", "请在设置页配置通义千问 API Key。")
                self._open_settings()
                return None
            from app.engines.qwen import QwenAdapter
            return QwenAdapter(api_key)

        elif engine_code == "glm":
            api_key = encryption.decrypt_api_key("glm")
            if not api_key:
                QMessageBox.warning(self, "未配置 API Key", "请在设置页配置智谱 GLM API Key。")
                self._open_settings()
                return None
            from app.engines.glm import GLMAdapter
            return GLMAdapter(api_key)

        elif engine_code == "minimax":
            api_key = encryption.decrypt_api_key("minimax")
            group_id = encryption.decrypt_api_key("minimax_group_id")
            if not api_key:
                QMessageBox.warning(self, "未配置 API Key", "请在设置页配置 MiniMax API Key。")
                self._open_settings()
                return None
            if not group_id:
                QMessageBox.warning(self, "未配置 Group ID", "请在设置页配置 MiniMax Group ID。")
                self._open_settings()
                return None
            from app.engines.minimax import MiniMaxAdapter
            return MiniMaxAdapter(api_key=api_key, group_id=group_id)

        elif engine_code == "ollama":
            from app.engines.ollama import OllamaAdapter
            adapter = OllamaAdapter(host="http://localhost:11434", model="qwen2.5:7b")
            ok, msg = adapter.precheck()
            if not ok:
                QMessageBox.warning(self, "Ollama 不可用", msg)
                return None
            return adapter

        elif engine_code == "llama_cpp":
            from app.engines.llama_cpp import LlamaCppAdapter
            ok, reason = LlamaCppAdapter.check_available()
            if not ok:
                QMessageBox.warning(self, "引擎不可用", reason or "llama-cpp-python 不可用")
                return None
            adapter = LlamaCppAdapter()
            QMessageBox.information(
                self, "提示",
                "请先在模型管理页面下载并加载本地 GGUF 模型。\n"
                "加载后即可使用 llama.cpp 引擎进行翻译。"
            )
            self._open_model_manager()
            return None  # 需要用户手动加载模型后才能使用

        else:
            QMessageBox.information(self, "提示", f"未知引擎: {engine_code}")
            return None

    def _open_editor(self) -> None:
        """打开审校编辑器，加载当前任务的翻译结果。"""
        if not self._last_task_id:
            QMessageBox.information(self, "提示", "没有可编辑的翻译结果。")
            return

        segments = self._task_manager.get_segments_for_editor(self._last_task_id)
        if not segments:
            QMessageBox.warning(self, "提示", "未找到翻译段落数据。")
            return

        task_status = self._task_manager.get_task_status(self._last_task_id)
        output_mode = "target_only"
        bilingual_style = "vertical"
        if task_status:
            # 从 DB 读取任务的输出模式
            db = get_db()
            row = db.execute(
                "SELECT output_mode, bilingual_style FROM tasks WHERE id = ?",
                (self._last_task_id,),
            ).fetchone()
            if row:
                output_mode = row[0] or "target_only"
                bilingual_style = row[1] or "vertical"

        from app.gui.editor import ReviewEditor
        editor = ReviewEditor(
            file_path=self._file_path or "",
            segments=segments,
            engine=self._task_manager._engine,
            output_mode=output_mode,
            bilingual_style=bilingual_style,
            parent=self,
        )
        editor.exec()

    def _check_first_run(self) -> None:
        """检测是否首次运行，若是则弹出引导向导。"""
        from app.gui.first_launch_wizard import FirstLaunchWizard
        if FirstLaunchWizard.is_first_run():
            wizard = FirstLaunchWizard(self)
            wizard.exec()

    def _check_unfinished_tasks(self) -> None:
        """启动时检测未完成任务，显示续译横幅。"""
        unfinished = TaskManager.get_unfinished_tasks()
        if not unfinished:
            return

        # 取最近一个未完成任务
        task = unfinished[0]
        fname = Path(task["file_path"]).name
        done = task["done_segs"]
        total = task["total_segs"] or "?"
        self._resume_banner_label.setText(
            f"检测到未完成的翻译任务：{fname}（已翻译 {done}/{total} 段），可续译。"
        )
        self._resume_banner._task_id = task["id"]
        self._resume_banner_btn.clicked.connect(self._on_resume_task_banner)
        self._resume_banner.setVisible(True)

    def _on_resume_task_banner(self) -> None:
        """续译横幅按钮回调：重新创建引擎并续译。"""
        task_id = getattr(self._resume_banner, "_task_id", None)
        if not task_id:
            return

        db = get_db()
        row = db.execute(
            "SELECT translate_engine, file_path FROM tasks WHERE id = ?", (task_id,),
        ).fetchone()
        if not row:
            QMessageBox.warning(self, "续译失败", "未找到任务记录。")
            return

        engine_code = row[0]
        self._file_path = row[1]
        self._file_type = detect_file_type(row[1])

        engine = self._create_engine(engine_code)
        if engine is None:
            return

        self._task_manager.set_engine(engine)
        self._task_manager.set_image_strategy(self._image_strategy.currentData())

        # 如果是扫描件/图片，初始化 OCR
        if self._file_type == "image" or (
            self._file_type == "pdf" and detect_pdf_text_layer(self._file_path) == "scanned"
        ):
            from app.ocr.paddle_ocr import PaddleOcrAdapter
            try:
                ocr_engine = PaddleOcrAdapter(lang="ch")
                self._task_manager.set_ocr_engine(ocr_engine)
            except Exception as e:
                QMessageBox.warning(self, "OCR 初始化失败", str(e))
                return

        self._resume_banner.setVisible(False)
        self._set_ui_running(True)
        self._status_label.setText("正在续译中...")
        self._progress_bar.setVisible(True)
        self._progress_bar.setValue(0)

        ok, err = self._task_manager.resume_task(task_id)
        if not ok:
            self._set_ui_running(False)
            QMessageBox.warning(self, "续译失败", err or "未知错误")

    def _open_settings(self) -> None:
        from app.gui.settings import SettingsDialog
        dlg = SettingsDialog(self)
        dlg.exec()

    def _open_glossary(self) -> None:
        from app.gui.glossary import GlossaryDialog
        dlg = GlossaryDialog(self)
        dlg.exec()

    def _open_history(self) -> None:
        from app.gui.history import HistoryDialog
        dlg = HistoryDialog(self)
        dlg.exec()

    def _open_model_manager(self) -> None:
        from app.gui.model_manager import ModelManagerDialog
        dlg = ModelManagerDialog(self)
        dlg.exec()
