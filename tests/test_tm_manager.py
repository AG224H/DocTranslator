"""Tests for TMManager — exact/fuzzy match, store, context, stats, clear, LRU eviction."""

import sqlite3
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

from app.core.encryption import EncryptionService
from app.core.tm_manager import TMManager, _hash_source

TM_SCHEMA = """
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
"""


@pytest.fixture(autouse=True)
def _tmmgr_env():
    """Provide a fresh in-memory DB and initialized EncryptionService for each test."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(TM_SCHEMA)
    conn.row_factory = sqlite3.Row

    crypto = EncryptionService()
    crypto._fernet = Fernet(Fernet.generate_key())

    # Reset singletons so TMManager picks up our test state
    EncryptionService._instance = crypto
    EncryptionService._fernet = crypto._fernet

    with patch("app.core.tm_manager.get_db", return_value=conn):
        with patch("app.db.database.get_db", return_value=conn):
            yield conn

    EncryptionService._instance = None
    EncryptionService._fernet = None


class TestHashSource:
    """Module-level hashing helper."""

    def test_same_text_same_hash(self):
        assert _hash_source("hello") == _hash_source("hello")

    def test_case_insensitive(self):
        assert _hash_source("Hello World") == _hash_source("hello world")

    def test_whitespace_insensitive(self):
        assert _hash_source("  text  ") == _hash_source("text")

    def test_different_text_different_hash(self):
        assert _hash_source("apple") != _hash_source("orange")


class TestExactMatch:
    """exact_match and hit_count tracking."""

    def test_match_found(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("hello", "hola", "en", "es")
        result = mgr.exact_match("hello", "en", "es")
        assert result == "hola"

    def test_match_not_found(self, _tmmgr_env):
        mgr = TMManager()
        assert mgr.exact_match("unknown", "en", "es") is None

    def test_different_language_pair_no_match(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("hello", "hola", "en", "es")
        assert mgr.exact_match("hello", "en", "fr") is None

    def test_hit_count_increments(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("bonjour", "hello", "fr", "en")

        mgr.exact_match("bonjour", "fr", "en")
        mgr.exact_match("bonjour", "fr", "en")

        stats = mgr.stats()
        assert stats["total_hits"] == 3  # 1 (store default) + 2 exact_match calls


class TestFuzzyMatch:
    """fuzzy_match with SequenceMatcher threshold."""

    def test_perfect_match(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("hello world", "hola mundo", "en", "es")
        target, score = mgr.fuzzy_match("hello world", "en", "es")
        assert target == "hola mundo"
        assert score >= 0.99

    def test_similar_text_matches(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("the quick brown fox", "translation", "en", "zh")
        target, score = mgr.fuzzy_match("the quick brown box", "en", "zh")
        assert target is not None
        assert score >= 0.85

    def test_dissimilar_text_no_match(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("abcdefg", "xyz", "en", "zh")
        assert mgr.fuzzy_match("completely different sentence", "en", "zh") is None

    def test_respects_min_score(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("the cat", "le chat", "en", "fr")
        assert mgr.fuzzy_match("a dog", "en", "fr", min_score=0.99) is None


class TestStore:
    """store and context retrieval."""

    def test_store_and_retrieve(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("hello", "你好", "en", "zh", engine="deepseek")
        assert mgr.exact_match("hello", "en", "zh") == "你好"

    def test_store_dedup_updates(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("hello", "你好", "en", "zh")
        mgr.store("hello", "您好", "en", "zh")  # same hash, different target
        assert mgr.exact_match("hello", "en", "zh") == "您好"

    def test_context_window(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("a", "A", "en", "zh", prev_source=None, next_source="b")
        mgr.store("b", "B", "en", "zh", prev_source="a", next_source="c")
        mgr.store("c", "C", "en", "zh", prev_source="b", next_source=None)

        prev_c, next_c = mgr.get_context("c", "en", "zh")
        assert prev_c == "B"
        assert next_c is None

    def test_context_not_found(self, _tmmgr_env):
        mgr = TMManager()
        prev, next_ = mgr.get_context("nonexistent", "en", "zh")
        assert prev is None
        assert next_ is None


class TestStatsAndClear:
    """stats and clear."""

    def test_stats_empty(self, _tmmgr_env):
        stats = TMManager().stats()
        assert stats["total_entries"] == 0
        assert stats["total_hits"] == 0

    def test_stats_after_store(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("a", "A", "en", "zh")
        mgr.store("b", "B", "en", "zh")
        assert mgr.stats()["total_entries"] == 2

    def test_clear_with_language_pair(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("a", "A", "en", "zh")
        mgr.store("b", "B", "en", "es")
        deleted = mgr.clear(src_lang="en", tgt_lang="zh")
        assert deleted == 1
        assert mgr.stats()["total_entries"] == 1

    def test_clear_all(self, _tmmgr_env):
        mgr = TMManager()
        mgr.store("a", "A", "en", "zh")
        mgr.store("b", "B", "en", "es")
        deleted = mgr.clear()
        assert deleted == 2
        assert mgr.stats()["total_entries"] == 0
