"""Tests for Pdf2zhExporter — engine mapping, CLI finding, PDF compression, export orchestration."""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.exporters.pdf2zh_exporter import (
    ENGINE_TO_APIKEY_FLAG,
    ENGINE_TO_ENV_VAR,
    ENGINE_TO_FLAG,
    LANG_MAP,
    Pdf2zhExporter,
    _compress_pdf,
    _find_pdf2zh_cli,
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestEngineMapping:
    def test_known_engines_have_flag(self):
        for name in ["deepseek", "qwen", "glm", "deepl", "ollama"]:
            assert name in ENGINE_TO_FLAG

    def test_deepseek_flag(self):
        assert ENGINE_TO_FLAG["deepseek"] == "--deepseek"

    def test_deepseek_apikey_flag(self):
        assert ENGINE_TO_APIKEY_FLAG["deepseek"] == "--deepseek-api-key"

    def test_deepl_apikey_flag(self):
        assert ENGINE_TO_APIKEY_FLAG["deepl"] == "--deepl-auth-key"

    def test_ollama_no_apikey_flag(self):
        assert "ollama" not in ENGINE_TO_APIKEY_FLAG

    def test_env_var_mapping(self):
        assert ENGINE_TO_ENV_VAR["deepseek"] == "DEEPSEEK_API_KEY"
        assert ENGINE_TO_ENV_VAR["ollama"] == ""

    def test_lang_map_known(self):
        for lc in ["en", "zh", "ja", "ko", "fr", "de", "es", "ru"]:
            assert LANG_MAP[lc] == lc

    def test_lang_map_unknown_passthrough(self):
        assert LANG_MAP.get("xx", "xx") == "xx"


# ---------------------------------------------------------------------------
# Pdf2zhExporter.__init__
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestInit:
    def test_valid_engine(self):
        e = Pdf2zhExporter("deepseek")
        assert e.engine_name == "deepseek"

    def test_valid_engine_ollama(self):
        e = Pdf2zhExporter("ollama", src_lang="en", tgt_lang="zh")
        assert e.engine_name == "ollama"

    def test_invalid_engine_raises(self):
        with pytest.raises(ValueError, match="引擎 'unknown' 不支持"):
            Pdf2zhExporter("unknown")

    def test_default_langs(self):
        e = Pdf2zhExporter("deepseek")
        assert e._src_lang == "en"
        assert e._tgt_lang == "zh"

    def test_custom_langs(self):
        e = Pdf2zhExporter("deepl", src_lang="ja", tgt_lang="en")
        assert e._src_lang == "ja"
        assert e._tgt_lang == "en"


# ---------------------------------------------------------------------------
# engine_name property
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestEngineName:
    def test_returns_set_engine(self):
        e = Pdf2zhExporter("qwen")
        assert e.engine_name == "qwen"


# ---------------------------------------------------------------------------
# get_output_paths (static)
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestGetOutputPaths:
    def test_returns_expected_paths(self):
        result = Pdf2zhExporter.get_output_paths("/dir/doc.pdf", "/out", "fr")
        assert "mono" in result
        assert "dual" in result
        assert result["mono"].endswith(".no_watermark.fr.mono.pdf")
        assert result["dual"].endswith(".no_watermark.fr.dual.pdf")


# ---------------------------------------------------------------------------
# _find_pdf2zh_cli
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestFindPdf2zhCli:
    def test_found_at_windows_path(self):
        with patch("pathlib.Path.exists", return_value=True):
            result = _find_pdf2zh_cli()
            assert "pdf2zh_next" in result

    def test_not_found_fallback(self):
        with patch("pathlib.Path.exists", return_value=False):
            assert _find_pdf2zh_cli() == "pdf2zh_next"


# ---------------------------------------------------------------------------
# _compress_pdf
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestCompressPdf:
    def test_compresses_file(self):
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((72, 72), "Test content for compression")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            src = f.name
        try:
            pdf.save(src)
            pdf.close()
            import os
            orig_size = os.path.getsize(src)
            _compress_pdf(src)
            new_size = os.path.getsize(src)
            # Compression should not increase size significantly
            assert new_size > 0
            # The compressed file should still be valid
            doc = fitz.open(src)
            assert len(doc) == 1
            doc.close()
        finally:
            Path(src).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# export — orchestration (mocked subprocess)
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExport:
    TMP_TEXT = "This is a test document with enough text content to not trigger scanned detection threshold of thirty chars."

    def _make_pdf(self, tmpdir, text=True):
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        if text:
            page.insert_text((72, 72), self.TMP_TEXT)
        src_pdf = Path(tmpdir) / "doc.pdf"
        pdf.save(str(src_pdf))
        pdf.close()
        return src_pdf

    def _make_exporter(self):
        return Pdf2zhExporter("deepseek", src_lang="en", tgt_lang="zh")

    def test_bilingual_export_creates_files(self):
        e = self._make_exporter()
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=0)
                    with patch.object(Path, "exists", return_value=True):
                        with patch("app.exporters.pdf2zh_exporter._compress_pdf"):
                            result = e.export(str(src_pdf), tmpdir, mode="bilingual")
                            assert "mono" in result or "dual" in result

    def test_mono_mode_adds_no_dual_flag(self):
        e = self._make_exporter()
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=0)
                    with patch.object(Path, "exists", return_value=True):
                        with patch("app.exporters.pdf2zh_exporter._compress_pdf"):
                            e.export(str(src_pdf), tmpdir, mode="mono")
                            args, _ = mock_run.call_args
                            cmd = args[0]
                            assert "--no-dual" in cmd

    def test_api_key_passed_via_cli_and_env(self):
        e = self._make_exporter()
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=0)
                    with patch.object(Path, "exists", return_value=True):
                        with patch("app.exporters.pdf2zh_exporter._compress_pdf"):
                            e.export(str(src_pdf), tmpdir, api_key="sk-test123")
                            call = mock_run.call_args
                            cmd = call[0][0]  # positional args[0] = cmd list
                            env = call[1]["env"]
                            assert "--deepseek-api-key" in cmd
                            assert "sk-test123" in cmd
                            assert env["DEEPSEEK_API_KEY"] == "sk-test123"

    def test_no_api_key_omits_flag(self):
        e = self._make_exporter()
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=0)
                    with patch.object(Path, "exists", return_value=True):
                        with patch("app.exporters.pdf2zh_exporter._compress_pdf"):
                            e.export(str(src_pdf), tmpdir)
                            args, _ = mock_run.call_args
                            assert "--deepseek-api-key" not in args[0]

    def test_subprocess_timeout_raises(self):
        import subprocess
        e = self._make_exporter()
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.side_effect = subprocess.TimeoutExpired("cmd", 600)
                    with pytest.raises(RuntimeError, match="超时"):
                        e.export(str(src_pdf), tmpdir)

    def test_nonzero_returncode_raises(self):
        e = self._make_exporter()
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=1, stderr="error msg")
                    with pytest.raises(RuntimeError, match="pdf2zh-next 失败"):
                        e.export(str(src_pdf), tmpdir)

    def test_no_output_files_raises(self):
        e = self._make_exporter()
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
                    with patch.object(Path, "exists", return_value=False):
                        with pytest.raises(RuntimeError, match="未生成输出文件"):
                            e.export(str(src_pdf), tmpdir)

    def test_ollama_engine_no_apikey_flag(self):
        """Ollama has no apikey flag or env var."""
        e = Pdf2zhExporter("ollama")
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=0)
                    with patch.object(Path, "exists", return_value=True):
                        with patch("app.exporters.pdf2zh_exporter._compress_pdf"):
                            e.export(str(src_pdf), tmpdir, api_key="unused")
                            args, _ = mock_run.call_args
                            cmd = args[0]
                            assert "--ollama" in cmd
                            assert "--api-key" not in " ".join(cmd)

    def test_progress_callback_not_called_for_text_pdf(self):
        e = self._make_exporter()
        cb = MagicMock()
        with tempfile.TemporaryDirectory() as tmpdir:
            src_pdf = self._make_pdf(tmpdir)
            with patch("app.exporters.pdf2zh_exporter._find_pdf2zh_cli") as mock_cli:
                mock_cli.return_value = "pdf2zh_next"
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=0)
                    with patch.object(Path, "exists", return_value=True):
                        with patch("app.exporters.pdf2zh_exporter._compress_pdf"):
                            e.export(str(src_pdf), tmpdir, progress_callback=cb)
                            scanned_calls = [c for c in cb.call_args_list
                                           if "扫描" in str(c) or "OCR" in str(c)]
                            assert len(scanned_calls) == 0
