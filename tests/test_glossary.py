"""
GlossaryManager tests.
- CRUD operations
- CSV import/export
- find_matching_terms
"""

import tempfile

import pytest

from app.core.glossary_manager import GlossaryManager


@pytest.fixture(autouse=True)
def _override_db(tmp_path, monkeypatch):
    """Redirect database to temporary directory."""
    test_db = tmp_path / "test_data"
    test_db.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.db.database.DATA_DIR", test_db)
    monkeypatch.setattr("app.db.database.DB_PATH", test_db / "data.db")
    monkeypatch.setattr("app.db.database._conn", None)
    yield
    import app.db.database as db_mod
    db_mod.close_db()
    db_mod._conn = None


@pytest.mark.unit
class TestGlossaryCRUD:
    """CRUD operation tests."""

    def test_add_and_list(self, _override_db):
        mgr = GlossaryManager()
        mgr.add_term("neural network", "neural network translation", src_lang="en", tgt_lang="zh")
        terms = mgr.list_terms()
        assert len(terms) == 1
        assert terms[0]["source_term"] == "neural network"
        assert terms[0]["target_term"] == "neural network translation"

    def test_add_multiple_and_filter(self, _override_db):
        mgr = GlossaryManager()
        mgr.add_term("hello", "hello_zh", src_lang="en", tgt_lang="zh")
        mgr.add_term("guten tag", "hello_zh", src_lang="de", tgt_lang="zh")
        en_terms = mgr.list_terms(src_lang="en")
        assert len(en_terms) == 1
        de_terms = mgr.list_terms(src_lang="de")
        assert len(de_terms) == 1

    def test_update(self, _override_db):
        mgr = GlossaryManager()
        tid = mgr.add_term("test", "test_zh")
        mgr.update_term(tid, target_term="test_zh_updated")
        term = mgr.get_term(tid)
        assert term["target_term"] == "test_zh_updated"

    def test_delete(self, _override_db):
        mgr = GlossaryManager()
        tid = mgr.add_term("delete me", "delete_zh")
        assert mgr.delete_term(tid) is True
        assert mgr.get_term(tid) is None

    def test_search(self, _override_db):
        mgr = GlossaryManager()
        mgr.add_term("machine learning", "ml_zh")
        mgr.add_term("deep learning", "dl_zh")
        mgr.add_term("unrelated", "unrelated_zh")
        results = mgr.list_terms(search="learning")
        assert len(results) == 2

    def test_delete_nonexistent(self, _override_db):
        mgr = GlossaryManager()
        assert mgr.delete_term(99999) is False


@pytest.mark.unit
class TestGlossaryCSV:
    """CSV import/export tests."""

    def test_import_csv(self, _override_db, tmp_path):
        csv_path = tmp_path / "test.csv"
        csv_path.write_text(
            "source_term,target_term,note\n"
            "algorithm,algorithm_zh,computation\n"
            "database,database_zh,storage\n"
            "API,API,\n",
            encoding="utf-8",
        )
        mgr = GlossaryManager()
        imported, skipped = mgr.import_csv(str(csv_path))
        assert imported == 3
        assert skipped == 0
        terms = mgr.list_terms()
        assert len(terms) == 3

    def test_export_csv(self, _override_db, tmp_path):
        mgr = GlossaryManager()
        mgr.add_term("hello", "hello_zh")
        mgr.add_term("world", "world_zh")
        csv_path = tmp_path / "export.csv"
        count = mgr.export_csv(str(csv_path))
        assert count == 2
        content = csv_path.read_text(encoding="utf-8")
        assert "hello" in content
        assert "hello_zh" in content

    def test_export_csv_string(self, _override_db):
        mgr = GlossaryManager()
        mgr.add_term("test", "test_zh")
        csv_str = mgr.export_csv_string()
        assert "test" in csv_str
        assert "test_zh" in csv_str

    def test_import_skip_invalid(self, _override_db, tmp_path):
        csv_path = tmp_path / "bad.csv"
        csv_path.write_text(
            "source_term,target_term,note\n"
            ",,empty\n"
            "good,good_zh,\n",
            encoding="utf-8",
        )
        mgr = GlossaryManager()
        imported, skipped = mgr.import_csv(str(csv_path))
        assert imported == 1
        assert skipped == 1


@pytest.mark.unit
class TestGlossaryMatching:
    """Term matching and dictionary building tests."""

    def test_find_matching_terms(self, _override_db):
        mgr = GlossaryManager()
        mgr.add_term("neural network", "nn_zh")
        mgr.add_term("deep learning", "dl_zh")
        matched = mgr.find_matching_terms(
            "Neural network and deep learning are important.",
            src_lang="en", tgt_lang="zh",
        )
        assert len(matched) == 2

    def test_find_no_match(self, _override_db):
        mgr = GlossaryManager()
        mgr.add_term("quantum", "quantum_zh")
        matched = mgr.find_matching_terms("classical mechanics")
        assert len(matched) == 0

    def test_build_glossary_dict(self, _override_db):
        mgr = GlossaryManager()
        mgr.add_term("hello", "hello_zh")
        mgr.add_term("world", "world_zh")
        gdict = mgr.build_glossary_dict()
        assert gdict == {"hello": "hello_zh", "world": "world_zh"}

    def test_stats(self, _override_db):
        mgr = GlossaryManager()
        mgr.add_term("a", "a_zh", src_lang="en", tgt_lang="zh")
        mgr.add_term("b", "b_zh", src_lang="en", tgt_lang="zh")
        mgr.add_term("c", "c_zh", src_lang="de", tgt_lang="zh")
        stats = mgr.stats()
        assert stats["total_terms"] == 3
        assert len(stats["language_pairs"]) == 2
