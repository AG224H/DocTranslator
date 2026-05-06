"""
模型管理页 (ModelManagerDialog)
- 展示翻译模型 (llm) / OCR 模型列表
- 每模型显示：参数量、体积、参考推理速度、下载状态
- 下载 / 删除按钮，进度条引导下载
- 显示磁盘已用/可用空间
- 自动检测 GPU 可用显存与物理内存
"""

import os
import shutil
import threading
from pathlib import Path
from typing import Optional

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QProgressBar, QTableWidget, QTableWidgetItem, QHeaderView,
    QMessageBox, QGroupBox, QTabWidget, QWidget, QFormLayout,
)
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot, QThread
from PyQt6.QtGui import QFont

from app.engines.llama_cpp import get_model_dir, get_model_profiles


def _format_size(mb: int) -> str:
    if mb >= 1024:
        return f"{mb / 1024:.1f} GB"
    return f"{mb} MB"


def _get_disk_info(path: Path) -> tuple[int, int]:
    """返回 (可用MB, 总MB)。"""
    try:
        import shutil as sh
        usage = sh.disk_usage(path)
        return usage.free // (1024 * 1024), usage.total // (1024 * 1024)
    except Exception:
        return 0, 0


def _detect_gpu_info() -> str:
    """检测 GPU 信息字符串。"""
    try:
        import torch
        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            mem = torch.cuda.get_device_properties(0).total_memory // (1024 * 1024)
            return f"{name} ({mem} MB)"
    except ImportError:
        pass
    return "未检测到 CUDA GPU"


def _detect_system_ram() -> str:
    """检测系统内存信息字符串。"""
    try:
        import psutil
        mem = psutil.virtual_memory()
        return f"可用 {mem.available // (1024 * 1024)} MB / 总计 {mem.total // (1024 * 1024)} MB"
    except ImportError:
        return "未安装 psutil，无法检测"


