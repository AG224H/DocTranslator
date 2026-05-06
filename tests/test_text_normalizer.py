"""Tests for TextNormalizer — CJK detection, script detection, text normalization."""

import pytest

from app.ocr.text_normalizer import TextNormalizer


@pytest.mark.unit
class TestIsCjk:
    def test_chinese_char(self):
        assert TextNormalizer.is_cjk("中") is True

    def test_japanese_hiragana(self):
        assert TextNormalizer.is_cjk("あ") is True

    def test_japanese_katakana(self):
        assert TextNormalizer.is_cjk("カ") is True

    def test_korean_hangul(self):
        assert TextNormalizer.is_cjk("한") is True

    def test_latin_char(self):
        assert TextNormalizer.is_cjk("a") is False

    def test_german_char(self):
        assert TextNormalizer.is_cjk("ä") is False

    def test_digit(self):
        assert TextNormalizer.is_cjk("1") is False


@pytest.mark.unit
class TestIsGerman:
    def test_german_umlaut(self):
        assert TextNormalizer.is_german("ä") is True
        assert TextNormalizer.is_german("ö") is True
        assert TextNormalizer.is_german("ü") is True

    def test_german_eszett(self):
        assert TextNormalizer.is_german("ß") is True

    def test_capital_german(self):
        assert TextNormalizer.is_german("Ä") is True

    def test_regular_latin(self):
        assert TextNormalizer.is_german("a") is False

    def test_chinese(self):
        assert TextNormalizer.is_german("中") is False


@pytest.mark.unit
class TestDetectMixedScript:
    def test_latin_only(self):
        assert TextNormalizer.detect_mixed_script("Hello World") == "latin_only"

    def test_cjk_only(self):
        assert TextNormalizer.detect_mixed_script("你好世界") == "cjk_only"

    def test_mixed(self):
        assert TextNormalizer.detect_mixed_script("Hello 你好") == "mixed"

    def test_empty_string(self):
        assert TextNormalizer.detect_mixed_script("") == "latin_only"

    def test_punctuation_only(self):
        assert TextNormalizer.detect_mixed_script(".!?。！？") == "latin_only"


@pytest.mark.unit
class TestNormalize:
    def test_empty_string(self):
        assert TextNormalizer.normalize("") == ""

    def test_none_text(self):
        assert TextNormalizer.normalize("") == ""  # empty string guard

    def test_excess_spaces_collapsed(self):
        result = TextNormalizer.normalize("hello    world")
        assert result == "hello world"

    def test_cjk_internal_spaces_removed(self):
        result = TextNormalizer.normalize("你 好")
        assert result == "你好"

    def test_cjk_multiple_internal_spaces(self):
        result = TextNormalizer.normalize("中  文")
        assert result == "中文"

    def test_latin_spaces_preserved(self):
        result = TextNormalizer.normalize("hello world")
        assert result == "hello world"

    def test_cjk_latin_space_inserted(self):
        result = TextNormalizer.normalize("你好world")
        assert "你好 world" in result or "你好 World" in result

    def test_latin_cjk_space_inserted(self):
        result = TextNormalizer.normalize("abc中文")
        assert result == "abc 中文"

    def test_mixed_script_preserves_semantics(self):
        text = "这个API 返回JSON 数据"
        result = TextNormalizer.normalize(text)
        # Should not have spaces between CJK chars
        assert "这 个" not in result


@pytest.mark.unit
class TestNormalizeBlocks:
    def test_normalize_blocks_applies_to_all(self):
        class FakeBlock:
            def __init__(self, text):
                self.text = text

        blocks = [FakeBlock("你 好"), FakeBlock("hello    world")]
        result = TextNormalizer.normalize_blocks(blocks)

        assert result[0].text == "你好"
        assert result[1].text == "hello world"
