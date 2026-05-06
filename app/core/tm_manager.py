"""
翻译记忆管理器 (TMManager)
- SQLite 存储，源句 + 目标句 + 术语注入条件哈希联合去重
- 条目上限 10 万条，LRU 淘汰策略
- 完全匹配 (100%) 直接复用，模糊匹配 (≥85%) 标注"TM 建议"
- 上下文窗口匹配（前后句），提升命中准确率
- 加密字段读写（原文/译文透明加密）
"""

import hashlib
import logging
from difflib import SequenceMatcher
from typing import Optional

from app.db.database import get_db
from app.core.encryption import EncryptionService

logger = logging.getLogger(__name__)

MAX_ENTRIES = 100_000
FUZZY_THRESHOLD = 0.85


def _hash_source(text: str) -> str:
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()[:16]


class TMManager:
    """翻译记忆管理器。"""

    def __init__(self) -> None:
        self._crypto = EncryptionService.instance()

    def exact_match(self, text: str, src_lang: str, tgt_lang: str) -> Optional[str]:
        """完全匹配查询。返回译文或 None。"""
        db = get_db()
        source_hash = _hash_source(text)
        row = db.execute(
            """SELECT target, id FROM tm_memory
               WHERE src_lang = ? AND tgt_lang = ? AND source_hash = ?""",
            (src_lang, tgt_lang, source_hash),
        ).fetchone()
        if row is None:
            return None
        db.execute(
            "UPDATE tm_memory SET hit_count = hit_count + 1, last_used = datetime('now') WHERE id = ?",
            (row[1],),
        )
        db.commit()
        try:
            return self._crypto.decrypt_field(row[0])
        except Exception:
            return None

    def fuzzy_match(self, text: str, src_lang: str, tgt_lang: str, min_score: float = FUZZY_THRESHOLD) -> Optional[tuple[str, float]]:
        """模糊匹配查询。返回 (译文, 相似度分数) 或 None。"""
        db = get_db()
        rows = db.execute(
            """SELECT source, target FROM tm_memory
               WHERE src_lang = ? AND tgt_lang = ?
               ORDER BY last_used DESC LIMIT 1000""",
            (src_lang, tgt_lang),
        ).fetchall()

        best_score = 0.0
        best_target: Optional[str] = None
        text_lower = text.strip().lower()

        for row in rows:
            try:
                source_text = self._crypto.decrypt_field(row[0]).strip().lower()
            except Exception:
                continue
            score = SequenceMatcher(None, text_lower, source_text).ratio()
            if score > best_score and score >= min_score:
                best_score = score
                try:
                    best_target = self._crypto.decrypt_field(row[1])
                except Exception:
                    continue

        if best_target is not None:
            return best_target, best_score
        return None

    def store(
        self,
        source: str,
        target: str,
        src_lang: str,
        tgt_lang: str,
        engine: str = "",
        prev_source: Optional[str] = None,
        next_source: Optional[str] = None,
    ) -> None:
        """存储一条翻译记忆。自动去重，触发 LRU 淘汰。"""
        db = get_db()
        source_hash = _hash_source(source)
        prev_hash = _hash_source(prev_source) if prev_source else None
        next_hash = _hash_source(next_source) if next_source else None

        encrypted_source = self._crypto.encrypt_field(source)
        encrypted_target = self._crypto.encrypt_field(target)

        existing = db.execute(
            "SELECT id FROM tm_memory WHERE src_lang = ? AND tgt_lang = ? AND source_hash = ?",
            (src_lang, tgt_lang, source_hash),
        ).fetchone()

        if existing:
            db.execute(
                """UPDATE tm_memory SET target = ?, prev_hash = ?, next_hash = ?,
                   engine = ?, last_used = datetime('now') WHERE id = ?""",
                (encrypted_target, prev_hash, next_hash, engine, existing[0]),
            )
        else:
            db.execute(
                """INSERT INTO tm_memory (src_lang, tgt_lang, source_hash, source, target,
                   prev_hash, next_hash, engine)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (src_lang, tgt_lang, source_hash, encrypted_source, encrypted_target,
                 prev_hash, next_hash, engine),
            )
        db.commit()

        self._evict_if_needed(db, src_lang, tgt_lang)

    def _evict_if_needed(self, db, src_lang: str, tgt_lang: str) -> None:
        """LRU 淘汰：超过上限时删除最久未使用的条目。"""
        count = db.execute(
            "SELECT COUNT(*) FROM tm_memory WHERE src_lang = ? AND tgt_lang = ?",
            (src_lang, tgt_lang),
        ).fetchone()[0]

        if count > MAX_ENTRIES:
            excess = count - MAX_ENTRIES + 100  # 一次多清一些
            db.execute(
                """DELETE FROM tm_memory WHERE id IN (
                   SELECT id FROM tm_memory WHERE src_lang = ? AND tgt_lang = ?
                   ORDER BY last_used ASC LIMIT ?)""",
                (src_lang, tgt_lang, excess),
            )
            db.commit()
            logger.info(f"TM LRU 淘汰: 删除 {excess} 条 ({src_lang}→{tgt_lang})")

    def get_context(
        self, text: str, src_lang: str, tgt_lang: str
    ) -> tuple[Optional[str], Optional[str]]:
        """获取某条记忆的前后句译文（用于上下文匹配）。"""
        db = get_db()
        source_hash = _hash_source(text)
        row = db.execute(
            "SELECT prev_hash, next_hash FROM tm_memory WHERE src_lang = ? AND tgt_lang = ? AND source_hash = ?",
            (src_lang, tgt_lang, source_hash),
        ).fetchone()
        if row is None:
            return None, None
        prev_text = self._lookup_by_hash(db, row[0], src_lang, tgt_lang) if row[0] else None
        next_text = self._lookup_by_hash(db, row[1], src_lang, tgt_lang) if row[1] else None
        return prev_text, next_text

    def _lookup_by_hash(self, db, source_hash: str, src_lang: str, tgt_lang: str) -> Optional[str]:
        row = db.execute(
            "SELECT target FROM tm_memory WHERE src_lang = ? AND tgt_lang = ? AND source_hash = ?",
            (src_lang, tgt_lang, source_hash),
        ).fetchone()
        if row is None:
            return None
        try:
            return self._crypto.decrypt_field(row[0])
        except Exception:
            return None

    def stats(self) -> dict:
        """返回 TM 统计信息。"""
        db = get_db()
        total = db.execute("SELECT COUNT(*) FROM tm_memory").fetchone()[0]
        total_hits = db.execute("SELECT COALESCE(SUM(hit_count), 0) FROM tm_memory").fetchone()[0]
        return {"total_entries": total, "total_hits": total_hits}

    def clear(self, src_lang: Optional[str] = None, tgt_lang: Optional[str] = None) -> int:
        """清空翻译记忆。返回删除的条目数。"""
        db = get_db()
        if src_lang and tgt_lang:
            result = db.execute(
                "DELETE FROM tm_memory WHERE src_lang = ? AND tgt_lang = ?",
                (src_lang, tgt_lang),
            )
        else:
            result = db.execute("DELETE FROM tm_memory")
        db.commit()
        return result.rowcount
