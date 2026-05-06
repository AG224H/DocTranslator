"""Tests for SegmentMerger — merge rules, style boundaries, validation, author merging."""

import pytest

from app.parsers.pdf_parser import TextBlock
from app.parsers.segment_merger import (
    MergedSegment,
    SegmentMerger,
    _union_bbox,
)


def _tb(text, page=0, bbox=(0, 0, 200, 20), fs=10.0, fn="Arial",
        bold=False, italic=False, color=0, btype="body", zone="main",
        bg=0, align="left"):
    """Factory for TextBlock instances."""
    return TextBlock(
        text=text, page_num=page, bbox=bbox, font_size=fs, font_name=fn,
        is_bold=bold, is_italic=italic, color=color, block_type=btype,
        zone=zone, block_group=bg, alignment=align,
    )


# ---------------------------------------------------------------------------
# _union_bbox
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestUnionBbox:
    def test_simple_union(self):
        a = (0, 0, 100, 20)
        b = (50, 10, 150, 30)
        result = _union_bbox(a, b)
        assert result == (0, 0, 150, 30)

    def test_nested_bbox(self):
        a = (10, 10, 50, 50)
        b = (20, 20, 40, 40)
        result = _union_bbox(a, b)
        assert result == (10, 10, 50, 50)


# ---------------------------------------------------------------------------
# MergedSegment dataclass
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestMergedSegment:
    def test_defaults(self):
        seg = MergedSegment(text="hello")
        assert seg.text == "hello"
        assert seg.segment_type == "paragraph"
        assert seg.font_size == 10.0
        assert seg.is_bold is False

    def test_full_construction(self):
        seg = MergedSegment(
            text="Test",
            page_num=2,
            segment_type="heading",
            font_name="Times",
            is_bold=True,
        )
        assert seg.page_num == 2
        assert seg.segment_type == "heading"
        assert seg.font_name == "Times"
        assert seg.is_bold is True


# ---------------------------------------------------------------------------
# _split_by_style_boundary
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestSplitByStyleBoundary:
    def test_single_block(self):
        blocks = [_tb("hello")]
        result = SegmentMerger._split_by_style_boundary(blocks)
        assert len(result) == 1
        assert len(result[0]) == 1

    def test_same_style_stays_together(self):
        blocks = [_tb("a"), _tb("b"), _tb("c")]
        result = SegmentMerger._split_by_style_boundary(blocks)
        assert len(result) == 1
        assert len(result[0]) == 3

    def test_bold_change_splits(self):
        blocks = [_tb("a", bold=False), _tb("b", bold=True), _tb("c", bold=False)]
        result = SegmentMerger._split_by_style_boundary(blocks)
        assert len(result) == 3

    def test_italic_change_splits(self):
        blocks = [_tb("a", italic=False), _tb("b", italic=True)]
        result = SegmentMerger._split_by_style_boundary(blocks)
        assert len(result) == 2

    def test_font_size_jump_splits(self):
        blocks = [_tb("a", fs=10), _tb("b", fs=16)]
        result = SegmentMerger._split_by_style_boundary(blocks)
        assert len(result) == 2

    def test_small_font_size_diff_no_split(self):
        blocks = [_tb("a", fs=10), _tb("b", fs=13)]
        result = SegmentMerger._split_by_style_boundary(blocks)
        assert len(result) == 1

    def test_color_change_splits(self):
        blocks = [_tb("a", color=0), _tb("b", color=0xFF0000)]
        result = SegmentMerger._split_by_style_boundary(blocks)
        assert len(result) == 2

    def test_color_0_does_not_trigger_split(self):
        """Only non-zero curr.color triggers split; default color=0 is ignored."""
        blocks = [_tb("a", color=0xFF0000), _tb("b", color=0)]
        result = SegmentMerger._split_by_style_boundary(blocks)
        assert len(result) == 1  # curr.color=0 doesn't trigger split


# ---------------------------------------------------------------------------
# merge — basic cases
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestMergeBasics:
    def test_empty_blocks(self):
        mgr = SegmentMerger()
        assert mgr.merge([]) == []

    def test_single_block(self):
        mgr = SegmentMerger()
        segments = mgr.merge([_tb("Hello world")])
        assert len(segments) == 1
        assert segments[0].text == "Hello world"

    def test_two_same_group_blocks_merged(self):
        mgr = SegmentMerger()
        blocks = [_tb("Hello", bg=1), _tb("World", bg=1)]
        segments = mgr.merge(blocks)
        assert len(segments) == 1
        assert segments[0].text == "Hello World"

    def test_different_group_blocks_separate(self):
        mgr = SegmentMerger()
        blocks = [_tb("First", bg=1), _tb("Second", bg=2)]
        segments = mgr.merge(blocks)
        assert len(segments) == 2

    def test_header_footer_preserved_separately(self):
        mgr = SegmentMerger()
        blocks = [
            _tb("Header text", bg=1, zone="header"),
            _tb("Body text", bg=2, zone="main"),
            _tb("Footer text", bg=3, zone="footer"),
        ]
        segments = mgr.merge(blocks)
        assert len(segments) == 3
        assert segments[0].zone == "header"
        assert segments[1].zone == "main"
        assert segments[2].zone == "footer"

    def test_heading_type_preserved(self):
        mgr = SegmentMerger()
        blocks = [_tb("Chapter 1", btype="heading")]
        segments = mgr.merge(blocks)
        assert segments[0].segment_type == "heading"

    def test_table_cell_type_preserved(self):
        mgr = SegmentMerger()
        blocks = [_tb("cell value", btype="table_cell")]
        segments = mgr.merge(blocks)
        assert segments[0].segment_type == "table_cell"


