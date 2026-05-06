"""Tests for TranslateQueue — sequential translation with retry, TM, and pause/cancel."""

from unittest.mock import MagicMock

import pytest

from app.core.translate_queue import TranslateQueue
from app.engines.base import TranslatedSegment
from app.parsers.segment_merger import MergedSegment


def _make_seg(text: str) -> MergedSegment:
    return MergedSegment(text=text)


def _make_result(target_text: str) -> TranslatedSegment:
    return TranslatedSegment(source_text="", target_text=target_text, engine_name="mock")


@pytest.mark.unit
class TestTranslateQueue:
    """Core translation queue behavior."""

    def test_translate_single_segment(self):
        engine = MagicMock()
        engine.translate.return_value = _make_result("Hola mundo")
        engine.name = "mock"

        q = TranslateQueue(engine, src_lang="en", tgt_lang="es")
        results = q.translate_segments([_make_seg("Hello world")])

        assert len(results) == 1
        assert results[0][1] == "Hola mundo"

    def test_translate_multiple_segments(self):
        engine = MagicMock()
        engine.translate.side_effect = [
            _make_result("Uno"),
            _make_result("Dos"),
            _make_result("Tres"),
        ]
        engine.name = "mock"

        q = TranslateQueue(engine, src_lang="es", tgt_lang="en")
        segs = [_make_seg("uno"), _make_seg("dos"), _make_seg("tres")]
        results = q.translate_segments(segs)

        assert len(results) == 3
        assert results[0][1] == "Uno"
        assert results[1][1] == "Dos"
        assert results[2][1] == "Tres"
        assert engine.translate.call_count == 3

    def test_tm_hit_skips_engine(self):
        engine = MagicMock()
        engine.name = "mock"
        tm = MagicMock()
        tm.exact_match.return_value = "tm result"

        q = TranslateQueue(engine)
        q.set_tm_manager(tm)

        seg = _make_seg("cached text")
        results = q.translate_segments([seg])

        assert len(results) == 1
        assert results[0][1] == "tm result"
        engine.translate.assert_not_called()

    def test_tm_miss_calls_engine(self):
        engine = MagicMock()
        engine.translate.return_value = _make_result("fresh translation")
        engine.name = "mock"
        tm = MagicMock()
        tm.exact_match.return_value = None

        q = TranslateQueue(engine)
        q.set_tm_manager(tm)

        seg = _make_seg("new text")
        results = q.translate_segments([seg])

        assert results[0][1] == "fresh translation"
        engine.translate.assert_called_once()
        tm.store.assert_called_once()

    def test_retry_on_failure(self):
        engine = MagicMock()
        engine.name = "mock"
        engine.translate.side_effect = [
            ValueError("fail"),
            _make_result("ok"),
        ]

        q = TranslateQueue(engine)
        seg = _make_seg("test")
        results = q.translate_segments([seg])

        assert results[0][1] == "ok"
        assert engine.translate.call_count == 2

    def test_retry_exhausted_raises(self):
        engine = MagicMock()
        engine.name = "mock"
        engine.translate.side_effect = ValueError("always fail")

        q = TranslateQueue(engine)
        seg = _make_seg("test")

        with pytest.raises(RuntimeError, match="已重试 3 次"):
            q.translate_segments([seg])

        assert engine.translate.call_count == 3

    def test_pause_resume(self):
        q = TranslateQueue(MagicMock())

        assert not q.is_paused
        q.pause()
        assert q.is_paused
        q.resume()
        assert not q.is_paused

    def test_cancel_stops_iteration(self):
        engine = MagicMock()
        engine.name = "mock"
        engine.translate.return_value = _make_result("x")

        q = TranslateQueue(engine)
        q.cancel()

        segs = [_make_seg("a"), _make_seg("b"), _make_seg("c")]
        results = q.translate_segments(segs)

        assert len(results) == 0
        assert q.is_cancelled

    def test_progress_callback_fires(self):
        engine = MagicMock()
        engine.translate.return_value = _make_result("ok")
        engine.name = "mock"

        calls = []
        q = TranslateQueue(engine)
        segs = [_make_seg("a"), _make_seg("b")]

        q.translate_segments(segs, on_progress=lambda d, t, p: calls.append((d, t)))

        assert calls == [(1, 2), (2, 2)]
