"""
翻译调度器 (TranslateQueue)
- 管理翻译任务队列，支持顺序执行和重试
- 指数退避重试策略
- TM 查询优先于 API 调用
- 进度回调通知
"""

import time
from typing import Optional, Callable

from app.engines.base import BaseTranslateEngine, TranslatedSegment
from app.parsers.segment_merger import MergedSegment


ProgressCallback = Callable[[int, int, str], None]  # (done, total, current_preview)


class TranslateQueue:
    """翻译调度队列。"""

    MAX_RETRIES = 3
    BASE_DELAY = 2.0
    MAX_DELAY = 30.0

    def __init__(
        self,
        engine: BaseTranslateEngine,
        src_lang: str = "en",
        tgt_lang: str = "zh",
        glossary: Optional[dict[str, str]] = None,
        tone: str = "formal",
    ) -> None:
        self.engine = engine
        self.src_lang = src_lang
        self.tgt_lang = tgt_lang
        self.glossary = glossary or {}
        self.tone = tone
        self._paused = False
        self._cancelled = False
        self._tm_manager = None

    def set_tm_manager(self, tm_manager) -> None:
        """设置翻译记忆管理器，启用 TM 查询与存储。"""
        self._tm_manager = tm_manager

    def translate_segments(
        self,
        segments: list[MergedSegment],
        on_progress: Optional[ProgressCallback] = None,
    ) -> list[tuple[MergedSegment, str]]:
        """翻译段落列表，返回 [(原文段, 译文), ...]。TM 优先。"""
        results: list[tuple[MergedSegment, str]] = []
        total = len(segments)

        for idx, seg in enumerate(segments):
            if self._cancelled:
                break

            while self._paused and not self._cancelled:
                time.sleep(0.2)

            # TM 查询
            tm_result = self._query_tm(seg.text)
            if tm_result is not None:
                results.append((seg, tm_result))
                if on_progress:
                    on_progress(idx + 1, total, seg.text[:80])
                continue

            # 调用翻译引擎
            result = self._translate_with_retry(seg.text)
            results.append((seg, result.target_text))

            # 写入 TM
            self._store_tm(seg.text, result.target_text)

            if on_progress:
                on_progress(idx + 1, total, seg.text[:80])

        return results

    def _translate_with_retry(self, text: str) -> TranslatedSegment:
        """带指数退避重试的翻译调用。"""
        last_error: Optional[Exception] = None

        for attempt in range(self.MAX_RETRIES):
            try:
                return self.engine.translate(
                    text,
                    src_lang=self.src_lang,
                    tgt_lang=self.tgt_lang,
                    glossary=self.glossary,
                    tone=self.tone,
                )
            except Exception as e:
                last_error = e
                if attempt < self.MAX_RETRIES - 1:
                    delay = min(self.BASE_DELAY * (2 ** attempt), self.MAX_DELAY)
                    time.sleep(delay)

        raise RuntimeError(f"翻译失败（已重试 {self.MAX_RETRIES} 次）: {last_error}")

    def _query_tm(self, text: str) -> Optional[str]:
        if self._tm_manager is None:
            return None
        return self._tm_manager.exact_match(text, self.src_lang, self.tgt_lang)

    def _store_tm(self, source: str, target: str) -> None:
        if self._tm_manager is not None:
            self._tm_manager.store(source, target, self.src_lang, self.tgt_lang, self.engine.name)

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def cancel(self) -> None:
        self._cancelled = True
        self._paused = False

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled
