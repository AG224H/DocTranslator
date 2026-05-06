"""
术语表管理器 (GlossaryManager)
- 术语的增删改查
- CSV 导入/导出
- 翻译前将术语注入 Prompt 或 DeepL 词汇表接口
- 术语条件哈希：用于 TM 去重的联合键计算
"""

import csv
import hashlib
import io
import logging
from typing import Optional

from app.db.database import get_db

logger = logging.getLogger(__name__)


class GlossaryManager:
    """术语表管理器。"""

    def __init__(self) -> None:
        pass

    def add_term(
        self,
        source_term: str,
        target_term: str,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        note: Optional[str] = None,
    ) -> int:
        """添加一条术语，返回其 ID。"""
        db = get_db()
        cursor = db.execute(
            """INSERT INTO glossary (src_lang, tgt_lang, source_term, target_term, note)
               VALUES (?, ?, ?, ?, ?)""",
            (src_lang, tgt_lang, source_term.strip(), target_term.strip(), note),
        )
        db.commit()
        return cursor.lastrowid

    def update_term(
        self,
        term_id: int,
        source_term: Optional[str] = None,
        target_term: Optional[str] = None,
        note: Optional[str] = None,
    ) -> bool:
        """更新术语。返回是否成功。"""
        db = get_db()
        updates: list[str] = []
        params: list = []
        if source_term is not None:
            updates.append("source_term = ?")
            params.append(source_term.strip())
        if target_term is not None:
            updates.append("target_term = ?")
            params.append(target_term.strip())
        if note is not None:
            updates.append("note = ?")
            params.append(note)
        if not updates:
            return False
        params.append(term_id)
        db.execute(f"UPDATE glossary SET {', '.join(updates)} WHERE id = ?", params)
        db.commit()
        return db.total_changes > 0

    def delete_term(self, term_id: int) -> bool:
        """删除术语。"""
        db = get_db()
        db.execute("DELETE FROM glossary WHERE id = ?", (term_id,))
        db.commit()
        return db.total_changes > 0

    def get_term(self, term_id: int) -> Optional[dict]:
        """获取单条术语。"""
        db = get_db()
        row = db.execute(
            "SELECT id, src_lang, tgt_lang, source_term, target_term, note FROM glossary WHERE id = ?",
            (term_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row[0], "src_lang": row[1], "tgt_lang": row[2],
            "source_term": row[3], "target_term": row[4], "note": row[5],
        }

    def list_terms(
        self, src_lang: Optional[str] = None, tgt_lang: Optional[str] = None, search: Optional[str] = None,
    ) -> list[dict]:
        """列出术语。可按语言对和搜索词过滤。"""
        db = get_db()
        sql = "SELECT id, src_lang, tgt_lang, source_term, target_term, note FROM glossary WHERE 1=1"
        params: list = []
        if src_lang:
            sql += " AND src_lang = ?"
            params.append(src_lang)
        if tgt_lang:
            sql += " AND tgt_lang = ?"
            params.append(tgt_lang)
        if search:
            sql += " AND (source_term LIKE ? OR target_term LIKE ?)"
            params.extend([f"%{search}%", f"%{search}%"])
        sql += " ORDER BY id DESC"
        rows = db.execute(sql, params).fetchall()
        return [
            {"id": r[0], "src_lang": r[1], "tgt_lang": r[2],
             "source_term": r[3], "target_term": r[4], "note": r[5]}
            for r in rows
        ]

    def build_glossary_dict(
        self, src_lang: str = "en", tgt_lang: str = "zh"
    ) -> dict[str, str]:
        """构建 {原文: 译文} 字典，用于翻译引擎注入。"""
        terms = self.list_terms(src_lang=src_lang, tgt_lang=tgt_lang)
        return {t["source_term"]: t["target_term"] for t in terms}

    def import_csv(self, file_path: str, src_lang: str = "en", tgt_lang: str = "zh") -> tuple[int, int]:
        """从 CSV 文件导入术语。CSV 格式：source_term,target_term[,note]。
        返回 (导入成功数, 跳过数)。
        """
        imported = 0
        skipped = 0
        try:
            with open(file_path, "r", encoding="utf-8-sig") as f:
                reader = csv.reader(f)
                header = next(reader, None)
                if header is None:
                    return 0, 0
                for row in reader:
                    if len(row) < 2:
                        skipped += 1
                        continue
                    source = row[0].strip()
                    target = row[1].strip()
                    note = row[2].strip() if len(row) > 2 and row[2] else None
                    if not source or not target:
                        skipped += 1
                        continue
                    self.add_term(source, target, src_lang, tgt_lang, note)
                    imported += 1
        except Exception as e:
            logger.exception(f"CSV 导入失败: {e}")
            raise
        return imported, skipped

    def export_csv(self, file_path: str, src_lang: Optional[str] = None, tgt_lang: Optional[str] = None) -> int:
        """导出术语为 CSV。返回导出的条目数。"""
        terms = self.list_terms(src_lang=src_lang, tgt_lang=tgt_lang)
        with open(file_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["source_term", "target_term", "note"])
            for t in terms:
                writer.writerow([t["source_term"], t["target_term"], t["note"] or ""])
        return len(terms)

    def export_csv_string(self, src_lang: Optional[str] = None, tgt_lang: Optional[str] = None) -> str:
        """导出术语为 CSV 字符串。"""
        buf = io.StringIO()
        terms = self.list_terms(src_lang=src_lang, tgt_lang=tgt_lang)
        writer = csv.writer(buf)
        writer.writerow(["source_term", "target_term", "note"])
        for t in terms:
            writer.writerow([t["source_term"], t["target_term"], t["note"] or ""])
        return buf.getvalue()

    def find_matching_terms(self, text: str, src_lang: str = "en", tgt_lang: str = "zh") -> list[dict]:
        """在文本中查找匹配的术语。返回应用到的术语列表。"""
        glossary_dict = self.build_glossary_dict(src_lang, tgt_lang)
        matched: list[dict] = []
        text_lower = text.lower()
        for src, tgt in glossary_dict.items():
            if src.lower() in text_lower:
                matched.append({"source": src, "target": tgt})
        return matched

    def compute_glossary_hash(self, glossary_dict: dict[str, str]) -> str:
        """计算术语表的条件哈希，用于 TM 去重。"""
        sorted_items = sorted(glossary_dict.items())
        raw = "|".join(f"{k}={v}" for k, v in sorted_items)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def stats(self) -> dict:
        """返回术语表统计信息。"""
        db = get_db()
        total = db.execute("SELECT COUNT(*) FROM glossary").fetchone()[0]
        pairs = db.execute(
            "SELECT src_lang, tgt_lang, COUNT(*) as cnt FROM glossary GROUP BY src_lang, tgt_lang"
        ).fetchall()
        return {
            "total_terms": total,
            "language_pairs": [{"src": r[0], "tgt": r[1], "count": r[2]} for r in pairs],
        }
