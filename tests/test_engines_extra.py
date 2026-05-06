"""Tests for QwenAdapter, GLMAdapter, MiniMaxAdapter, OllamaAdapter, and DeepLAdapter."""

from unittest.mock import MagicMock, patch

import pytest

from app.engines.base import TranslatedSegment


# ---------------------------------------------------------------------------
# QwenAdapter
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestQwenAdapter:
    """Qwen (通义千问) cloud adapter tests."""

    @pytest.fixture
    def adapter(self):
        from app.engines.qwen import QwenAdapter

        return QwenAdapter(api_key="sk-test")

    def test_missing_key_raises(self):
        from app.engines.qwen import QwenAdapter

        a = QwenAdapter()
        with pytest.raises(ValueError, match="Qwen"):
            a.translate("hello", "en", "zh")

    def test_set_api_key(self):
        from app.engines.qwen import QwenAdapter

        a = QwenAdapter()
        a.set_api_key("new-key")
        assert a._api_key == "new-key"

    def test_translate_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"choices": [{"message": {"content": "你好"}}]}

        with patch("app.engines.qwen.requests.post", return_value=mock_resp):
            result = adapter.translate("hello", "en", "zh")

        assert result.target_text == "你好"
        assert result.engine_name == "qwen"

    def test_translate_glossary_applied(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"choices": [{"message": {"content": "你好世界"}}]}

        with patch("app.engines.qwen.requests.post", return_value=mock_resp):
            result = adapter.translate("hello world", "en", "zh", glossary={"world": "世界"})

        assert "world" in result.glossary_applied

    def test_translate_http_error_raises(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.qwen.requests.post",
            side_effect=real_requests.exceptions.ConnectionError("no network"),
        ):
            with pytest.raises(RuntimeError, match="Qwen API"):
                adapter.translate("hello", "en", "zh")

    def test_check_quota_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"choices": [{"message": {"content": "test"}}]}

        with patch("app.engines.qwen.requests.post", return_value=mock_resp):
            assert adapter.check_quota() is True

    def test_check_quota_failure(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.qwen.requests.post",
            side_effect=real_requests.exceptions.ConnectionError("no network"),
        ):
            assert adapter.check_quota() is False

    def test_precheck_no_key(self):
        from app.engines.qwen import QwenAdapter

        ok, msg = QwenAdapter().precheck()
        assert ok is False
        assert "未配置" in msg

    def test_get_engine_info(self, adapter):
        info = adapter.get_engine_info()
        assert info["name"] == "qwen"
        assert info["type"] == "cloud"
        assert info["supports_formality"] is True


# ---------------------------------------------------------------------------
# GLMAdapter
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestGLMAdapter:
    """GLM (智谱) cloud adapter tests."""

    @pytest.fixture
    def adapter(self):
        from app.engines.glm import GLMAdapter

        return GLMAdapter(api_key="sk-test")

    def test_missing_key_raises(self):
        from app.engines.glm import GLMAdapter

        a = GLMAdapter()
        with pytest.raises(ValueError, match="GLM"):
            a.translate("hello", "en", "zh")

    def test_set_api_key(self):
        from app.engines.glm import GLMAdapter

        a = GLMAdapter()
        a.set_api_key("new-key")
        assert a._api_key == "new-key"

    def test_translate_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"choices": [{"message": {"content": "你好"}}]}

        with patch("app.engines.glm.requests.post", return_value=mock_resp):
            result = adapter.translate("hello", "en", "zh")

        assert result.target_text == "你好"
        assert result.engine_name == "glm"

    def test_translate_glossary_applied(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"choices": [{"message": {"content": "你好世界"}}]}

        with patch("app.engines.glm.requests.post", return_value=mock_resp):
            result = adapter.translate("hello world", "en", "zh", glossary={"world": "世界"})

        assert "world" in result.glossary_applied

    def test_translate_http_error_raises(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.glm.requests.post",
            side_effect=real_requests.exceptions.ConnectionError("no network"),
        ):
            with pytest.raises(RuntimeError, match="GLM API"):
                adapter.translate("hello", "en", "zh")

    def test_check_quota_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"choices": [{"message": {"content": "test"}}]}

        with patch("app.engines.glm.requests.post", return_value=mock_resp):
            assert adapter.check_quota() is True

    def test_check_quota_failure(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.glm.requests.post",
            side_effect=real_requests.exceptions.ConnectionError("no network"),
        ):
            assert adapter.check_quota() is False

    def test_precheck_no_key(self):
        from app.engines.glm import GLMAdapter

        ok, msg = GLMAdapter().precheck()
        assert ok is False
        assert "未配置" in msg

    def test_get_engine_info(self, adapter):
        info = adapter.get_engine_info()
        assert info["name"] == "glm"
        assert info["type"] == "cloud"