# ---------------------------------------------------------------------------
# merge — context: adjacent blocks with sentence continuation
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestMergeContext:
    def test_adjacent_main_blocks_without_period_merge(self):
        """Two adjacent main blocks where first has no sentence end char should merge."""
        mgr = SegmentMerger()
        blocks = [
            _tb("The quick brown", bbox=(0, 0, 200, 14), fs=10, bg=1),
            _tb("fox jumps over", bbox=(0, 16, 200, 30), fs=10, bg=2),
        ]
        segments = mgr.merge(blocks)
        assert len(segments) == 1

    def test_adjacent_main_blocks_with_period_separate(self):
        """Two blocks where first ends with period should stay separate."""
        mgr = SegmentMerger()
        blocks = [
            _tb("First sentence.", bbox=(0, 0, 200, 14), fs=10, bg=1),
            _tb("Second sentence.", bbox=(0, 40, 200, 54), fs=10, bg=2),
        ]
        segments = mgr.merge(blocks)
        assert len(segments) == 2

    def test_large_y_gap_separates(self):
        mgr = SegmentMerger()
        blocks = [
            _tb("Top block", bbox=(0, 0, 200, 14), fs=10, bg=1),
            _tb("Far block", bbox=(0, 100, 200, 114), fs=10, bg=2),
        ]
        segments = mgr.merge(blocks)
        assert len(segments) == 2

    def test_style_boundary_prevents_merge(self):
        mgr = SegmentMerger()
        blocks = [
            _tb("End of paragraph.", bbox=(0, 0, 200, 14), fs=10, bold=False, bg=1),
            _tb("Bold heading", bbox=(0, 40, 200, 54), fs=18, bold=True, bg=2),
        ]
        segments = mgr.merge(blocks)
        # Different style + large y gap + sentence end → separate
        assert len(segments) == 2


# ---------------------------------------------------------------------------
# _segments_should_merge
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestSegmentsShouldMerge:
    def test_cross_page_continuation(self):
        mgr = SegmentMerger()
        prev = MergedSegment(
            text="The results are shown", source_blocks=[_tb("The results are shown", page=0)],
            page_num=0,
        )
        curr = MergedSegment(
            text="in figure 3 below", source_blocks=[_tb("in figure 3 below", page=1)],
            page_num=1,
        )
        assert mgr._segments_should_merge(prev, curr) is True

    def test_cross_page_sentence_end_prevents(self):
        mgr = SegmentMerger()
        prev = MergedSegment(
            text="End of section.", source_blocks=[_tb("End of section.", page=0)],
            page_num=0,
        )
        curr = MergedSegment(
            text="New section.", source_blocks=[_tb("New section.", page=1)],
            page_num=1,
        )
        assert mgr._segments_should_merge(prev, curr) is False

    def test_different_zone_prevents(self):
        mgr = SegmentMerger()
        prev = MergedSegment(text="a", source_blocks=[_tb("a", zone="main")], zone="main")
        curr = MergedSegment(text="b", source_blocks=[_tb("b", zone="header")], zone="header")
        assert mgr._segments_should_merge(prev, curr) is False

    def test_heading_body_no_merge(self):
        mgr = SegmentMerger()
        prev = MergedSegment(text="Title", source_blocks=[_tb("Title")], segment_type="heading")
        curr = MergedSegment(text="Body", source_blocks=[_tb("Body")], segment_type="paragraph")
        assert mgr._segments_should_merge(prev, curr) is False

    def test_enumerated_items_no_merge(self):
        mgr = SegmentMerger()
        prev = MergedSegment(text="1. First", source_blocks=[_tb("1. First")])
        curr = MergedSegment(text="2. Second", source_blocks=[_tb("2. Second")])
        assert mgr._segments_should_merge(prev, curr) is False


# ---------------------------------------------------------------------------
# _headings_should_merge
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestHeadingsShouldMerge:
    def test_same_group_always_merges(self):
        mgr = SegmentMerger()
        prev = _tb("Chapter", bg=5)
        curr = _tb("One", bg=5)
        assert mgr._headings_should_merge(prev, curr) is True

    def test_same_style_heading_merges(self):
        mgr = SegmentMerger()
        prev = _tb("Long Chapter", bg=10, bbox=(100, 0, 300, 20), fn="Arial",
                   fs=14, bold=True, page=0)
        curr = _tb("Title Line 2", bg=11, bbox=(100, 22, 300, 42), fn="Arial",
                   fs=14, bold=True, page=0)
        assert mgr._headings_should_merge(prev, curr) is True

    def test_different_page_no_merge(self):
        mgr = SegmentMerger()
        prev = _tb("Title", bg=5, page=0)
        curr = _tb("Title cont", bg=6, page=1)
        assert mgr._headings_should_merge(prev, curr) is False

    def test_pure_number_vs_text_no_merge(self):
        mgr = SegmentMerger()
        prev = _tb("123", bg=5, bbox=(100, 0, 130, 20), fs=14, bold=True, fn="Arial")
        curr = _tb("Title", bg=6, bbox=(100, 22, 200, 42), fs=14, bold=True, fn="Times")
        # prev is pure digits, curr is text + different font → no merge
        assert mgr._headings_should_merge(prev, curr) is False


