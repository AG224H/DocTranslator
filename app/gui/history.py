"""
历史记录 (HistoryDialog)
- 显示历史翻译任务列表（文件名、时间、引擎、状态、输出路径）
- 操作：打开输出文件、打开所在文件夹、删除记录
"""

import os
from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableWidget,
    QTableWidgetItem, QPushButton, QLabel, QHeaderView,
    QMessageBox,
)
from PyQt6.QtCore import Qt

from app.db.database import get_db


STATUS_LABELS = {
    "done": "✅ 完成",
    "running": "⏳ 运行中",
    "paused": "⏸ 已暂停",
    "error": "❌ 失败",
    "cancelled": "🚫 已取消",
}


class HistoryDialog(QDialog):
    """翻译历史记录对话框。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("翻译历史")
        self.setMinimumSize(820, 460)

        layout = QVBoxLayout(self)

        title = QLabel("翻译历史记录")
        title.setStyleSheet("font-size: 14px; font-weight: bold;")
        layout.addWidget(title)

        self._table = QTableWidget()
        self._table.setColumnCount(7)
        self._table.setHorizontalHeaderLabels([
            "时间", "文件名", "类型", "引擎", "源→目标", "状态", "输出路径"
        ])
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setColumnHidden(6, False)
        layout.addWidget(self._table)

        # 操作按钮
        btn_layout = QHBoxLayout()
        self._open_btn = QPushButton("打开输出文件")
        self._open_btn.clicked.connect(self._on_open_file)
        btn_layout.addWidget(self._open_btn)

        self._folder_btn = QPushButton("打开所在文件夹")
        self._folder_btn.clicked.connect(self._on_open_folder)
        btn_layout.addWidget(self._folder_btn)

        self._delete_btn = QPushButton("删除记录")
        self._delete_btn.clicked.connect(self._on_delete)
        btn_layout.addWidget(self._delete_btn)

        btn_layout.addStretch()

        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self._load_history)
        btn_layout.addWidget(refresh_btn)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

        self._load_history()

    def _load_history(self) -> None:
        db = get_db()
        rows = db.execute(
            "SELECT id, created_at, file_path, file_type, translate_engine, "
            "src_lang, tgt_lang, status, output_path "
            "FROM tasks ORDER BY created_at DESC LIMIT 100"
        ).fetchall()

        self._table.setRowCount(len(rows))
        self._task_ids: list[str] = []

        for i, row in enumerate(rows):
            task_id = row[0] or ""
            self._task_ids.append(task_id)

            created_at = (row[1] or "")[:19]  # YYYY-MM-DD HH:MM:SS
            file_name = row[2].split("/")[-1].split("\\")[-1] if row[2] else ""
            file_type = row[3] or ""
            engine = row[4] or ""
            langs = f"{row[5] or ''} → {row[6] or ''}"
            status = STATUS_LABELS.get(row[7], row[7] or "")
            output = row[8] or ""

            self._table.setItem(i, 0, QTableWidgetItem(created_at))
            self._table.setItem(i, 1, QTableWidgetItem(file_name))
            self._table.setItem(i, 2, QTableWidgetItem(file_type))
            self._table.setItem(i, 3, QTableWidgetItem(engine))
            self._table.setItem(i, 4, QTableWidgetItem(langs))
            self._table.setItem(i, 5, QTableWidgetItem(status))
            self._table.setItem(i, 6, QTableWidgetItem(output))

    def _get_selected_output(self) -> str:
        rows = set()
        for idx in self._table.selectedIndexes():
            rows.add(idx.row())
        if len(rows) != 1:
            QMessageBox.information(self, "提示", "请先选择一条记录。")
            return ""
        row = next(iter(rows))
        item = self._table.item(row, 6)
        return item.text() if item else ""

    def _get_selected_task_id(self) -> str:
        rows = set()
        for idx in self._table.selectedIndexes():
            rows.add(idx.row())
        if len(rows) != 1:
            return ""
        row = next(iter(rows))
        return self._task_ids[row] if row < len(self._task_ids) else ""

    def _on_open_file(self) -> None:
        output_path = self._get_selected_output()
        if not output_path:
            return
        if not os.path.exists(output_path):
            QMessageBox.warning(self, "文件不存在", f"输出文件不存在:\n{output_path}")
            return
        os.startfile(output_path)

    def _on_open_folder(self) -> None:
        output_path = self._get_selected_output()
        if not output_path:
            return
        folder = str(Path(output_path).parent) if output_path else ""
        if folder and os.path.isdir(folder):
            os.startfile(folder)
        elif output_path and os.path.exists(output_path):
            os.startfile(str(Path(output_path).parent))
        else:
            QMessageBox.warning(self, "路径不存在", "输出路径不存在。")

    def _on_delete(self) -> None:
        task_id = self._get_selected_task_id()
        if not task_id:
            QMessageBox.information(self, "提示", "请先选择要删除的记录。")
            return
        reply = QMessageBox.question(
            self, "确认删除",
            "确定要删除此翻译记录吗？此操作不可撤销，但不会删除输出文件。",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        db = get_db()
        db.execute("DELETE FROM task_segments WHERE task_id = ?", (task_id,))
        db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        db.commit()
        self._load_history()
