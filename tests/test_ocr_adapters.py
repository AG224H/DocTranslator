"""
OCR 引擎适配器测试
- 验证所有 OCR 引擎实现统一接口
- 测试基类行为
"""

import pytest

from app.ocr.base import BaseOcrEngine, OcrTextBlock, OcrResult
from app.ocr.paddle_ocr import PaddleOcrAdapter


ALL_ADAPTERS = [
    PaddleOcrAdapter,
]


@pytest.mark.unit
class TestOcrBaseClasses:
    """OCR 基类单元测试。"""

    def test_ocr_text_block(self):
        block = OcrTextBlock(text="Hello", bbox=(10, 20, 100, 50), confidence=0.95)
        assert block.text == "Hello"
        assert block.bbox == (10, 20, 100, 50)
        assert block.confidence == 0.95

    def test_ocr_result_empty(self):
        result = OcrResult()
        assert result.blocks == []
        assert result.total_text == ""
        assert result.avg_confidence == 0.0

    def test_ocr_result_with_blocks(self):
        blocks = [
            OcrTextBlock(text="A", bbox=(0, 0, 10, 10), confidence=0.9),
            OcrTextBlock(text="B", bbox=(0, 15, 10, 25), confidence=0.8),
        ]
        result = OcrResult(blocks=blocks, total_text="A\nB", avg_confidence=0.85)
        assert len(result.blocks) == 2
        assert result.avg_confidence == 0.85


@pytest.mark.unit
class TestOcrAdapters:
    """所有 OCR 引擎接口一致性测试。"""

    @pytest.mark.parametrize("adapter_cls", ALL_ADAPTERS)
    def test_implements_base_interface(self, adapter_cls):
        """验证每个适配器都实现了 BaseOcrEngine 接口。"""
        assert issubclass(adapter_cls, BaseOcrEngine)

    @pytest.mark.parametrize("adapter_cls", ALL_ADAPTERS)
    def test_has_name_property(self, adapter_cls):
        """验证每个适配器都有 name 属性。"""
        assert hasattr(adapter_cls, "name") or hasattr(adapter_cls, "_name")

    @pytest.mark.parametrize("adapter_cls", ALL_ADAPTERS)
    def test_has_recognize_method(self, adapter_cls):
        """验证每个适配器都有 recognize 方法。"""
        assert hasattr(adapter_cls, "recognize")

    @pytest.mark.parametrize("adapter_cls", ALL_ADAPTERS)
    def test_has_is_downloaded_method(self, adapter_cls):
        """验证每个适配器都有 is_downloaded 方法。"""
        assert hasattr(adapter_cls, "is_downloaded")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
