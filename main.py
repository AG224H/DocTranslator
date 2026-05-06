"""
DocTranslator — 本地文档翻译工具
入口模块：初始化 GUI 应用、数据库、单实例锁，启动主窗口。
"""

import sys
import os
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "windows:darkmode=0"

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt

from app.db.database import get_db, close_db, DATA_DIR, acquire_lock, release_lock, confirm_wal
from app.core.encryption import EncryptionService


def main() -> None:
    # 确保数据目录存在
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # 单实例文件锁
    if not acquire_lock():
        # 启动 QApplication 仅用于弹窗
        app = QApplication(sys.argv[:1])  # minimal app for message box
        QMessageBox.critical(
            None, "DocTranslator",
            "DocTranslator 已在运行中。同一时间只能运行一个实例。\n"
            "请关闭其他 DocTranslator 窗口后重试。"
        )
        sys.exit(1)

    # 初始化数据库
    db = get_db()

    # 确认 WAL 模式
    wal_ok = confirm_wal(db)
    if not wal_ok:
        # WAL 模式对恢复中断任务至关重要，尝试启用
        db.execute("PRAGMA journal_mode=WAL")
        db.commit()

    # 清理过期任务（running 超过 10 分钟的标记为 paused）
    from app.core.task_manager import TaskManager
    TaskManager.cleanup_stale_tasks()

    # 初始化加密服务
    enc = EncryptionService.instance()
    enc.initialize(db)

    # 启动 Qt 应用
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("DocTranslator")
    app.setOrganizationName("DocTranslator")

    # 设置全局字体
    from PyQt6.QtGui import QFont
    font = QFont("Microsoft YaHei", 9)
    app.setFont(font)

    # 启动主窗口
    from app.gui.main_window import MainWindow
    window = MainWindow()
    window.show()

    exit_code = app.exec()

    # 清理
    close_db()
    release_lock()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
