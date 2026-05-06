"""Tests for MarkdownExporter — segment parsing, translation, bilingual writing."""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.exporters.markdown_exporter import MarkdownExporter


class FakeEngine:
    def translate(self, text, src, tgt):
        return f"[{tgt}] {text}"


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def exporter(engine):
    return MarkdownExporter(engine, src_lang="en", tgt_lang="zh")


# ---------------------------------------------------------------------------
# __init__
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestInit:
    def test_basic_init(self):
        e = MarkdownExporter("eng", "en", "zh")
        assert e.engine == "eng"
        assert e.src_lang == "en"
        assert e.tgt_lang == "zh"
        assert e.use_docling is False
        assert e.use_marker is False
        assert e.progress_callback is None

    def test_init_with_options(self):
        cb = lambda a, b, c: None
        e = MarkdownExporter("eng", "en", "zh", use_docling=True, use_marker=True, progress_callback=cb)
        assert e.use_docling is True
        assert e.use_marker is True
        assert e.progress_callback is cb


# ---------------------------------------------------------------------------
# _parse_markdown_to_segments (static, pure function)
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestParseMarkdownToSegments:
    def test_empty_string(self):
        assert MarkdownExporter._parse_markdown_to_segments("") == []

    def test_single_paragraph(self):
        result = MarkdownExporter._parse_markdown_to_segments("Hello world")
        assert result == [{"type": "text", "content": "Hello world"}]

    def test_multiline_paragraph(self):
        result = MarkdownExporter._parse_markdown_to_segments("Line 1\nLine 2\nLine 3")
        assert result == [{"type": "text", "content": "Line 1\nLine 2\nLine 3"}]

    def test_paragraphs_separated_by_blank_line(self):
        md = "Para 1\n\nPara 2"
        result = MarkdownExporter._parse_markdown_to_segments(md)
        assert len(result) == 2
        assert result[0]["content"] == "Para 1"
        assert result[1]["content"] == "Para 2"

    def test_heading_h1(self):
        result = MarkdownExporter._parse_markdown_to_segments("# Title")
        assert result == [{"type": "heading", "content": "Title", "level": 1}]

    def test_heading_h2(self):
        result = MarkdownExporter._parse_markdown_to_segments("## Section")
        assert result == [{"type": "heading", "content": "Section", "level": 2}]

    def test_heading_h3(self):
        result = MarkdownExporter._parse_markdown_to_segments("### Subsection")
        assert result == [{"type": "heading", "content": "Subsection", "level": 3}]

    def test_heading_followed_by_text(self):
        md = "# Title\n\nBody text"
        result = MarkdownExporter._parse_markdown_to_segments(md)
        assert len(result) == 2
        assert result[0]["type"] == "heading"
        assert result[1]["type"] == "text"

    def test_image(self):
        result = MarkdownExporter._parse_markdown_to_segments("![alt](path/img.png)")
        assert result == [{"type": "image", "content": "![alt](path/img.png)"}]

    def test_table_single_line(self):
        result = MarkdownExporter._parse_markdown_to_segments("| A | B |")
        assert result == [{"type": "table", "content": "| A | B |"}]

    def test_table_multi_line(self):
        md = "| A | B |\n| 1 | 2 |"
        result = MarkdownExporter._parse_markdown_to_segments(md)
        assert len(result) == 1
        assert result[0]["type"] == "table"
        assert "\n" in result[0]["content"]

    def test_table_after_text(self):
        md = "Some text\n\n| A | B |"
        result = MarkdownExporter._parse_markdown_to_segments(md)
        assert len(result) == 2
        assert result[0]["type"] == "text"
        assert result[1]["type"] == "table"

    def test_mixed_content(self):
        md = "# Title\n\nParagraph text here.\n\n![img](a.png)\n\n| X | Y |\n| 1 | 2 |\n\nFooter text"
        result = MarkdownExporter._parse_markdown_to_segments(md)
        types = [s["type"] for s in result]
        assert types == ["heading", "text", "image", "table", "text"]

    def test_consecutive_blank_lines(self):
        md = "A\n\n\n\nB"
        result = MarkdownExporter._parse_markdown_to_segments(md)
        assert len(result) == 2


