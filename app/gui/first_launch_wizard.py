"""
首次启动引导 (FirstLaunchWizard)
- 三步引导：配置引擎 → 下载 OCR → 完成
- 检测 settings 表中无配置记录时为首次运行
"""

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QWidget, QLineEdit, QComboBox, QFormLayout,
    QGroupBox, QMessageBox, QProgressBar, QTextEdit,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from app.core.encryption import EncryptionService
from app.db.database import get_db


class FirstLaunchWizard(QDialog):
    """首次启动引导对话框。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("欢迎使用 DocTranslator — 首次配置")
        self.setMinimumSize(600, 480)
        self._encryption = EncryptionService.instance()
        self._skip_init = False

        layout = QVBoxLayout(self)

        # 标题
        title = QLabel("欢迎使用 DocTranslator v2.5")
        title_font = QFont()
        title_font.setPointSize(18)
        title_font.setBold(True)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        subtitle = QLabel("初次使用需要完成几步简单配置，马上就好。")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color: #666; font-size: 13px;")
        layout.addWidget(subtitle)

        # 步骤堆栈
        self._stack = QStackedWidget()
        self._stack.addWidget(self._create_step1())
        self._stack.addWidget(self._create_step2())
        self._stack.addWidget(self._create_step3())
        layout.addWidget(self._stack)

        # 导航按钮
        nav_layout = QHBoxLayout()
        nav_layout.addStretch()

        self._back_btn = QPushButton("上一步")
        self._back_btn.clicked.connect(self._go_back)
        self._back_btn.setEnabled(False)
        nav_layout.addWidget(self._back_btn)

        self._next_btn = QPushButton("下一步")
        self._next_btn.clicked.connect(self._go_next)
        self._next_btn.setMinimumWidth(100)
        nav_layout.addWidget(self._next_btn)

        skip_btn = QPushButton("全部跳过")
        skip_btn.clicked.connect(self._skip_all)
        nav_layout.addWidget(skip_btn)

        layout.addLayout(nav_layout)

    # ─── Step 1: 配置翻译引擎 ──────────────────────────────

    def _create_step1(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        step_label = QLabel("Step 1 / 3 — 配置翻译引擎")
        step_font = QFont()
        step_font.setPointSize(13)
        step_font.setBold(True)
        step_label.setFont(step_font)
        layout.addWidget(step_label)

        hint = QLabel("请至少配置一个翻译引擎（填写 API Key 或选择本地模型）。\n后续可在设置页中随时修改。")
        hint.setStyleSheet("color: #555;")
        layout.addWidget(hint)

        # API 引擎快速配置
        api_group = QGroupBox("云端 API 引擎（填写一个即可）")
        api_layout = QFormLayout(api_group)

        self._ds_key = QLineEdit()
        self._ds_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._ds_key.setPlaceholderText("sk-...")
        existing = self._encryption.decrypt_api_key("deepseek")
        if existing:
            self._ds_key.setText(existing)
        api_layout.addRow("DeepSeek API Key:", self._ds_key)

        self._dl_key = QLineEdit()
        self._dl_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._dl_key.setPlaceholderText("DeepL Auth Key...")
        existing_dl = self._encryption.decrypt_api_key("deepl")
        if existing_dl:
            self._dl_key.setText(existing_dl)
        api_layout.addRow("DeepL API Key:", self._dl_key)

        layout.addWidget(api_group)

        # 本地引擎提示
        local_group = QGroupBox("本地引擎（无需 API Key）")
        local_layout = QVBoxLayout(local_group)
        local_hint = QLabel(
            "使用 Ollama 或 llama.cpp 本地模型请点击下面的按钮，\n"
            "在模型管理页面下载模型即可使用。"
        )
        local_hint.setStyleSheet("color: #555;")
        local_layout.addWidget(local_hint)
        local_btn = QPushButton("打开模型管理")
        local_btn.clicked.connect(self._open_model_manager)
        local_layout.addWidget(local_btn)
        layout.addWidget(local_group)

        layout.addStretch()
        return w

    # ─── Step 2: 下载 OCR 模型 ──────────────────────────────

    def _create_step2(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        step_label = QLabel("Step 2 / 3 — 下载 OCR 模型")
        step_font = QFont()
        step_font.setPointSize(13)
        step_font.setBold(True)
        step_label.setFont(step_font)
        layout.addWidget(step_label)

        hint = QLabel(
            "OCR 用于扫描件 PDF 和图片文件的文字识别。\n"
            "推荐下载 PaddleOCR（约 100MB，中英德混合识别）。\n"
            "后续可在模型管理页面下载其他 OCR 模型。"
        )
        hint.setStyleSheet("color: #555;")
        layout.addWidget(hint)

        ocr_group = QGroupBox("OCR 引擎状态")
        ocr_layout = QVBoxLayout(ocr_group)

        self._ocr_status = QLabel("PaddleOCR: 检测中...")
        ocr_layout.addWidget(self._ocr_status)

        self._ocr_bar = QProgressBar()
        self._ocr_bar.setVisible(False)
        ocr_layout.addWidget(self._ocr_bar)

        ocr_btn_layout = QHBoxLayout()
        self._install_ocr_btn = QPushButton("安装 PaddleOCR")
        self._install_ocr_btn.clicked.connect(self._install_paddleocr)
        ocr_btn_layout.addWidget(self._install_ocr_btn)

        model_mgr_btn = QPushButton("查看更多 OCR 模型")
        model_mgr_btn.clicked.connect(self._open_model_manager)
        ocr_btn_layout.addWidget(model_mgr_btn)
        ocr_layout.addLayout(ocr_btn_layout)

        layout.addWidget(ocr_group)
        layout.addStretch()

        self._check_paddleocr()
        return w

    # ─── Step 3: 完成 ──────────────────────────────────────

    def _create_step3(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        step_label = QLabel("Step 3 / 3 — 配置完成!")
        step_font = QFont()
        step_font.setPointSize(13)
        step_font.setBold(True)
        step_label.setFont(step_font)
        layout.addWidget(step_label)

        guide = QTextEdit()
        guide.setReadOnly(True)
        guide.setHtml("""
        <h3>快速使用说明</h3>
        <ol>
            <li><b>拖拽文件</b>到主窗口，或点击选择文件。<br>
                支持 PDF / Word / Excel / 图片。</li>
            <li><b>选择翻译方向</b>（源语言 → 目标语言）和<b>翻译引擎</b>。</li>
            <li>点击<b>"开始翻译"</b>，等待进度条完成。</li>
            <li>翻译完成后点击<b>"查看/编辑译文"</b>逐段审校。</li>
            <li>审校无误后<b>导出最终文档</b>。</li>
        </ol>
        <h3>常用功能入口</h3>
        <ul>
            <li><b>设置</b> — 管理 API Key、翻译偏好、排除规则</li>
            <li><b>术语表</b> — 维护专业术语对照，导入/导出 CSV</li>
            <li><b>模型管理</b> — 下载/管理本地翻译模型和 OCR 模型</li>
            <li><b>历史</b> — 查看过往翻译记录</li>
        </ul>
        <p style="color: #666;">提示：所有 API Key 均使用 AES 加密存储在本地，不会上传到任何服务器。</p>
        """)
        layout.addWidget(guide)

        layout.addStretch()
        return w

    # ─── 导航逻辑 ────────────────────────────────────────

    def _go_next(self) -> None:
        current = self._stack.currentIndex()
        if current == 0:
            self._save_step1_keys()
            self._stack.setCurrentIndex(1)
            self._back_btn.setEnabled(True)
            self._next_btn.setText("下一步")
        elif current == 1:
            self._stack.setCurrentIndex(2)
            self._next_btn.setText("完成")
        elif current == 2:
            self._finalize()

    def _go_back(self) -> None:
        current = self._stack.currentIndex()
        if current > 0:
            self._stack.setCurrentIndex(current - 1)
            self._next_btn.setText("下一步")
            self._next_btn.setVisible(True)
        if self._stack.currentIndex() == 0:
            self._back_btn.setEnabled(False)

    def _skip_all(self) -> None:
        reply = QMessageBox.question(
            self, "跳过配置",
            "跳过初始配置后，您可以在设置页面随时完成这些步骤。\n\n确定要跳过吗？",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._skip_init = True
            self._mark_initialized()
            self.accept()

    def _finalize(self) -> None:
        self._mark_initialized()
        QMessageBox.information(self, "配置完成", "初次配置已完成！现在可以开始翻译文档了。")
        self.accept()

    def _save_step1_keys(self) -> None:
        if self._ds_key.text().strip():
            self._encryption.encrypt_api_key("deepseek", self._ds_key.text().strip())
        if self._dl_key.text().strip():
            self._encryption.encrypt_api_key("deepl", self._dl_key.text().strip())

    def _mark_initialized(self) -> None:
        db = get_db()
        db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            ("app_initialized", "1"),
        )
        db.commit()

    def _open_model_manager(self) -> None:
        from app.gui.model_manager import ModelManagerDialog
        dlg = ModelManagerDialog(self)
        dlg.exec()

    def _check_paddleocr(self) -> None:
        try:
            from paddleocr import PaddleOCR
            self._ocr_status.setText("PaddleOCR: ✅ 已安装")
            self._ocr_status.setStyleSheet("color: green;")
            self._install_ocr_btn.setEnabled(False)
        except ImportError:
            self._ocr_status.setText("PaddleOCR: ❌ 未安装")
            self._ocr_status.setStyleSheet("color: #e65100;")

    def _install_paddleocr(self) -> None:
        import subprocess
        import sys

        self._install_ocr_btn.setEnabled(False)
        self._ocr_bar.setVisible(True)
        self._ocr_bar.setRange(0, 0)  # indeterminate
        self._ocr_status.setText("正在安装 PaddleOCR，请稍候...")

        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "paddlepaddle", "paddleocr"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self._ocr_bar.setRange(0, 100)
            self._ocr_bar.setValue(100)
            self._ocr_status.setText("PaddleOCR: ✅ 安装成功")
            self._ocr_status.setStyleSheet("color: green;")
        except Exception as e:
            self._ocr_bar.setVisible(False)
            self._ocr_status.setText(f"PaddleOCR: ❌ 安装失败 - {e}")
            self._ocr_status.setStyleSheet("color: red;")
            self._install_ocr_btn.setEnabled(True)

    @staticmethod
    def is_first_run() -> bool:
        """检测是否首次运行（settings 表中无配置记录）。"""
        db = get_db()
        row = db.execute("SELECT COUNT(*) FROM settings").fetchone()
        return row[0] == 0
