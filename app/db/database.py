"""
数据库连接管理 (Database)
- SQLite 连接池（单连接 + WAL 模式）
- Schema 自动迁移
- 提供 get_db() 工厂函数
"""

import sqlite3
import os
from pathlib import Path
from threading import Lock

# 应用数据目录：%APPDATA%/DocTranslator
DATA_DIR = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "DocTranslator"
DB_PATH = DATA_DIR / "data.db"

_conn: sqlite3.Connection | None = None
_lock = Lock()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tasks (
    id              TEXT PRIMARY KEY,
    file_path       TEXT NOT NULL,
    file_type       TEXT NOT NULL,
    pdf_mode        TEXT,
    status          TEXT NOT NULL DEFAULT 'pending',
    translate_engine TEXT NOT NULL,
    ocr_engine      TEXT,
    src_lang        TEXT NOT NULL,
    tgt_lang        TEXT NOT NULL,
    output_mode     TEXT NOT NULL DEFAULT 'target_only',
    bilingual_style TEXT DEFAULT 'vertical',
    image_strategy  TEXT DEFAULT 'auto',
    total_segs      INTEGER DEFAULT 0,
    done_segs       INTEGER DEFAULT 0,
    output_path     TEXT,
    error_log       TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    updated_at      TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tm_memory (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    src_lang    TEXT NOT NULL,
    tgt_lang    TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    source      BLOB NOT NULL,
    target      BLOB NOT NULL,
    prev_hash   TEXT,
    next_hash   TEXT,
    engine      TEXT,
    hit_count   INTEGER DEFAULT 1,
    last_used   TEXT DEFAULT (datetime('now')),
    created_at  TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_tm_hash ON tm_memory(src_lang, tgt_lang, source_hash);
CREATE INDEX IF NOT EXISTS idx_tm_last_used ON tm_memory(last_used);

CREATE TABLE IF NOT EXISTS glossary (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    src_lang    TEXT NOT NULL,
    tgt_lang    TEXT NOT NULL,
    source_term TEXT NOT NULL,
    target_term TEXT NOT NULL,
    note        TEXT
);

CREATE TABLE IF NOT EXISTS model_registry (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    model_type   TEXT NOT NULL,
    engine       TEXT NOT NULL,
    model_name   TEXT NOT NULL,
    model_path   TEXT NOT NULL,
    size_gb      REAL,
    speed_ref    TEXT,
    downloaded   INTEGER DEFAULT 0,
    created_at   TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_segments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     TEXT NOT NULL,
    seg_index   INTEGER NOT NULL,
    source_text TEXT NOT NULL,
    target_text TEXT,
    status      TEXT DEFAULT 'pending',
    tm_match    INTEGER DEFAULT 0,
    FOREIGN KEY (task_id) REFERENCES tasks(id)
);
CREATE INDEX IF NOT EXISTS idx_ts_task ON task_segments(task_id, seg_index);

CREATE TABLE IF NOT EXISTS key_store (
    id    TEXT PRIMARY KEY,
    value BLOB NOT NULL
);
"""


def get_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def get_db() -> sqlite3.Connection:
    global _conn
    if _conn is not None:
        return _conn
    with _lock:
        if _conn is not None:
            return _conn
        get_data_dir()
        _conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _conn.executescript(SCHEMA_SQL)
        _conn.commit()
    return _conn


def close_db() -> None:
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
            _conn = None


# ─── 单实例文件锁 ──────────────────────────────────────────

_lock_file = None
_LOCK_PATH = DATA_DIR / "instance.lock"


def acquire_lock() -> bool:
    """尝试获取单实例文件锁。返回 True 表示成功获取。"""
    global _lock_file
    try:
        _lock_file = open(_LOCK_PATH, "w")
        try:
            import portalocker
            portalocker.lock(_lock_file, portalocker.LockFlags.EXCLUSIVE | portalocker.LockFlags.NON_BLOCKING)
        except ImportError:
            # portalocker 未安装，退化为简单文件存在检查
            import msvcrt
            msvcrt.locking(_lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except (IOError, OSError):
        return False


def release_lock() -> None:
    """释放单实例文件锁。"""
    global _lock_file
    if _lock_file is not None:
        try:
            import portalocker
            portalocker.unlock(_lock_file)
        except ImportError:
            pass
        except Exception:
            pass
        try:
            _lock_file.close()
        except Exception:
            pass
        _lock_file = None
        try:
            _LOCK_PATH.unlink()
        except OSError:
            pass


def confirm_wal(db_conn=None) -> bool:
    """确认 SQLite WAL 模式是否已启用。"""
    conn = db_conn or get_db()
    row = conn.execute("PRAGMA journal_mode").fetchone()
    return row is not None and row[0].lower() == "wal"
