"""
透明加密服务 (EncryptionService)
- Fernet 对称加密：API Key 存储、数据库原文/译文字段加密
- 字段级加密：仅对敏感字段加解密，查询依靠哈希索引
- 密钥持久化在 key_store 表中
"""

import os
import base64
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


class EncryptionService:
    """提供对称加密/解密服务，管理密钥生命周期。"""

    _instance: "EncryptionService | None" = None
    _fernet: Fernet | None = None

    def __init__(self) -> None:
        self._fernet = None

    @classmethod
    def instance(cls) -> "EncryptionService":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def _derive_key(self, password: str, salt: bytes) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=480_000,
        )
        return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))

    def initialize(self, db_conn) -> None:
        """从数据库加载或创建加密密钥。"""
        from app.db.database import get_db
        conn = db_conn or get_db()
        row = conn.execute("SELECT value FROM key_store WHERE id = 'fernet_key'").fetchone()
        if row is None:
            key = Fernet.generate_key()
            # 用机器级 salt 派生包装密钥（简化：直接存原始密钥，实际部署建议 DPAPI）
            conn.execute("INSERT INTO key_store (id, value) VALUES ('fernet_key', ?)", (key,))
            conn.commit()
            self._fernet = Fernet(key)
        else:
            self._fernet = Fernet(row[0])

    def encrypt(self, plaintext: str) -> bytes:
        """加密明文字符串，返回密文字节（Fernet token）。"""
        if self._fernet is None:
            raise RuntimeError("EncryptionService not initialized")
        return self._fernet.encrypt(plaintext.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        """解密 Fernet token 字节，返回明文字符串。"""
        if self._fernet is None:
            raise RuntimeError("EncryptionService not initialized")
        return self._fernet.decrypt(ciphertext).decode("utf-8")

    def encrypt_api_key(self, provider: str, api_key: str, db_conn=None) -> None:
        """加密存储 API Key 到 settings 表。"""
        from app.db.database import get_db
        conn = db_conn or get_db()
        encrypted = self.encrypt(api_key)
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (f"apikey_{provider}", encrypted.decode("ascii")),
        )
        conn.commit()

    def decrypt_api_key(self, provider: str, db_conn=None) -> str | None:
        """从 settings 表读取并解密 API Key。"""
        from app.db.database import get_db
        conn = db_conn or get_db()
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (f"apikey_{provider}",)
        ).fetchone()
        if row is None:
            return None
        return self.decrypt(row[0].encode("ascii"))

    def encrypt_field(self, plaintext: str) -> bytes:
        return self.encrypt(plaintext)

    def decrypt_field(self, ciphertext: bytes) -> str:
        return self.decrypt(ciphertext)