# ---------------------------------------------------------------------------
# _translate_content
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestTranslateContent:
    def test_text_segment_translated(self, exporter):
        segs = [{"type": "text", "content": "Hello"}]
        result = exporter._translate_content(segs)
        assert result == ["[zh] Hello"]

    def test_heading_segment_translated(self, exporter):
        segs = [{"type": "heading", "content": "Title", "level": 1}]
        result = exporter._translate_content(segs)
        assert result == ["[zh] Title"]

    def test_table_segment_translated(self, exporter):
        segs = [{"type": "table", "content": "| A | B |"}]
        result = exporter._translate_content(segs)
        assert result == ["[zh] | A | B |"]

    def test_image_preserved_as_is(self, exporter):
        segs = [{"type": "image", "content": "![img](a.png)"}]
        result = exporter._translate_content(segs)
        assert result == ["![img](a.png)"]

    def test_unknown_type_preserved(self, exporter):
        segs = [{"type": "unknown", "content": "stuff"}]
        result = exporter._translate_content(segs)
        assert result == ["stuff"]

    def test_progress_callback_called(self):
        cb = MagicMock()
        e = MarkdownExporter(FakeEngine(), "en", "zh", progress_callback=cb)
        segs = [
            {"type": "text", "content": "A"},
            {"type": "text", "content": "B"},
            {"type": "image", "content": "![x](x.png)"},
            {"type": "text", "content": "C"},
        ]
        e._translate_content(segs)
        assert cb.call_count == 3  # 3 translatable segments

    def test_mixed_segments_order_preserved(self, exporter):
        segs = [
            {"type": "heading", "content": "H", "level": 1},
            {"type": "image", "content": "![i](i.png)"},
            {"type": "text", "content": "Body"},
            {"type": "table", "content": "|X|Y|"},
        ]
        result = exporter._translate_content(segs)
        assert len(result) == 4
        assert result[1] == "![i](i.png)"  # image not translated
        assert result[0] == "[zh] H"


# ---------------------------------------------------------------------------
# _write_markdown (static)
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestWriteMarkdown:
    def test_translated_mode_text(self):
        segs = [{"type": "text", "content": "Hello"}]
        trans = ["[zh] Hello"]
        with tempfile.NamedTemporaryFile(suffix=".md", delete=False, mode="w") as f:
            path = Path(f.name)
        try:
            MarkdownExporter._write_markdown(segs, trans, path, Path("/tmp"), "translated")
            content = path.read_text("utf-8")
            assert "[zh] Hello" in content
            assert ">" not in content
        finally:
            path.unlink()

    def test_bilingual_mode_text(self):
        segs = [{"type": "text", "content": "Hello"}]
        trans = ["[zh] Hello"]
        with tempfile.NamedTemporaryFile(suffix=".md", delete=False, mode="w") as f:
            path = Path(f.name)
        try:
            MarkdownExporter._write_markdown(segs, trans, path, Path("/tmp"), "bilingual")
            content = path.read_text("utf-8")
            assert "> Hello" in content
            assert "[zh] Hello" in content
        finally:
            path.unlink()

    def test_translated_heading(self):
        segs = [{"type": "heading", "content": "Intro", "level": 2}]
        trans = ["[zh] Intro"]
        with tempfile.NamedTemporaryFile(suffix=".md", delete=False, mode="w") as f:
            path = Path(f.name)
        try:
            MarkdownExporter._write_markdown(segs, trans, path, Path("/tmp"), "translated")
            content = path.read_text("utf-8")
            assert "## [zh] Intro" in content
        finally:
            path.unlink()

    def test_bilingual_heading(self):
        segs = [{"type": "heading", "content": "Intro", "level": 2}]
        trans = ["[zh] Intro"]
        with tempfile.NamedTemporaryFile(suffix=".md", delete=False, mode="w") as f:
            path = Path(f.name)
        try:
            MarkdownExporter._write_markdown(segs, trans, path, Path("/tmp"), "bilingual")
            content = path.read_text("utf-8")
            assert "> ## Intro" in content
            assert "## [zh] Intro" in content
        finally:
            path.unlink()

    def test_translated_table(self):
        segs = [{"type": "table", "content": "| A | B |\n| 1 | 2 |"}]
        trans = ["[zh] | A | B |\n[zh] | 1 | 2 |"]
        with tempfile.NamedTemporaryFile(suffix=".md", delete=False, mode="w") as f:
            path = Path(f.name)
        try:
            MarkdownExporter._write_markdown(segs, trans, path, Path("/tmp"), "translated")
            content = path.read_text("utf-8")
            assert "[zh]" in content
            assert "原文" not in content
        finally:
            path.unlink()

    def test_bilingual_table(self):
        segs = [{"type": "table", "content": "| A | B |"}]
        trans = ["[zh] | A | B |"]
        with tempfile.NamedTemporaryFile(suffix=".md", delete=False, mode="w") as f:
            path = Path(f.name)
        try:
            MarkdownExporter._write_markdown(segs, trans, path, Path("/tmp"), "bilingual")
            content = path.read_text("utf-8")
            assert "原文" in content
            assert "译文" in content
        finally:
            path.unlink()

    def test_image_preserved(self):
        segs = [{"type": "image", "content": "![img](img/x.png)"}]
        trans = ["![img](img/x.png)"]
        with tempfile.NamedTemporaryFile(suffix=".md", delete=False, mode="w") as f:
            path = Path(f.name)
        try:
            MarkdownExporter._write_markdown(segs, trans, path, Path("/tmp"), "translated")
            content = path.read_text("utf-8")
            assert "![img](img/x.png)" in content
        finally:
            path.unlink()


