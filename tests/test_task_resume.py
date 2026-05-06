"""
TaskManager 断点续译与审校编辑器集成测试
- get_unfinished_tasks / cleanup_stale_tasks
- get_segments_for_editor
- resume_task 流程
"""

import os
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.task_manager import TaskManager
from app.db.database import get_db, DATA_DIR
from app.parsers.segment_merger import MergedSegment


@pytest.fixture(autouse=True)
def _override_db_path(tmp_path, monkeypatch):
    """将测试期间的数据库路径重定向到临时目录。"""
    test_db = tmp_path / "test_data"
    test_db.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.db.database.DATA_DIR", test_db)
    monkeypatch.setattr("app.db.database.DB_PATH", test_db / "data.db")
    # 重置全局连接
    monkeypatch.setattr("app.db.database._conn", None)
    yield
    # 清理
    import app.db.database as db_mod
    db_mod.close_db()
    db_mod._conn = None


def _seed_tasks(db):
    """在测试库中写入种子数据。"""
    # Use SQLite datetime() to generate UTC timestamps that are correct relative to now
    stale = db.execute("SELECT datetime('now', '-30 minutes')").fetchone()[0]
    now = db.execute("SELECT datetime('now')").fetchone()[0]
    db.executescript(f"""
        INSERT INTO tasks (id, file_path, file_type, status, translate_engine,
                           src_lang, tgt_lang, done_segs, total_segs,
                           created_at, updated_at)
        VALUES ('t1', 'test1.pdf', 'pdf', 'running', 'deepseek',
                'en', 'zh', 5, 20, '{now}', '{now}');

        INSERT INTO tasks (id, file_path, file_type, status, translate_engine,
                           src_lang, tgt_lang, done_segs, total_segs,
                           created_at, updated_at)
        VALUES ('t2', 'test2.pdf', 'pdf', 'paused', 'deepl',
                'en', 'zh', 3, 10, '{now}', '{now}');

        INSERT INTO tasks (id, file_path, file_type, status, translate_engine,
                           src_lang, tgt_lang, done_segs, total_segs,
                           created_at, updated_at)
        VALUES ('t3', 'test3.pdf', 'pdf', 'running', 'qwen',
                'en', 'zh', 8, 15, '{stale}', '{stale}');

        INSERT INTO tasks (id, file_path, file_type, status, translate_engine,
                           src_lang, tgt_lang, done_segs, total_segs,
                           created_at, updated_at)
        VALUES ('t4', 'test4.pdf', 'pdf', 'done', 'deepseek',
                'en', 'zh', 30, 30, '{now}', '{now}');

        INSERT INTO task_segments (task_id, seg_index, source_text, target_text, status)
        VALUES ('t4', 0, 'Hello world', '你好世界', 'done');

        INSERT INTO task_segments (task_id, seg_index, source_text, target_text, status)
        VALUES ('t4', 1, 'Good morning', '早上好', 'done');

        INSERT INTO task_segments (task_id, seg_index, source_text, target_text, status)
        VALUES ('t4', 2, 'Thank you', '谢谢你', 'done');
    """)
    db.commit()  # Ensure seeds are committed for subsequent queries


@pytest.mark.unit
class TestUnfinishedTasks:
    """get_unfinished_tasks / cleanup_stale_tasks 单元测试。"""

    def test_get_unfinished_returns_paused_and_running(self, _override_db_path):
        db = get_db()
        _seed_tasks(db)
        unfinished = TaskManager.get_unfinished_tasks()
        ids = {t["id"] for t in unfinished}
        assert "t1" in ids  # running (fresh)
        assert "t2" in ids  # paused
        assert "t3" in ids  # running (stale — not cleaned yet)
        assert "t4" not in ids  # done

    def test_cleanup_stale_marks_old_running_as_paused(self, _override_db_path):
        db = get_db()
        _seed_tasks(db)
        count = TaskManager.cleanup_stale_tasks()
        # t3 is stale running, should become paused
        assert count >= 1

        # Verify t3 is now paused
        row = db.execute(
            "SELECT status FROM tasks WHERE id = 't3'"
        ).fetchone()
        assert row[0] == "paused"

    def test_get_unfinished_excludes_done_and_cancelled(self, _override_db_path):
        db = get_db()
        _seed_tasks(db)
        unfinished = TaskManager.get_unfinished_tasks()
        statuses = {t["status"] for t in unfinished}
        assert "done" not in statuses


@pytest.mark.unit
class TestSegmentsForEditor:
    """get_segments_for_editor 单元测试。"""

    def test_loads_segments_ordered(self, _override_db_path):
        db = get_db()
        _seed_tasks(db)

        tm = TaskManager()
        segments = tm.get_segments_for_editor("t4")
        assert len(segments) == 3
        assert segments[0][0].text == "Hello world"
        assert segments[0][1] == "你好世界"
        assert segments[1][0].text == "Good morning"
        assert segments[1][1] == "早上好"
        assert segments[2][0].text == "Thank you"
        assert segments[2][1] == "谢谢你"

    def test_returns_empty_for_unknown_task(self, _override_db_path):
        db = get_db()
        _seed_tasks(db)

        tm = TaskManager()
        segments = tm.get_segments_for_editor("nonexistent")
        assert segments == []

    def test_each_item_is_merged_segment_and_str(self, _override_db_path):
        db = get_db()
        _seed_tasks(db)

        tm = TaskManager()
        segments = tm.get_segments_for_editor("t4")
        for seg, trans in segments:
            assert isinstance(seg, MergedSegment)
            assert isinstance(trans, str)


@pytest.mark.integration
class TestResumeTaskFlow:
    """resume_task 流程测试。"""

    def test_resume_no_such_task(self, _override_db_path):
        db = get_db()
        _seed_tasks(db)

        tm = TaskManager()
        ok, err = tm.resume_task("nonexistent")
        assert not ok
        assert "未找到" in err

    def test_resume_without_engine_fails(self, _override_db_path):
        db = get_db()
        _seed_tasks(db)

        tm = TaskManager()
        ok, err = tm.resume_task("t2")  # paused task exists
        assert not ok
        assert "引擎" in err


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
