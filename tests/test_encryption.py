"""Tests for EncryptionService — Fernet crypto and API key storage."""

import sqlite3

import pytest
from cryptography.fernet import Fernet

from app.core.encryption import EncryptionService


@pytest.fixture(autouse=True)
def _reset_singleton():
    """Reset EncryptionService singleton between tests."""
    EncryptionService._instance = None
    EncryptionService._fernet = None
    yield
    EncryptionService._instance = None
    EncryptionService._fernet = None


# ---------------------------------------------------------------------------
# Core crypto (no DB needed)
# ---------------------------------------------------------------------------
class TestCoreCrypto:
    """encrypt / decrypt and encrypt_field / decrypt_field."""

    def test_encrypt_decrypt_roundtrip(self):
        svc = EncryptionService()
        svc._fernet = Fernet(Fernet.generate_key())

        cipher = svc.encrypt("hello world")
        assert isinstance(cipher, bytes)
        assert svc.decrypt(cipher) == "hello world"

    def test_encrypt_decrypt_unicode(self):
        svc = EncryptionService()
        svc._fernet = Fernet(Fernet.generate_key())

        plain = "你好世界 — Hallo Welt"
        assert svc.decrypt(svc.encrypt(plain)) == plain

    def test_field_methods_are_aliases(self):
        svc = EncryptionService()
        svc._fernet = Fernet(Fernet.generate_key())

        assert svc.decrypt_field(svc.encrypt_field("test")) == "test"

    def test_encrypt_without_init_raises(self):
        svc = EncryptionService()
        with pytest.raises(RuntimeError, match="not initialized"):
            svc.encrypt("boom")

    def test_decrypt_without_init_raises(self):
        svc = EncryptionService()
        with pytest.raises(RuntimeError, match="not initialized"):
            svc.decrypt(b"deadbeef")


# ---------------------------------------------------------------------------
# DB-bound methods (in-memory SQLite)
# ---------------------------------------------------------------------------
SCHEMA_MINIMAL = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS key_store (
    id    TEXT PRIMARY KEY,
    value BLOB NOT NULL
);
"""


def _make_db():
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA_MINIMAL)
    return conn


class TestDBBound:
    """initialize, encrypt_api_key, decrypt_api_key."""

    def test_initialize_creates_key(self):
        conn = _make_db()
        svc = EncryptionService()
        svc.initialize(conn)

        row = conn.execute("SELECT value FROM key_store WHERE id = 'fernet_key'").fetchone()
        assert row is not None
        assert svc._fernet is not None

    def test_initialize_loads_existing_key(self):
        conn = _make_db()
        key = Fernet.generate_key()
        conn.execute("INSERT INTO key_store (id, value) VALUES ('fernet_key', ?)", (key,))
        conn.commit()

        svc = EncryptionService()
        svc.initialize(conn)
        assert svc._fernet is not None

    def test_encrypt_decrypt_api_key(self):
        conn = _make_db()
        svc = EncryptionService()
        svc.initialize(conn)

        svc.encrypt_api_key("deepseek", "sk-test-123", conn)
        result = svc.decrypt_api_key("deepseek", conn)

        assert result == "sk-test-123"

    def test_decrypt_api_key_unknown_provider(self):
        conn = _make_db()
        svc = EncryptionService()
        svc.initialize(conn)

        assert svc.decrypt_api_key("nonexistent", conn) is None

    def test_encrypt_api_key_overwrite(self):
        conn = _make_db()
        svc = EncryptionService()
        svc.initialize(conn)

        svc.encrypt_api_key("openai", "old-key", conn)
        svc.encrypt_api_key("openai", "new-key", conn)
        assert svc.decrypt_api_key("openai", conn) == "new-key"


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------
class TestSingleton:
    """EncryptionService.instance() lifecycle."""

    def test_instance_returns_same_object(self):
        a = EncryptionService.instance()
        b = EncryptionService.instance()
        assert a is b

    def test_instance_not_initialized_by_default(self):
        EncryptionService._instance = None
        EncryptionService._fernet = None
        svc = EncryptionService.instance()
        assert svc._fernet is None