# ---------------------------------------------------------------------------
# _validate_merged
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestValidateMerged:
    def test_single_source_block_passes_through(self):
        mgr = SegmentMerger()
        seg = MergedSegment(text="hello", source_blocks=[_tb("hello")])
        result = mgr._validate_merged([seg])
        assert len(result) == 1
        assert result[0].text == "hello"

    def test_suspicious_pattern_splits_to_fragments(self):
        mgr = SegmentMerger()
        seg = MergedSegment(
            text="End of sentence. lower case is suspicious",
            source_blocks=[_tb("End of sentence."), _tb("lower case is suspicious")],
        )
        result = mgr._validate_merged([seg])
        assert len(result) == 2

    def test_clean_merge_passes(self):
        mgr = SegmentMerger()
        seg = MergedSegment(
            text="This is one complete sentence that continues naturally",
            source_blocks=[_tb("This is one"), _tb("complete sentence")],
        )
        result = mgr._validate_merged([seg])
        assert len(result) == 1


# ---------------------------------------------------------------------------
# _merge_author_blocks
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestMergeAuthorBlocks:
    def test_two_centered_short_lines_merge(self):
        mgr = SegmentMerger()
        mgr._avg_font_size = 10.0
        segs = [
            MergedSegment(
                text="John Smith", source_blocks=[_tb("John Smith", align="center")],
                alignment="center",
            ),
            MergedSegment(
                text="University of X", source_blocks=[_tb("University of X", align="center")],
                alignment="center",
            ),
        ]
        result = mgr._merge_author_blocks(segs)
        assert len(result) == 1
        assert "John Smith" in result[0].text
        assert "University of X" in result[0].text

    def test_long_block_not_merged(self):
        mgr = SegmentMerger()
        mgr._avg_font_size = 10.0
        segs = [
            MergedSegment(
                text="A" * 80, source_blocks=[_tb("A" * 80, align="center")],
                alignment="center",
            ),
            MergedSegment(
                text="B", source_blocks=[_tb("B", align="center")],
                alignment="center",
            ),
        ]
        result = mgr._merge_author_blocks(segs)
        assert len(result) == 2

    def test_non_centered_not_merged(self):
        mgr = SegmentMerger()
        mgr._avg_font_size = 10.0
        segs = [
            MergedSegment(
                text="Left text", source_blocks=[_tb("Left text", align="left")],
                alignment="left",
            ),
            MergedSegment(
                text="Center text", source_blocks=[_tb("Center text", align="center")],
                alignment="center",
            ),
        ]
        result = mgr._merge_author_blocks(segs)
        assert len(result) == 2


# ---------------------------------------------------------------------------
# _should_merge — legacy per-block method
# ---------------------------------------------------------------------------
@pytest.mark.unit
class TestShouldMerge:
    def test_same_block_group_merges(self):
        mgr = SegmentMerger()
        prev = _tb("a", bg=5)
        curr = _tb("b", bg=5)
        assert mgr._should_merge(prev, curr, [prev, curr], 1) is True

    def test_identical_style_merges(self):
        mgr = SegmentMerger()
        prev = _tb("Hello", bg=1, bbox=(0, 0, 100, 14), fn="Arial", fs=10, color=0)
        curr = _tb("World", bg=2, bbox=(0, 16, 100, 30), fn="Arial", fs=10, color=0)
        assert mgr._should_merge(prev, curr, [prev, curr], 1) is True

    def test_no_sentence_end_triggers_merge(self):
        mgr = SegmentMerger()
        prev = _tb("incomplete", bg=1, bbox=(0, 0, 100, 14))
        curr = _tb("sentence", bg=2, bbox=(0, 16, 100, 30))
        assert mgr._should_merge(prev, curr, [prev, curr], 1) is True

    def test_cross_page_continuation_merges(self):
        mgr = SegmentMerger()
        prev = _tb("unfinished", page=0, bg=1)
        curr = _tb("sentence", page=1, bg=2)
        result = mgr._should_merge(prev, curr, [prev, curr], 1)
        assert result is True

    def test_large_y_gap_prevents(self):
        mgr = SegmentMerger()
        prev = _tb("top.", bg=1, bbox=(0, 0, 100, 14), fs=10)  # ends with period
        curr = _tb("Bottom", bg=2, bbox=(0, 60, 100, 74), fs=10, bold=True)  # different style
        # Different style + sentence end + y_diff=60 > 3*line_height(42) → no merge
        assert mgr._should_merge(prev, curr, [prev, curr], 1) is False
