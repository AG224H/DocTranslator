"""Tests for PdfParser — TextBlock, ParsedPage, ParsedDocument, _is_heading, alignment, parse."""

import tempfile
from pathlib import Path

import pytest

from app.parsers.pdf_parser import ParsedDocument, ParsedPage, PdfParser, TextBlock


# ---------------------------------------------------------------------------
# TextBlock dataclass
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestTextBlock:
    def test_default_values(self):
        tb = TextBlock(text="hello", page_num=0, bbox=(0, 0, 100, 20))
        assert tb.text == "hello"
        assert tb.font_size == 10.0
        assert tb.font_name == ""
        assert tb.is_bold is False
        assert tb.is_italic is False
        assert tb.flags == 0
        assert tb.color == 0
        assert tb.block_type == "body"
        assert tb.heading_level == 0
        assert tb.alignment == "left"
        assert tb.zone == "main"
        assert tb.block_group == 0

    def test_custom_values(self):
        tb = TextBlock(
            text="Title", page_num=2, bbox=(50, 60, 200, 80),
            font_size=18.0, font_name="Arial-Bold", is_bold=True,
            color=0xFF0000, block_type="heading", heading_level=2,
            alignment="center", zone="main", block_group=3,
        )
        assert tb.text == "Title"
        assert tb.page_num == 2
        assert tb.font_size == 18.0
        assert tb.is_bold is True
        assert tb.color == 0xFF0000
        assert tb.block_type == "heading"
        assert tb.heading_level == 2
        assert tb.alignment == "center"
        assert tb.block_group == 3


# ---------------------------------------------------------------------------
# ParsedPage / ParsedDocument dataclasses
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestParsedPage:
    def test_defaults(self):
        pp = ParsedPage(page_num=0, width=595, height=842)
        assert pp.blocks == []
        assert pp.images == []
        assert pp.is_complex is False

    def test_with_blocks(self):
        tb = TextBlock(text="hi", page_num=0, bbox=(0, 0, 10, 10))
        pp = ParsedPage(page_num=0, width=595, height=842, blocks=[tb])
        assert len(pp.blocks) == 1
        assert pp.blocks[0].text == "hi"


@pytest.mark.unit
class TestParsedDocument:
    def test_all_blocks_empty(self):
        doc = ParsedDocument(file_path="x.pdf", total_pages=2)
        assert doc.all_blocks == []

    def test_all_blocks_aggregates(self):
        tb1 = TextBlock(text="a", page_num=0, bbox=(0, 0, 10, 10))
        tb2 = TextBlock(text="b", page_num=1, bbox=(0, 0, 10, 10))
        pp1 = ParsedPage(page_num=0, width=595, height=842, blocks=[tb1])
        pp2 = ParsedPage(page_num=1, width=595, height=842, blocks=[tb2])
        doc = ParsedDocument(file_path="x.pdf", total_pages=2, pages=[pp1, pp2])
        assert len(doc.all_blocks) == 2
        assert doc.all_blocks[0].text == "a"
        assert doc.all_blocks[1].text == "b"


# ---------------------------------------------------------------------------
# PdfParser: init, open, close
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestPdfParserInit:
    def test_init_stores_path(self):
        p = PdfParser("/tmp/test.pdf")
        assert p.file_path == "/tmp/test.pdf"
        assert p._doc is None

    def test_open_close(self):
        import fitz
        pdf = fitz.open()
        pdf.new_page()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            p.open()
            assert p._doc is not None
            p.close()
            assert p._doc is None
        finally:
            Path(path).unlink()


# ---------------------------------------------------------------------------
# _compute_block_alignment (pure logic)
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestComputeBlockAlignment:
    def _ld(self, x0, x1, page_w=595):
        """Helper: create a lines_data dict entry."""
        return {"bbox": (x0, 100, x1, 120), "text": "x", "font_size": 10,
                "font_name": "Arial", "is_bold": False, "is_italic": False,
                "flags": 0, "color": 0}

    def test_empty_lines(self):
        p = PdfParser("/fake.pdf")
        assert p._compute_block_alignment([], 595) == "left"

    def test_single_line_defaults_left(self):
        p = PdfParser("/fake.pdf")
        assert p._compute_block_alignment([self._ld(72, 200)], 595) == "left"

    def test_left_aligned(self):
        p = PdfParser("/fake.pdf")
        lines = [self._ld(72, 200), self._ld(72, 300), self._ld(72, 250)]
        assert p._compute_block_alignment(lines, 595) == "left"

    def test_right_aligned(self):
        p = PdfParser("/fake.pdf")
        lines = [self._ld(400, 523), self._ld(380, 523), self._ld(420, 523)]
        assert p._compute_block_alignment(lines, 595) == "right"

    def test_center_aligned(self):
        p = PdfParser("/fake.pdf")
        center_x = 595 / 2
        lines = [
            self._ld(center_x - 80, center_x + 80),
            self._ld(center_x - 70, center_x + 70),
        ]
        assert p._compute_block_alignment(lines, 595) == "center"

    def test_justify_wide_block(self):
        p = PdfParser("/fake.pdf")
        lines = [self._ld(40, 580), self._ld(42, 578)]
        assert p._compute_block_alignment(lines, 595) == "justify"

    def test_narrow_right_of_center(self):
        p = PdfParser("/fake.pdf")
        lines = [self._ld(400, 420), self._ld(400, 420)]
        assert p._compute_block_alignment(lines, 595) == "right"