# ---------------------------------------------------------------------------
# MiniMaxAdapter
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestMiniMaxAdapter:
    """MiniMax cloud adapter tests."""

    @pytest.fixture
    def adapter(self):
        from app.engines.minimax import MiniMaxAdapter

        return MiniMaxAdapter(api_key="sk-test", group_id="g-test")

    def test_missing_key_raises(self):
        from app.engines.minimax import MiniMaxAdapter

        a = MiniMaxAdapter(group_id="g-test")
        with pytest.raises(ValueError, match="MiniMax"):
            a.translate("hello", "en", "zh")

    def test_missing_group_id_raises(self):
        from app.engines.minimax import MiniMaxAdapter

        a = MiniMaxAdapter(api_key="sk-test")
        with pytest.raises(ValueError, match="Group ID"):
            a.translate("hello", "en", "zh")

    def test_set_api_key(self):
        from app.engines.minimax import MiniMaxAdapter

        a = MiniMaxAdapter()
        a.set_api_key("new-key")
        assert a._api_key == "new-key"

    def test_set_group_id(self):
        from app.engines.minimax import MiniMaxAdapter

        a = MiniMaxAdapter()
        a.set_group_id("g-new")
        assert a._group_id == "g-new"

    def test_translate_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "base_resp": {"status_code": 0},
            "choices": [{"messages": [{"content": "你好"}]}],
        }

        with patch("app.engines.minimax.requests.post", return_value=mock_resp):
            result = adapter.translate("hello", "en", "zh")

        assert result.target_text == "你好"
        assert result.engine_name == "minimax"

    def test_translate_api_error_raises(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "base_resp": {"status_code": 1001, "status_msg": "auth error"},
            "choices": [],
        }

        with patch("app.engines.minimax.requests.post", return_value=mock_resp):
            with pytest.raises(RuntimeError, match="MiniMax API"):
                adapter.translate("hello", "en", "zh")

    def test_translate_http_error_raises(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.minimax.requests.post",
            side_effect=real_requests.exceptions.ConnectionError("no network"),
        ):
            with pytest.raises(RuntimeError, match="MiniMax API"):
                adapter.translate("hello", "en", "zh")

    def test_check_quota_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "base_resp": {"status_code": 0},
            "choices": [{"messages": [{"content": "test"}]}],
        }

        with patch("app.engines.minimax.requests.post", return_value=mock_resp):
            assert adapter.check_quota() is True

    def test_precheck_no_key(self):
        from app.engines.minimax import MiniMaxAdapter

        ok, msg = MiniMaxAdapter().precheck()
        assert ok is False
        assert "未配置" in msg

    def test_precheck_no_group_id(self):
        from app.engines.minimax import MiniMaxAdapter

        ok, msg = MiniMaxAdapter(api_key="sk-test").precheck()
        assert ok is False
        assert "Group ID" in msg

    def test_get_engine_info(self, adapter):
        info = adapter.get_engine_info()
        assert info["name"] == "minimax"
        assert info["type"] == "cloud"