class DownloadThread(QThread):
    """模型下载后台线程。"""
    progress_updated = pyqtSignal(int, str)  # (percentage, status_text)
    download_finished = pyqtSignal(bool, str)  # (success, message)

    def __init__(self, url: str, dest_path: str) -> None:
        super().__init__()
        self.url = url
        self.dest_path = dest_path

    def run(self) -> None:
        try:
            import requests
            dest = Path(self.dest_path)
            dest.parent.mkdir(parents=True, exist_ok=True)

            resp = requests.get(self.url, stream=True, timeout=30)
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0

            with open(dest, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = int(downloaded * 100 / total)
                            self.progress_updated.emit(pct, f"下载中... {_format_size(downloaded // (1024 * 1024))} / {_format_size(total // (1024 * 1024))}")

            self.progress_updated.emit(100, "下载完成")
            self.download_finished.emit(True, f"模型已保存到 {dest}")
        except Exception as e:
            self.download_finished.emit(False, str(e))


class ModelManagerDialog(QDialog):
    """模型管理对话框。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("模型管理")
        self.setMinimumSize(700, 520)
        self._model_dir = get_model_dir()
        self._download_thread: Optional[DownloadThread] = None

        self._setup_ui()
        self._refresh()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        # 系统信息
        info_group = QGroupBox("系统信息")
        info_layout = QFormLayout(info_group)
        info_layout.addRow("GPU:", QLabel(_detect_gpu_info()))
        info_layout.addRow("内存:", QLabel(_detect_system_ram()))
        free_mb, total_mb = _get_disk_info(self._model_dir)
        info_layout.addRow("磁盘:", QLabel(f"可用 {_format_size(free_mb)} / 总计 {_format_size(total_mb)}"))
        layout.addWidget(info_group)

        # Tab: LLM / 多模态 / OCR
        tabs = QTabWidget()
        layout.addWidget(tabs)

        self._llm_tab = self._create_model_tab("llm", get_model_profiles())
        self._ocr_tab = self._create_model_tab("ocr", [
            {"name": "PaddleOCR (本地)", "size_gb": 0.1, "speed": "快",
             "url": "", "description": "PaddleOCR 轻量模型，pip install paddleocr 即用。无需额外下载。"},
            {"name": "GLM-OCR (本地)", "size_gb": 1.5, "speed": "中等",
             "url": "", "description": "智谱 GLM OCR 本地模型（待发布）。"},
        ])

        tabs.addTab(self._llm_tab, "翻译模型 (LLM)")
        tabs.addTab(self._ocr_tab, "OCR 模型")

        # 下载进度条
        self._progress_bar = QProgressBar()
        self._progress_bar.setVisible(False)
        layout.addWidget(self._progress_bar)

        self._progress_label = QLabel("")
        self._progress_label.setVisible(False)
        layout.addWidget(self._progress_label)

        # 关闭按钮
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

    def _create_model_tab(self, model_type: str, profiles: list[dict]) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 8, 0, 0)

        table = QTableWidget()
        table.setColumnCount(5)
        table.setHorizontalHeaderLabels(["模型名称", "大小", "速度", "状态", "操作"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(4, 160)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setObjectName(f"table_{model_type}")

        for row_idx, profile in enumerate(profiles):
            table.insertRow(row_idx)
            table.setItem(row_idx, 0, QTableWidgetItem(profile.get("name", "")))
            size_gb = profile.get("size_gb", 0)
            table.setItem(row_idx, 1, QTableWidgetItem(f"{size_gb:.1f} GB" if size_gb else "-"))
            table.setItem(row_idx, 2, QTableWidgetItem(profile.get("speed", "-")))
            table.setItem(row_idx, 3, QTableWidgetItem("检查中..."))

            btn_widget = QWidget()
            btn_layout = QHBoxLayout(btn_widget)
            btn_layout.setContentsMargins(4, 2, 4, 2)
            btn_layout.setSpacing(4)

            download_btn = QPushButton("下载")
            download_btn.setFixedWidth(60)
            url = profile.get("url", "")
            if not url:
                download_btn.setEnabled(False)
                download_btn.setText("pip")
            download_btn.clicked.connect(
                lambda checked, u=url, p=profile, t=model_type: self._on_download(u, p, t)
            )
            btn_layout.addWidget(download_btn)

            delete_btn = QPushButton("删除")
            delete_btn.setFixedWidth(60)
            delete_btn.clicked.connect(
                lambda checked, p=profile, t=model_type: self._on_delete(p, t)
            )
            btn_layout.addWidget(delete_btn)

            table.setCellWidget(row_idx, 4, btn_widget)

        layout.addWidget(table)
        return w

    def _refresh(self) -> None:
        """刷新所有模型的下载状态。"""
        for model_type in ("llm", "ocr"):
            table = self.findChild(QTableWidget, f"table_{model_type}")
            if table is None:
                continue
            for row in range(table.rowCount()):
                name_item = table.item(row, 0)
                if name_item is None:
                    continue
                name = name_item.text()
                installed = self._is_model_installed(name, model_type)
                status_text = "已下载" if installed else "未下载"
                status_item = QTableWidgetItem(status_text)
                if installed:
                    status_item.setForeground(Qt.GlobalColor.darkGreen)
                table.setItem(row, 3, status_item)

    def _is_model_installed(self, model_name: str, model_type: str) -> bool:
        """检查模型是否已下载到本地。"""
        dir_map = {"llm": "llm", "ocr": "ocr"}
        sub_dir = dir_map.get(model_type, model_type)
        target_dir = self._model_dir / sub_dir
        if not target_dir.exists():
            return False
        # 检查是否有匹配的 .gguf 或模型文件
        base = model_name.split("(")[0].strip().lower().replace(" ", "-").replace(".", "-")
        for f in target_dir.iterdir():
            if f.suffix.lower() in (".gguf", ".bin", ".pt", ".onnx") and base[:10] in f.name.lower():
                return True
        return any(f.suffix.lower() in (".gguf", ".bin") for f in target_dir.iterdir())

    def _on_download(self, url: str, profile: dict, model_type: str) -> None:
        if not url:
            QMessageBox.information(self, "提示", "此模型通过 pip 安装，请使用命令行安装对应包。")
            return

        model_name = profile.get("name", "model")
        dir_map = {"llm": "llm", "ocr": "ocr"}
        sub_dir = dir_map.get(model_type, model_type)
        dest = self._model_dir / sub_dir / f"{model_name.split('(')[0].strip().replace(' ', '_')}.gguf"

        reply = QMessageBox.question(
            self, "确认下载",
            f"即将下载 {model_name}\n"
            f"大小: {profile.get('size_gb', '?')} GB\n"
            f"保存到: {dest}\n\n确认下载?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._progress_bar.setVisible(True)
        self._progress_bar.setValue(0)
        self._progress_label.setVisible(True)
        self._progress_label.setText("准备下载...")

        self._download_thread = DownloadThread(url, str(dest))
        self._download_thread.progress_updated.connect(self._on_progress)
        self._download_thread.download_finished.connect(self._on_download_finished)
        self._download_thread.start()

    def _on_delete(self, profile: dict, model_type: str) -> None:
        model_name = profile.get("name", "model")
        dir_map = {"llm": "llm", "ocr": "ocr"}
        sub_dir = dir_map.get(model_type, model_type)
        target_dir = self._model_dir / sub_dir

        if not target_dir.exists() or not any(target_dir.iterdir()):
            QMessageBox.information(self, "提示", f"未找到 {model_name} 的本地文件。")
            return

        reply = QMessageBox.question(
            self, "确认删除", f"确定要删除 {model_name} 的本地文件吗？"
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        base = model_name.split("(")[0].strip().lower().replace(" ", "-").replace(".", "-")
        deleted = 0
        for f in list(target_dir.iterdir()):
            if base[:10] in f.name.lower():
                os.remove(f)
                deleted += 1

        if deleted > 0:
            QMessageBox.information(self, "已删除", f"已删除 {deleted} 个文件。")
        else:
            QMessageBox.information(self, "提示", "未找到匹配的文件。")
        self._refresh()

    @pyqtSlot(int, str)
    def _on_progress(self, pct: int, status: str) -> None:
        self._progress_bar.setValue(pct)
        self._progress_label.setText(status)

    @pyqtSlot(bool, str)
    def _on_download_finished(self, success: bool, message: str) -> None:
        self._progress_bar.setVisible(False)
        self._progress_label.setVisible(False)
        if success:
            QMessageBox.information(self, "下载完成", message)
            self._refresh()
        else:
            QMessageBox.warning(self, "下载失败", f"下载失败: {message}")