# ---------------------------------------------------------------------------
# _is_heading (pure logic)
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestIsHeading:
    def _tb(self, text, font_size=10, is_bold=False):
        return TextBlock(text=text, page_num=0, bbox=(0, 0, 100, 20),
                         font_size=font_size, is_bold=is_bold)

    def test_large_font_relative(self):
        p = PdfParser("/fake.pdf")
        # 14 >= 10 * 1.2 → heading
        assert p._is_heading(self._tb("Title", font_size=14), avg_size=10) is True

    def test_absolute_threshold_bold(self):
        p = PdfParser("/fake.pdf")
        assert p._is_heading(self._tb("Title", font_size=13, is_bold=True), avg_size=10) is True

    def test_short_bold_above_avg(self):
        p = PdfParser("/fake.pdf")
        assert p._is_heading(self._tb("Hi", font_size=11, is_bold=True), avg_size=10) is True

    def test_numbered_heading(self):
        p = PdfParser("/fake.pdf")
        assert p._is_heading(self._tb("1.1 Introduction", font_size=11), avg_size=10) is True

    def test_plain_body_text(self):
        p = PdfParser("/fake.pdf")
        assert p._is_heading(self._tb("This is normal body text", font_size=10), avg_size=10) is False

    def test_long_text_not_heading(self):
        p = PdfParser("/fake.pdf")
        # font_size=11 < avg_size*1.2 (12), not bold, no number prefix → not heading
        long_text = "a" * 200
        assert p._is_heading(self._tb(long_text, font_size=11), avg_size=10) is False


# ---------------------------------------------------------------------------
# _guess_heading_level (pure logic)
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestGuessHeadingLevel:
    def _tb(self, font_size):
        return TextBlock(text="x", page_num=0, bbox=(0, 0, 10, 10), font_size=font_size)

    def test_level_1(self):
        p = PdfParser("/fake.pdf")
        assert p._guess_heading_level(self._tb(20), avg_size=10) == 1

    def test_level_2(self):
        p = PdfParser("/fake.pdf")
        assert p._guess_heading_level(self._tb(17), avg_size=10) == 2

    def test_level_3(self):
        p = PdfParser("/fake.pdf")
        assert p._guess_heading_level(self._tb(14), avg_size=10) == 3

    def test_level_4(self):
        p = PdfParser("/fake.pdf")
        assert p._guess_heading_level(self._tb(12), avg_size=10) == 4

    def test_level_5(self):
        p = PdfParser("/fake.pdf")
        assert p._guess_heading_level(self._tb(10), avg_size=10) == 5


# ---------------------------------------------------------------------------
# parse_text_only
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestParseTextOnly:
    def test_extracts_text_from_pdf(self):
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((72, 72), "Hello World")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            result = p.parse_text_only()
            assert "Hello World" in result
            p.close()
        finally:
            Path(path).unlink()

    def test_auto_opens_if_closed(self):
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((72, 72), "Auto open test")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            result = p.parse_text_only()
            assert "Auto open test" in result
            p.close()
        finally:
            Path(path).unlink()

    def test_multi_page(self):
        import fitz
        pdf = fitz.open()
        p1 = pdf.new_page()
        p1.insert_text((72, 72), "Page One")
        p2 = pdf.new_page()
        p2.insert_text((72, 72), "Page Two")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            result = p.parse_text_only()
            assert "Page One" in result
            assert "Page Two" in result
            p.close()
        finally:
            Path(path).unlink()


