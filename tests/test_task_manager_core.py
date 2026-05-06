"""Tests for TaskManager — unit-testable methods (setters, output paths, notifications)."""

import os
import tempfile
from pathlib import Path

import pytest

from app.core.task_manager import TaskManager


@pytest.fixture
def tmgr():
    return TaskManager()


# ---------------------------------------------------------------------------
# Properties and setters
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestTaskManagerInit:
    def test_initial_state(self, tmgr):
        assert tmgr.current_task_id is None
        assert tmgr._engine is None
        assert tmgr._queue is None
        assert tmgr._progress_callbacks == []
        assert tmgr._completion_callbacks == []

    def test_set_engine(self, tmgr):
        class FakeEngine:
            name = "test"
        engine = FakeEngine()
        tmgr.set_engine(engine)
        assert tmgr._engine is engine

    def test_set_ocr_engine(self, tmgr):
        class FakeOcr:
            name = "paddle"
        ocr = FakeOcr()
        tmgr.set_ocr_engine(ocr)
        assert tmgr._ocr_engine is ocr

    def test_set_image_strategy(self, tmgr):
        tmgr.set_image_strategy("all")
        assert tmgr._image_strategy == "all"

    def test_on_progress(self, tmgr):
        calls = []
        tmgr.on_progress(lambda d, t, p: calls.append((d, t, p)))
        tmgr._notify_progress(5, 10, "ok")
        assert calls == [(5, 10, "ok")]

    def test_on_completion(self, tmgr):
        calls = []
        tmgr.on_completion(lambda s, e: calls.append((s, e)))
        for cb in tmgr._completion_callbacks:
            cb(True, None)
        assert calls == [(True, None)]

    def test_notify_status(self, tmgr):
        calls = []
        tmgr.on_progress(lambda d, t, p: calls.append(p))
        tmgr._notify_status("processing...")
        assert "processing..." in calls


# ---------------------------------------------------------------------------
# Output path helper methods
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestOutputPaths:
    def test_make_output_path_target_only(self):
        mgr = TaskManager()
        path = mgr._make_output_path("/some/dir/doc.pdf", "zh", "target_only")
        assert "_zh" in path
        assert path.endswith(".docx")
        assert "translated" in path

    def test_make_output_path_bilingual(self):
        mgr = TaskManager()
        path = mgr._make_output_path("/some/dir/doc.pdf", "zh", "bilingual")
        assert "_bilingual" in path
        assert path.endswith(".docx")

    def test_make_docx_output_path_target_only(self):
        mgr = TaskManager()
        path = mgr._make_docx_output_path("/f/doc.docx", "fr", "target_only", "vertical")
        assert path.endswith("_fr.docx")
        assert "translated" in path

    def test_make_docx_output_path_bilingual(self):
        mgr = TaskManager()
        path = mgr._make_docx_output_path("/f/doc.docx", "fr", "bilingual", "vertical")
        assert path.endswith("_bilingual.docx")

    def test_make_xlsx_output_path_target_only(self):
        mgr = TaskManager()
        path = mgr._make_xlsx_output_path("/f/data.xlsx", "de", "target_only", "vertical")
        assert path.endswith("_de.xlsx")

    def test_make_xlsx_output_path_bilingual(self):
        mgr = TaskManager()
        path = mgr._make_xlsx_output_path("/f/data.xlsx", "de", "bilingual", "vertical")
        assert path.endswith("_bilingual.xlsx")


# ---------------------------------------------------------------------------
# export_segments — delegates to exporter
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExportSegments:
    def test_target_only_delegates(self):
        mgr = TaskManager()
        exporter = FakeExporter()
        mgr._export_segments(exporter, [], "target_only", "vertical")
        assert exporter.called == "export_target_only"

    def test_side_by_side_delegates(self):
        mgr = TaskManager()
        exporter = FakeExporter()
        mgr._export_segments(exporter, [], "bilingual", "side_by_side")
        assert exporter.called == "export_bilingual_side_by_side"

    def test_bilingual_vertical_default(self):
        mgr = TaskManager()
        exporter = FakeExporter()
        mgr._export_segments(exporter, [], "bilingual", "vertical")
        assert exporter.called == "export_bilingual_vertical"


class FakeExporter:
    def __init__(self):
        self.called = ""

    def export_target_only(self, results):
        self.called = "export_target_only"

    def export_bilingual_side_by_side(self, results):
        self.called = "export_bilingual_side_by_side"

    def export_bilingual_vertical(self, results):
        self.called = "export_bilingual_vertical"

    def export_complex_layout_notice(self, msg):
        pass


# ---------------------------------------------------------------------------
# _get_engine_api_key
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestGetEngineApiKey:
    def test_from_engine_instance(self, tmgr):
        class FakeEngine:
            name = "deepseek"
            api_key = "sk-engine-key"
        tmgr.set_engine(FakeEngine())
        assert tmgr._get_engine_api_key("deepseek") == "sk-engine-key"

    def test_fallback_to_none_when_no_fernet(self, tmgr):
        import sqlite3
        from app.core.encryption import EncryptionService
        from unittest.mock import patch
        conn = sqlite3.connect(":memory:")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS key_store (id TEXT PRIMARY KEY, value BLOB NOT NULL);
        """)
        EncryptionService._instance = None
        EncryptionService._fernet = None
        with patch("app.db.database.get_db", return_value=conn):
            with patch("app.core.task_manager.get_db", return_value=conn):
                assert tmgr._get_engine_api_key("nonexistent") is None

    def test_no_engine_no_key(self, tmgr):
        assert tmgr._get_engine_api_key("any") is None


# ---------------------------------------------------------------------------
# start_translation — engine not set
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestStartTranslation:
    def test_no_engine_raises(self, tmgr):
        with pytest.raises(RuntimeError, match="未设置翻译引擎"):
            tmgr.start_translation("/f/test.pdf")
