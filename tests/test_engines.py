"""Tests for BaseTranslateEngine helpers and DeepSeekAdapter API."""

from unittest.mock import MagicMock, patch

import pytest

from app.engines.base import BaseTranslateEngine, TranslatedSegment


# ---------------------------------------------------------------------------
# Concrete subclass used only for testing abstract methods
# ---------------------------------------------------------------------------
class _ToyEngine(BaseTranslateEngine):
    name = "toy"

    def translate(self, text, src_lang="en", tgt_lang="zh", glossary=None, tone="formal"):
        return TranslatedSegment(source_text=text, target_text=f"[{tgt_lang}] {text}")


# ---------------------------------------------------------------------------
# BaseTranslateEngine – pure helpers
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestBaseEngineHelpers:
    """Tests for build_glossary_prompt and build_exclusion_prompt."""

    def test_build_glossary_prompt_normal(self):
        e = _ToyEngine()
        prompt = e.build_glossary_prompt({"hello": "你好", "world": "世界"})

        assert "术语表" in prompt
        assert '"hello"' in prompt
        assert '"世界"' in prompt

    def test_build_glossary_prompt_empty(self):
        e = _ToyEngine()
        assert e.build_glossary_prompt({}) == ""

    def test_build_glossary_prompt_none(self):
        e = _ToyEngine()
        assert e.build_glossary_prompt(None) == ""

    def test_build_exclusion_prompt_normal(self):
        e = _ToyEngine()
        prompt = e.build_exclusion_prompt(["api_key", "token"])

        assert "保持原文不翻译" in prompt
        assert "api_key" in prompt
        assert "token" in prompt

    def test_build_exclusion_prompt_empty(self):
        e = _ToyEngine()
        assert e.build_exclusion_prompt([]) == ""

    def test_check_quota_default(self):
        e = _ToyEngine()
        assert e.check_quota() is True


# ---------------------------------------------------------------------------
# TranslatedSegment dataclass
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestTranslatedSegment:
    """Dataclass field validation."""

    def test_fields(self):
        seg = TranslatedSegment(source_text="src", target_text="tgt")
        assert seg.source_text == "src"
        assert seg.target_text == "tgt"
        assert seg.engine_name == ""
        assert seg.tm_match is False
        assert seg.tm_score == 0.0
        assert seg.glossary_applied == []

    def test_fields_custom(self):
        seg = TranslatedSegment(
            source_text="hello",
            target_text="你好",
            engine_name="deepseek",
            tm_match=True,
            tm_score=95.0,
            glossary_applied=["hello"],
        )
        assert seg.engine_name == "deepseek"
        assert seg.tm_match is True
        assert seg.tm_score == 95.0
        assert seg.glossary_applied == ["hello"]


# ---------------------------------------------------------------------------
# DeepSeekAdapter – requires mocking requests.post
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestDeepSeekAdapter:
    """Tests for DeepSeekAdapter translate / check_quota / set_api_key."""

    @pytest.fixture
    def adapter(self):
        from app.engines.deepseek import DeepSeekAdapter
        return DeepSeekAdapter(api_key="sk-test")

    def test_translate_missing_key_raises(self):
        from app.engines.deepseek import DeepSeekAdapter
        a = DeepSeekAdapter()  # no api_key
        with pytest.raises(ValueError, match="API"):
            a.translate("hello", "en", "zh")

    def test_set_api_key(self):
        from app.engines.deepseek import DeepSeekAdapter
        a = DeepSeekAdapter()
        assert a.api_key is None

        a.set_api_key("new-key")
        assert a.api_key == "new-key"

    def test_translate_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "你好世界"}}]
        }

        with patch("app.engines.deepseek.requests.post", return_value=mock_resp):
            result = adapter.translate("Hello world", "en", "zh")

        assert result.target_text == "你好世界"
        assert result.engine_name == "deepseek"

    def test_translate_glossary_applied(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "你好世界"}}]
        }

        with patch("app.engines.deepseek.requests.post", return_value=mock_resp):
            result = adapter.translate("Hello world", "en", "zh", glossary={"world": "世界"})

        assert "world" in result.glossary_applied

    def test_translate_http_error_raises(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.deepseek.requests.post",
            side_effect=real_requests.exceptions.ConnectionError("no network"),
        ):
            with pytest.raises(RuntimeError, match="DeepSeek API"):
                adapter.translate("Hello", "en", "zh")

    def test_check_quota_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "test"}}]
        }

        with patch("app.engines.deepseek.requests.post", return_value=mock_resp):
            assert adapter.check_quota() is True

    def test_check_quota_failure(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.deepseek.requests.post",
            side_effect=real_requests.exceptions.ConnectionError("no network"),
        ):
            assert adapter.check_quota() is False
