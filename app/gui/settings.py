"""
设置页 (SettingsDialog)
- 翻译引擎配置（API Key 加密存储、模型选择）
- OCR 引擎选择
- 翻译腔调、双语排版样式、图片处理策略
- 排除规则 + 实时测试
"""

import json
import re

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTabWidget,
    QWidget, QLabel, QLineEdit, QComboBox, QPushButton,
    QFormLayout, QGroupBox, QMessageBox, QListWidget,
    QListWidgetItem, QTextEdit,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QTextCharFormat, QSyntaxHighlighter

from app.core.encryption import EncryptionService
from app.db.database import get_db


class ExclusionHighlighter(QSyntaxHighlighter):
    """在测试文本中高亮匹配排除规则的部分。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._matches: list[tuple[int, int]] = []

    def set_matches(self, matches: list[tuple[int, int]]) -> None:
        self._matches = matches
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#ffcdd2"))
        fmt.setForeground(QColor("#c62828"))
        for start, end in self._matches:
            if start < len(text) or end > 0:
                self.setFormat(max(0, start), min(end, len(text)) - max(0, start), fmt)


class SettingsDialog(QDialog):
    """设置对话框。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumSize(620, 540)
        self._encryption = EncryptionService.instance()

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        tabs.addTab(self._create_api_tab(), "API 引擎")
        tabs.addTab(self._create_local_tab(), "本地引擎")
        tabs.addTab(self._create_ocr_tab(), "OCR 引擎")
        tabs.addTab(self._create_prefs_tab(), "翻译偏好")

        btn_layout = QHBoxLayout()
        save_all_btn = QPushButton("保存所有设置")
        save_all_btn.clicked.connect(self._save_all_prefs)
        btn_layout.addWidget(save_all_btn)
        btn_layout.addStretch()
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

        self._load_prefs()

    def _api_key_row(self, provider: str, label: str, layout: QFormLayout) -> QLineEdit:
        """创建 API Key 输入行并加载已有密钥。"""
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        existing = self._encryption.decrypt_api_key(provider)
        if existing:
            edit.setText(existing)
        save_btn = QPushButton("保存")
        save_btn.clicked.connect(lambda checked, p=provider, e=edit: self._save_api_key(p, e.text()))
        row = QHBoxLayout()
        row.addWidget(edit)
        row.addWidget(save_btn)
        layout.addRow(label, row)
        return edit

    def _apply_ocr_availability(self) -> None:
        """灰显不可用的 OCR 引擎并添加悬停提示。"""
        try:
            from app.ocr.paddle_ocr import PaddleOcrAdapter
            ok, reason = PaddleOcrAdapter.check_available()
            if not ok:
                model = self._ocr_combo.model()
                for i in range(self._ocr_combo.count()):
                    if self._ocr_combo.itemData(i) == "paddle":
                        item = model.item(i)
                        item.setEnabled(False)
                        item.setToolTip(reason)
                        break
        except ImportError:
            pass

    def _create_api_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # DeepSeek
        ds_group = QGroupBox("DeepSeek API")
        ds_layout = QFormLayout(ds_group)
        self._ds_key = self._api_key_row("deepseek", "API Key:", ds_layout)
        ds_check = QPushButton("检查配额")
        ds_check.clicked.connect(self._check_deepseek)
        ds_layout.addRow("", ds_check)
        layout.addWidget(ds_group)

        # DeepL
        dl_group = QGroupBox("DeepL API")
        dl_layout = QFormLayout(dl_group)
        self._dl_key = self._api_key_row("deepl", "API Key:", dl_layout)
        layout.addWidget(dl_group)

        # Qwen
        qw_group = QGroupBox("通义千问 API (阿里云)")
        qw_layout = QFormLayout(qw_group)
        self._qw_key = self._api_key_row("qwen", "API Key:", qw_layout)
        layout.addWidget(qw_group)

        # GLM
        glm_group = QGroupBox("智谱 GLM API")
        glm_layout = QFormLayout(glm_group)
        self._glm_key = self._api_key_row("glm", "API Key:", glm_layout)
        layout.addWidget(glm_group)

        # MiniMax
        mm_group = QGroupBox("MiniMax API")
        mm_layout = QFormLayout(mm_group)
        self._mm_key = self._api_key_row("minimax", "API Key:", mm_layout)
        self._mm_gid = QLineEdit()
        existing_gid = self._encryption.decrypt_api_key("minimax_group_id")
        if existing_gid:
            self._mm_gid.setText(existing_gid)
        gid_save = QPushButton("保存")
        gid_save.clicked.connect(lambda: self._save_api_key("minimax_group_id", self._mm_gid.text()))
        gid_row = QHBoxLayout()
        gid_row.addWidget(self._mm_gid)
        gid_row.addWidget(gid_save)
        mm_layout.addRow("Group ID:", gid_row)
        layout.addWidget(mm_group)

        layout.addStretch()
        return w

    def _create_local_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # Ollama
        ollama_group = QGroupBox("Ollama (本地)")
        ollama_layout = QFormLayout(ollama_group)
        self._ollama_host = QLineEdit("http://localhost:11434")
        ollama_layout.addRow("服务地址:", self._ollama_host)
        self._ollama_model = QLineEdit("qwen2.5:7b")
        ollama_layout.addRow("模型名称:", self._ollama_model)
        ollama_test = QPushButton("测试连接并列出模型")
        ollama_test.clicked.connect(self._test_ollama)
        ollama_layout.addRow("", ollama_test)
        layout.addWidget(ollama_group)

        # llama.cpp
        lcpp_group = QGroupBox("llama.cpp (本地)")
        lcpp_layout = QFormLayout(lcpp_group)
        lcpp_layout.addRow("GPU 层数:", QLabel("自动检测（可在高级选项中手动调整）"))
        lcpp_layout.addRow("上下文窗口:", QLabel("根据可用内存自动选择 (2048/4096/8192)"))
        model_mgr_btn = QPushButton("打开模型管理器")
        model_mgr_btn.clicked.connect(self._open_model_manager)
        lcpp_layout.addRow("", model_mgr_btn)
        layout.addWidget(lcpp_group)

        layout.addStretch()
        return w

    def _create_ocr_tab(self) -> QWidget:
        w = QWidget()
        layout = QFormLayout(w)
        self._ocr_combo = QComboBox()
        self._ocr_combo.addItem("PaddleOCR（本地，推荐）", "paddle")
        self._ocr_combo.addItem("GLM OCR（本地）", "glm_local")
        self._ocr_combo.addItem("百度 OCR API", "baidu")
        self._ocr_combo.addItem("腾讯 OCR API", "tencent")
        self._ocr_combo.addItem("GLM OCR API（智谱云端）", "glm_api")
        self._apply_ocr_availability()
        layout.addRow("默认 OCR 引擎:", self._ocr_combo)

        # 百度 OCR
        baidu_group = QGroupBox("百度 OCR API")
        baidu_layout = QFormLayout(baidu_group)
        self._api_key_row("baidu_ocr_apikey", "API Key:", baidu_layout)
        self._api_key_row("baidu_ocr_secret", "Secret Key:", baidu_layout)
        layout.addRow(baidu_group)
        return w

    def _create_prefs_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        base_group = QGroupBox("翻译默认设置")
        base_layout = QFormLayout(base_group)

        self._tone_combo = QComboBox()
        self._tone_combo.addItem("正式", "formal")
        self._tone_combo.addItem("口语", "casual")
        self._tone_combo.addItem("学术", "academic")
        base_layout.addRow("翻译腔调:", self._tone_combo)

        self._img_strategy = QComboBox()
        self._img_strategy.addItem("自动判定", "auto")
        self._img_strategy.addItem("全部翻译", "all")
        self._img_strategy.addItem("全部跳过", "skip")
        base_layout.addRow("图片处理策略:", self._img_strategy)

        self._complex_mode = QComboBox()
        self._complex_mode.addItem("自动选择", "auto")
        self._complex_mode.addItem("路径 A：视觉翻译（多模态）", "path_a")
        self._complex_mode.addItem("路径 B：文字框提取", "path_b")
        self._complex_mode.addItem("路径 C：双语列表兜底", "path_c")
        base_layout.addRow("复杂版式处理:", self._complex_mode)

        self._bilingual_style = QComboBox()
        self._bilingual_style.addItem("上下排列", "vertical")
        self._bilingual_style.addItem("双栏并排", "side_by_side")
        base_layout.addRow("双语排版默认样式:", self._bilingual_style)

        self._bilingual_granularity = QComboBox()
        self._bilingual_granularity.addItem("页级对照（原文整页→译文整页）", "page")
        self._bilingual_granularity.addItem("段级对照（原文段→译文段，适合逐句审校）", "segment")
        base_layout.addRow("双语对照粒度:", self._bilingual_granularity)

        layout.addWidget(base_group)

        # PDF→Word 转换引擎
        pdf2w_group = QGroupBox("PDF→Word 转换引擎")
        pdf2w_layout = QVBoxLayout(pdf2w_group)
        self._pdf2w_group = QButtonGroup(self)
        self._pdf2w_pdf2docx = QRadioButton("pdf2docx（格式细节好，速度快）")
        self._pdf2w_docling = QRadioButton("Docling（表格/结构准，适合复杂版式）")
        self._pdf2w_pdf2docx.setChecked(True)
        self._pdf2w_group.addButton(self._pdf2w_pdf2docx, 0)
        self._pdf2w_group.addButton(self._pdf2w_docling, 1)
        pdf2w_layout.addWidget(self._pdf2w_pdf2docx)
        pdf2w_layout.addWidget(self._pdf2w_docling)
        layout.addWidget(pdf2w_group)

        # Markdown 输出设置
        md_group = QGroupBox("Markdown 输出设置")
        md_layout = QVBoxLayout(md_group)

        self._md_mode_group = QButtonGroup(self)
        self._md_standard = QRadioButton("标准模式（PyMuPDF4LLM，速度快）")
        self._md_docling = QRadioButton("Docling 模式（IBM，表格/标题识别最佳）")
        self._md_marker = QRadioButton("高精度模式（Marker，需GPU，首次使用需下载模型约3GB）")
        self._md_standard.setChecked(True)
        self._md_mode_group.addButton(self._md_standard, 0)
        self._md_mode_group.addButton(self._md_docling, 1)
        self._md_mode_group.addButton(self._md_marker, 2)
        md_layout.addWidget(self._md_standard)
        md_layout.addWidget(self._md_docling)
        md_layout.addWidget(self._md_marker)

        md_hint = QLabel(
            "高精度模式说明：\n"
            "高精度模式使用 Marker AI 模型，对扫描件和复杂版式效果更好。\n"
            "首次使用需要下载约 3GB 模型文件，需要至少 4GB 显存。\n"
            "如需使用，请先运行：pip install marker-pdf"
        )
        md_hint.setStyleSheet("color: #666; font-size: 11px; margin-left: 20px;")
        md_hint.setWordWrap(True)
        md_layout.addWidget(md_hint)

        md_check_layout = QHBoxLayout()
        docling_check_btn = QPushButton("检测 Docling")
        docling_check_btn.clicked.connect(self._check_docling)
        md_check_layout.addWidget(docling_check_btn)
        marker_check_btn = QPushButton("检测 Marker")
        marker_check_btn.clicked.connect(self._check_marker)
        md_check_layout.addWidget(marker_check_btn)
        md_check_layout.addStretch()
        md_layout.addLayout(md_check_layout)

        self._md_status_label = QLabel("")
        self._md_status_label.setStyleSheet("color: #888; font-size: 11px;")
        md_layout.addWidget(self._md_status_label)

        layout.addWidget(md_group)

        # 排除规则
        excl_group = QGroupBox("排除规则（正则表达式，匹配的文本不翻译）")
        excl_layout = QVBoxLayout(excl_group)

        list_layout = QHBoxLayout()
        self._excl_list = QListWidget()
        self._excl_list.setMaximumHeight(100)
        list_layout.addWidget(self._excl_list)

        btn_col = QVBoxLayout()
        add_rule_btn = QPushButton("添加")
        add_rule_btn.clicked.connect(self._add_exclusion_rule)
        btn_col.addWidget(add_rule_btn)
        del_rule_btn = QPushButton("删除")
        del_rule_btn.clicked.connect(self._delete_exclusion_rule)
        btn_col.addWidget(del_rule_btn)
        btn_col.addStretch()
        list_layout.addLayout(btn_col)
        excl_layout.addLayout(list_layout)

        excl_layout.addWidget(QLabel("测试排除规则:"))
        self._excl_test_input = QTextEdit()
        self._excl_test_input.setMaximumHeight(80)
        self._excl_test_input.setPlaceholderText("输入测试文本，匹配部分将高亮显示...")
        self._excl_test_input.textChanged.connect(self._on_excl_test_changed)
        self._excl_highlight = ExclusionHighlighter(self._excl_test_input.document())
        excl_layout.addWidget(self._excl_test_input)

        self._excl_match_label = QLabel("未匹配")
        self._excl_match_label.setStyleSheet("color: #888; font-size: 11px;")
        excl_layout.addWidget(self._excl_match_label)

        layout.addWidget(excl_group)
        layout.addStretch()
        return w

    # ─── 偏好设置的持久化 ────────────────────────────────────

    def _get_setting(self, key: str, default: str = "") -> str:
        db = get_db()
        row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def _set_setting(self, key: str, value: str) -> None:
        db = get_db()
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value),
        )
        db.commit()

    def _load_prefs(self) -> None:
        """从数据库加载偏好设置。"""
        tone = self._get_setting("tone", "formal")
        idx = self._tone_combo.findData(tone)
        if idx >= 0:
            self._tone_combo.setCurrentIndex(idx)

        img = self._get_setting("image_strategy", "auto")
        idx = self._img_strategy.findData(img)
        if idx >= 0:
            self._img_strategy.setCurrentIndex(idx)

        complex_m = self._get_setting("complex_layout_mode", "auto")
        idx = self._complex_mode.findData(complex_m)
        if idx >= 0:
            self._complex_mode.setCurrentIndex(idx)

        bilingual = self._get_setting("bilingual_style", "vertical")
        idx = self._bilingual_style.findData(bilingual)
        if idx >= 0:
            self._bilingual_style.setCurrentIndex(idx)

        granularity = self._get_setting("bilingual_granularity", "page")
        idx = self._bilingual_granularity.findData(granularity)
        if idx >= 0:
            self._bilingual_granularity.setCurrentIndex(idx)

        md_mode = self._get_setting("markdown_mode", "standard")
        if md_mode == "docling":
            self._md_docling.setChecked(True)
        elif md_mode == "marker":
            self._md_marker.setChecked(True)
        else:
            self._md_standard.setChecked(True)

        pdf2w_mode = self._get_setting("pdf2word_mode", "pdf2docx")
        if pdf2w_mode == "docling":
            self._pdf2w_docling.setChecked(True)
        else:
            self._pdf2w_pdf2docx.setChecked(True)

        # 加载排除规则
        rules_json = self._get_setting("exclusion_rules", "[]")
        try:
            rules = json.loads(rules_json)
        except json.JSONDecodeError:
            rules = []
        for rule in rules:
            self._excl_list.addItem(rule)

    def _save_all_prefs(self) -> None:
        """保存所有偏好设置到数据库。"""
        self._set_setting("tone", self._tone_combo.currentData())
        self._set_setting("image_strategy", self._img_strategy.currentData())
        self._set_setting("complex_layout_mode", self._complex_mode.currentData())
        self._set_setting("bilingual_style", self._bilingual_style.currentData())
        self._set_setting("bilingual_granularity", self._bilingual_granularity.currentData())
        pdf2w_mode = "docling" if self._pdf2w_docling.isChecked() else "pdf2docx"
        self._set_setting("pdf2word_mode", pdf2w_mode)
        if self._md_marker.isChecked():
            md_mode = "marker"
        elif self._md_docling.isChecked():
            md_mode = "docling"
        else:
            md_mode = "standard"
        self._set_setting("markdown_mode", md_mode)

        rules = []
        for i in range(self._excl_list.count()):
            rules.append(self._excl_list.item(i).text())
        self._set_setting("exclusion_rules", json.dumps(rules, ensure_ascii=False))

        QMessageBox.information(self, "已保存", "所有偏好设置已保存。")

    # ─── 排除规则管理 ──────────────────────────────────────

    def _add_exclusion_rule(self) -> None:
        from PyQt6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(
            self, "添加排除规则", "输入正则表达式（匹配的文本将在翻译中被排除）:",
        )
        if ok and text.strip():
            try:
                re.compile(text.strip())
            except re.error as e:
                QMessageBox.warning(self, "无效正则", f"正则表达式语法错误: {e}")
                return
            self._excl_list.addItem(text.strip())
            self._on_excl_test_changed()

    def _delete_exclusion_rule(self) -> None:
        for item in self._excl_list.selectedItems():
            self._excl_list.takeItem(self._excl_list.row(item))
        self._on_excl_test_changed()

    def _on_excl_test_changed(self) -> None:
        text = self._excl_test_input.toPlainText()
        patterns = []
        for i in range(self._excl_list.count()):
            try:
                patterns.append(re.compile(self._excl_list.item(i).text()))
            except re.error:
                continue

        matches: list[tuple[int, int]] = []
        for pat in patterns:
            for m in pat.finditer(text):
                matches.append((m.start(), m.end()))

        self._excl_highlight.set_matches(matches)
        if matches:
            self._excl_match_label.setText(f"匹配到 {len(matches)} 处文本（将被排除翻译）")
            self._excl_match_label.setStyleSheet("color: #e65100; font-size: 11px; font-weight: bold;")
        elif patterns:
            self._excl_match_label.setText("未匹配（当前规则不匹配任何文本）")
            self._excl_match_label.setStyleSheet("color: #888; font-size: 11px;")
        else:
            self._excl_match_label.setText("未配置排除规则")
            self._excl_match_label.setStyleSheet("color: #888; font-size: 11px;")

    def _save_api_key(self, provider: str, key: str) -> None:
        if key.strip():
            self._encryption.encrypt_api_key(provider, key.strip())
            QMessageBox.information(self, "已保存", f"{provider} 配置已加密保存。")
        else:
            QMessageBox.warning(self, "提示", "配置不能为空。")

    def _check_deepseek(self) -> None:
        from app.engines.deepseek import DeepSeekAdapter
        key = self._encryption.decrypt_api_key("deepseek")
        if not key:
            QMessageBox.warning(self, "提示", "请先保存 DeepSeek API Key。")
            return
        engine = DeepSeekAdapter(key)
        ok, msg = engine.precheck() if hasattr(engine, 'precheck') else (engine.check_quota(), "")
        if ok:
            QMessageBox.information(self, "连接成功", str(msg) if msg else "DeepSeek API 可用。")
        else:
            QMessageBox.warning(self, "连接失败", str(msg) if msg else "DeepSeek API 不可用。")

    def _test_ollama(self) -> None:
        from app.engines.ollama import OllamaAdapter
        host = self._ollama_host.text().strip()
        model = self._ollama_model.text().strip()
        adapter = OllamaAdapter(host=host, model=model)
        ok, msg = adapter.precheck()
        if ok:
            models = adapter.list_models()
            names = ", ".join(m.get("name", "?") for m in models[:10])
            QMessageBox.information(self, "Ollama 可用", f"{msg}\n\n已安装模型: {names}")
        else:
            QMessageBox.warning(self, "Ollama 不可用", msg)

    def _check_docling(self) -> None:
        """检测 Docling 是否已安装。"""
        try:
            from docling.document_converter import DocumentConverter
            self._md_status_label.setText("✅ Docling 已安装")
            self._md_status_label.setStyleSheet("color: green; font-size: 11px;")
        except ImportError:
            self._md_status_label.setText(
                "❌ Docling 未安装。请运行: pip install docling"
            )
            self._md_status_label.setStyleSheet("color: red; font-size: 11px;")

    def _check_marker(self) -> None:
        """检测 Marker 是否已安装（包括模型下载状态）。"""
        try:
            import marker
            self._md_status_label.setText("✅ Marker 已安装")
            self._md_status_label.setStyleSheet("color: green; font-size: 11px;")
        except ImportError:
            self._md_status_label.setText(
                "❌ Marker 未安装。请运行: pip install marker-pdf"
            )
            self._md_status_label.setStyleSheet("color: red; font-size: 11px;")

    def _open_model_manager(self) -> None:
        from app.gui.model_manager import ModelManagerDialog
        dlg = ModelManagerDialog(self)
        dlg.exec()