# ---------------------------------------------------------------------------
# OllamaAdapter
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestOllamaAdapter:
    """Ollama local HTTP adapter tests."""

    @pytest.fixture
    def adapter(self):
        from app.engines.ollama import OllamaAdapter

        return OllamaAdapter(host="http://localhost:11434", model="qwen2.5:7b")

    def test_name_property(self, adapter):
        assert adapter.name == "ollama"

    def test_model_property(self, adapter):
        assert adapter.model == "qwen2.5:7b"

    def test_set_model(self, adapter):
        adapter.set_model("llama3:8b")
        assert adapter.model == "llama3:8b"

    def test_set_host(self, adapter):
        adapter.set_host("http://192.168.1.1:11434/")
        assert adapter._host == "http://192.168.1.1:11434"

    def test_list_models_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"models": [{"name": "qwen2.5:7b"}]}

        with patch("app.engines.ollama.requests.get", return_value=mock_resp):
            models = adapter.list_models()

        assert len(models) == 1
        assert models[0]["name"] == "qwen2.5:7b"

    def test_list_models_connection_error(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.ollama.requests.get",
            side_effect=real_requests.exceptions.ConnectionError("no server"),
        ):
            assert adapter.list_models() == []

    def test_list_running_models(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"models": [{"name": "qwen2.5:7b"}]}

        with patch("app.engines.ollama.requests.get", return_value=mock_resp):
            models = adapter.list_running_models()

        assert len(models) == 1

    def test_list_running_models_error(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.ollama.requests.get",
            side_effect=real_requests.exceptions.ConnectionError("no server"),
        ):
            assert adapter.list_running_models() == []

    def test_translate_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"message": {"content": "你好世界"}}

        with patch("app.engines.ollama.requests.post", return_value=mock_resp):
            result = adapter.translate("hello world", "en", "zh")

        assert result.target_text == "你好世界"
        assert result.engine_name == "ollama/qwen2.5:7b"

    def test_translate_glossary_applied(self, adapter):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"message": {"content": "你好世界"}}

        with patch("app.engines.ollama.requests.post", return_value=mock_resp):
            result = adapter.translate("hello world", "en", "zh", glossary={"world": "世界"})

        assert "world" in result.glossary_applied

    def test_translate_http_error_raises(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.ollama.requests.post",
            side_effect=real_requests.exceptions.ConnectionError("no server"),
        ):
            with pytest.raises(RuntimeError, match="Ollama"):
                adapter.translate("hello", "en", "zh")

    def test_check_quota_success(self, adapter):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"models": [{"name": "qwen2.5:7b"}]}

        with patch("app.engines.ollama.requests.get", return_value=mock_resp):
            assert adapter.check_quota() is True

    def test_check_quota_failure(self, adapter):
        import requests as real_requests

        with patch(
            "app.engines.ollama.requests.get",
            side_effect=real_requests.exceptions.ConnectionError("no server"),
        ):
            assert adapter.check_quota() is False

    def test_get_engine_info(self, adapter):
        info = adapter.get_engine_info()
        assert info["name"] == "ollama"
        assert info["type"] == "local"
        assert info["host"] == "http://localhost:11434"


# ---------------------------------------------------------------------------
# DeepLAdapter
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestDeepLAdapter:
    """DeepL SDK-based adapter tests."""

    @pytest.fixture
    def adapter(self):
        from app.engines.deepl import DeepLAdapter

        return DeepLAdapter(api_key="sk-test")

    def test_missing_key_raises(self):
        from app.engines.deepl import DeepLAdapter

        a = DeepLAdapter()
        with pytest.raises(ValueError, match="DeepL"):
            a.translate("hello", "en", "zh")

    def test_set_api_key_resets_translator(self, adapter):
        # Force creation of translator
        with patch("app.engines.deepl.deepl.Translator") as mock_t:
            adapter._get_translator()
            assert adapter._translator is not None

        adapter.set_api_key("new-key")
        assert adapter._api_key == "new-key"
        assert adapter._translator is None

    def test_translate_success(self, adapter):
        mock_translator = MagicMock()
        mock_result = MagicMock()
        mock_result.text = "Hola mundo"
        mock_translator.translate_text.return_value = mock_result

        adapter._translator = mock_translator
        result = adapter.translate("hello world", "en", "es")

        assert result.target_text == "Hola mundo"
        assert result.engine_name == "deepl"

    def test_translate_with_glossary(self, adapter):
        mock_translator = MagicMock()
        mock_result = MagicMock()
        mock_result.text = "你好世界"
        mock_translator.translate_text.return_value = mock_result

        adapter._translator = mock_translator
        result = adapter.translate("hello world", "en", "zh", glossary={"world": "世界"})

        assert "world" in result.glossary_applied
        assert result.target_text == "你好世界"

    def test_translate_deepl_error_raises(self, adapter):
        import deepl

        mock_translator = MagicMock()
        mock_translator.translate_text.side_effect = deepl.DeepLException("quota exceeded")

        adapter._translator = mock_translator
        with pytest.raises(RuntimeError, match="DeepL API"):
            adapter.translate("hello", "en", "zh")

    def test_check_quota_no_key(self):
        from app.engines.deepl import DeepLAdapter

        assert DeepLAdapter().check_quota() is False

    def test_check_quota_success(self, adapter):
        mock_translator = MagicMock()
        mock_usage = MagicMock()
        mock_usage.character = MagicMock()
        mock_translator.get_usage.return_value = mock_usage

        adapter._translator = mock_translator
        assert adapter.check_quota() is True

    def test_check_quota_failure(self, adapter):
        mock_translator = MagicMock()
        mock_translator.get_usage.side_effect = Exception("error")

        adapter._translator = mock_translator
        assert adapter.check_quota() is False

    def test_precheck_no_key(self):
        from app.engines.deepl import DeepLAdapter

        ok, msg = DeepLAdapter().precheck()
        assert ok is False
        assert "未配置" in msg

    def test_get_engine_info(self, adapter):
        info = adapter.get_engine_info()
        assert info["name"] == "deepl"
        assert info["type"] == "cloud"
        assert info["supports_glossary"] is True