# ---------------------------------------------------------------------------
# parse — full document parsing
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestParse:
    def test_parse_simple_one_page(self):
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        page_w = page.rect.width
        page_h = page.rect.height
        page.insert_text((72, 72), "Simple test page content")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            doc = p.parse()
            assert doc.file_path == path
            assert doc.total_pages == 1
            assert len(doc.pages) == 1
            assert doc.pages[0].page_num == 0
            assert doc.pages[0].width == page_w
            assert doc.pages[0].height == page_h
            assert len(doc.pages[0].blocks) >= 1
            p.close()
        finally:
            Path(path).unlink()

    def test_parse_multi_page(self):
        import fitz
        pdf = fitz.open()
        pdf.new_page()
        pdf.new_page()
        pdf.new_page()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            doc = p.parse()
            assert doc.total_pages == 3
            assert len(doc.pages) == 3
            assert doc.pages[0].page_num == 0
            assert doc.pages[1].page_num == 1
            assert doc.pages[2].page_num == 2
            p.close()
        finally:
            Path(path).unlink()

    def test_parse_no_text_pages(self):
        """Empty pages produce no blocks but still parse correctly."""
        import fitz
        pdf = fitz.open()
        pdf.new_page()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            doc = p.parse()
            assert doc.total_pages == 1
            assert doc.pages[0].blocks == []
            p.close()
        finally:
            Path(path).unlink()

    def test_has_text_layer_true(self):
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((72, 72), "Text layer exists")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            doc = p.parse()
            assert doc.has_text_layer is True
            assert len(doc.all_blocks) >= 1
            p.close()
        finally:
            Path(path).unlink()

    def test_heading_detected_by_size(self):
        """Block with large font becomes heading (placed below header zone)."""
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        # Place heading at y=150 to avoid header zone (y < 0.08*842=67)
        page.insert_text((72, 150), "BIG TITLE", fontsize=24)
        for i in range(15):
            page.insert_text((72, 200 + i * 18), f"Normal body text line {i}", fontsize=10)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            doc = p.parse()
            headings = [b for b in doc.all_blocks if b.block_type == "heading"]
            assert len(headings) >= 1
            p.close()
        finally:
            Path(path).unlink()


# ---------------------------------------------------------------------------
# render_page_as_image
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestRenderPageAsImage:
    def test_renders_page(self):
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((72, 72), "Render test")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            img = p.render_page_as_image(0, dpi=72)
            assert img.width > 0
            assert img.height > 0
            assert img.mode == "RGB"
            p.close()
        finally:
            Path(path).unlink()

    def test_auto_opens(self):
        import fitz
        pdf = fitz.open()
        pdf.new_page()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            img = p.render_page_as_image(0, dpi=72)
            assert img.width > 0
            p.close()
        finally:
            Path(path).unlink()


# ---------------------------------------------------------------------------
# parse_scanned
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestParseScanned:
    def test_returns_image_list(self):
        import fitz
        pdf = fitz.open()
        pdf.new_page()
        pdf.new_page()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            pages = p.parse_scanned()
            assert len(pages) == 2
            assert pages[0]["page_num"] == 0
            assert pages[1]["page_num"] == 1
            assert pages[0]["width"] > 0
            assert pages[0]["height"] > 0
            p.close()
        finally:
            Path(path).unlink()


# ---------------------------------------------------------------------------
# _extract_page_blocks zone classification
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestExtractPageBlocksZones:
    def test_header_zone(self):
        """Text near top of page classified as header."""
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        # Insert text in top 5% of page
        page.insert_text((72, 10), "Header Text", fontsize=8)
        page.insert_text((72, 400), "Body text", fontsize=10)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            doc = p.parse()
            headers = [b for b in doc.all_blocks if b.zone == "header"]
            bodies = [b for b in doc.all_blocks if b.zone == "main"]
            assert len(headers) >= 1
            assert len(bodies) >= 1
            p.close()
        finally:
            Path(path).unlink()

    def test_footer_zone(self):
        """Text near bottom of page classified as footer."""
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((72, 800), "Footer Text", fontsize=8)
        page.insert_text((72, 400), "Body", fontsize=10)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            doc = p.parse()
            footers = [b for b in doc.all_blocks if b.zone == "footer"]
            assert len(footers) >= 1
            p.close()
        finally:
            Path(path).unlink()

    def test_blocks_sorted_by_position(self):
        """Blocks returned sorted by y then x."""
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((72, 500), "Bottom", fontsize=10)
        page.insert_text((72, 100), "Top", fontsize=10)
        page.insert_text((72, 300), "Middle", fontsize=10)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            path = f.name
        try:
            pdf.save(path)
            pdf.close()
            p = PdfParser(path)
            doc = p.parse()
            texts = [b.text for b in doc.all_blocks]
            assert texts[0] == "Top"
            assert texts[-1] == "Bottom"
            p.close()
        finally:
            Path(path).unlink()