# ---------------------------------------------------------------------------
# _get_pandoc_path (static)
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestGetPandocPath:
    def test_bundled_pandoc_found(self):
        with patch("pathlib.Path.exists", return_value=True):
            with patch("app.exporters.markdown_exporter.Path", wraps=Path):
                with patch.object(Path, "exists", return_value=True):
                    path = MarkdownExporter._get_pandoc_path()
                    assert "pandoc" in str(path)

    def test_system_pandoc_found(self):
        with patch.object(Path, "exists", return_value=False):
            with patch("shutil.which", return_value="/usr/bin/pandoc"):
                path = MarkdownExporter._get_pandoc_path()
                assert path == Path("/usr/bin/pandoc")

    def test_not_found_raises(self):
        with patch.object(Path, "exists", return_value=False):
            with patch("shutil.which", return_value=None):
                with pytest.raises(FileNotFoundError, match="未找到 pandoc"):
                    MarkdownExporter._get_pandoc_path()


# ---------------------------------------------------------------------------
# pdf_to_markdown orchestration
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestPdfToMarkdown:
    def test_default_pymupdf4llm_path(self, exporter):
        """Default path uses pymupdf4llm extraction."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(exporter, "_extract_with_pymupdf4llm") as mock_extract:
                mock_extract.return_value = [{"type": "text", "content": "Hello"}]
                with patch.object(exporter, "_translate_content") as mock_translate:
                    mock_translate.return_value = ["[zh] Hello"]
                    with patch.object(exporter, "_write_markdown"):
                        result = exporter.pdf_to_markdown("/fake/doc.pdf", tmpdir)
                        assert result.endswith(".md")
                        mock_extract.assert_called_once()

    def test_docling_path(self):
        """use_docling=True uses docling extraction."""
        e = MarkdownExporter(FakeEngine(), "en", "zh", use_docling=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(e, "_extract_with_docling") as mock_extract:
                mock_extract.return_value = [{"type": "text", "content": "Hi"}]
                with patch.object(e, "_translate_content") as mock_trans:
                    mock_trans.return_value = ["[zh] Hi"]
                    with patch.object(e, "_write_markdown"):
                        e.pdf_to_markdown("/fake/doc.pdf", tmpdir)
                        mock_extract.assert_called_once()

    def test_marker_path(self):
        """use_marker=True uses marker extraction."""
        e = MarkdownExporter(FakeEngine(), "en", "zh", use_marker=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(e, "_extract_with_marker") as mock_extract:
                mock_extract.return_value = [{"type": "text", "content": "Hi"}]
                with patch.object(e, "_translate_content") as mock_trans:
                    mock_trans.return_value = ["[zh] Hi"]
                    with patch.object(e, "_write_markdown"):
                        e.pdf_to_markdown("/fake/doc.pdf", tmpdir)
                        mock_extract.assert_called_once()

    def test_progress_callback_called(self):
        """Progress callback is invoked during extraction."""
        cb = MagicMock()
        e = MarkdownExporter(FakeEngine(), "en", "zh", progress_callback=cb)
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(e, "_extract_with_pymupdf4llm") as mock_extract:
                mock_extract.return_value = [{"type": "text", "content": "Hi"}]
                with patch.object(e, "_translate_content") as mock_trans:
                    mock_trans.return_value = ["[zh] Hi"]
                    with patch.object(e, "_write_markdown"):
                        e.pdf_to_markdown("/fake/doc.pdf", tmpdir)
                        assert cb.call_count >= 2  # status before + after


# ---------------------------------------------------------------------------
# word_to_markdown orchestration
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestWordToMarkdown:
    def test_successful_conversion(self, exporter):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(exporter, "_get_pandoc_path") as mock_pandoc:
                mock_pandoc.return_value = Path("/fake/pandoc")
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=0)
                    with patch("pathlib.Path.read_text") as mock_read:
                        mock_read.return_value = "# Test\n\nBody"
                        with patch("pathlib.Path.unlink"):
                            with patch.object(exporter, "_write_markdown"):
                                with patch.object(exporter, "_translate_content") as mock_trans:
                                    mock_trans.return_value = ["[zh] Test", "[zh] Body"]
                                    result = exporter.word_to_markdown("/fake/doc.docx", tmpdir)
                                    assert result.endswith(".md")
                                    mock_run.assert_called_once()

    def test_pandoc_failure_raises(self, exporter):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(exporter, "_get_pandoc_path") as mock_pandoc:
                mock_pandoc.return_value = Path("/fake/pandoc")
                with patch("subprocess.run") as mock_run:
                    mock_run.return_value = MagicMock(returncode=1, stderr="error")
                    with pytest.raises(RuntimeError, match="pandoc 转换失败"):
                        exporter.word_to_markdown("/fake/doc.docx", tmpdir)
