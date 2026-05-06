"""
段落合并器 (SegmentMerger)
- 将 PDF/OCR 产生的文字碎片合并为完整段落再送入翻译引擎
- 合并判定规则：
  1. 同段连续行：相邻块 y 坐标差 ≤ 1.5 倍行高，且 x 在同列范围
  2. 视觉流连续：相邻块字体、字号、颜色完全一致则强制合并
  3. 句子未结束：上一块不以 .!?。！？ 结束
  4. 段落缩进换行：下一块首字母小写，无明显 y 跳跃
  5. 标题/独立块：字号明显大或前后大间距 → 不合并
  6. 表格单元格：位于表格区域内 → 不合并
  7. 跨页段落：当前页最后一块无句号 + 下页第一块首字母小写
- 合并后语义校验：可疑合组退回碎片状态
"""

import re
from dataclasses import dataclass, field

from app.parsers.pdf_parser import TextBlock


SENTENCE_END_CHARS = {".", "!", "?", "。", "！", "？"}

_RE_ENUM_LEAD = re.compile(r'^(H\d+|\d+\.\s|\(\d+\)|\[\d+\])')


def _union_bbox(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    """计算两个包围盒的并集。"""
    return (
        min(a[0], b[0]),
        min(a[1], b[1]),
        max(a[2], b[2]),
        max(a[3], b[3]),
    )


@dataclass
class MergedSegment:
    """合并后的段落。"""
    text: str                          # 合并后完整文本
    source_blocks: list[TextBlock] = field(default_factory=list)
    page_num: int = 0                  # 起始页码
    segment_type: str = "paragraph"    # paragraph | heading | table_cell | list_item
    source_ref: str = ""               # 源引用（docx para_index / xlsx cell_ref 等）
    bbox: tuple[float, float, float, float] = (0, 0, 0, 0)  # 合并后的包围盒
    alignment: str = "left"            # 继承自源块的对齐方式
    zone: str = "main"                 # 页面区域: main | header | footer | left_margin | right_margin
    # 规范样式（合并契约：段内所有 source_blocks 样式一致）
    font_name: str = ""
    font_size: float = 10.0
    is_bold: bool = False
    is_italic: bool = False
    color: int = 0


class SegmentMerger:
    """段落合并器。"""

    def __init__(self, line_height_tolerance: float = 1.5, column_x_tolerance: float = 30.0) -> None:
        self.line_height_tolerance = line_height_tolerance
        self.column_x_tolerance = column_x_tolerance
        self._avg_font_size: float = 10.0

    @staticmethod
    def _split_by_style_boundary(blocks: list[TextBlock]) -> list[list[TextBlock]]:
        """在同一 block_group 内按样式边界拆分为子组。

        当 is_bold / is_italic / color 改变或字号差 > 4pt 时断开，
        防止粗体标题/有色引文与正文合并。"""
        if len(blocks) <= 1:
            return [blocks]
        subgroups: list[list[TextBlock]] = []
        current: list[TextBlock] = [blocks[0]]
        for b in blocks[1:]:
            prev = current[-1]
            style_break = (
                prev.is_bold != b.is_bold
                or prev.is_italic != b.is_italic
                or abs(prev.font_size - b.font_size) > 4.0
                or (prev.color != b.color and b.color != 0)
            )
            if style_break:
                subgroups.append(current)
                current = [b]
            else:
                current.append(b)
        subgroups.append(current)
        return subgroups

    def merge(self, blocks: list[TextBlock]) -> list[MergedSegment]:
        """将文字块列表合并为语义完整的段落列表。"""
        if not blocks:
            return []

        # 计算正文平均字号
        body_blocks = [b for b in blocks if b.block_type == "body"]
        if body_blocks:
            self._avg_font_size = sum(b.font_size for b in body_blocks) / len(body_blocks)
        else:
            self._avg_font_size = sum(b.font_size for b in blocks) / len(blocks)

        # ── 第 0 步：按 block_group 预合并同一文本块的行 ──
        grouped: dict[int, list[TextBlock]] = {}
        group_order: list[int] = []
        for blk in blocks:
            bg = blk.block_group
            if bg not in grouped:
                grouped[bg] = []
                group_order.append(bg)
            grouped[bg].append(blk)

        pre_merged: list[MergedSegment] = []
        for bg in group_order:
            group_blocks = grouped[bg]
            # 同一 block_group 内按样式边界拆分为子组，避免粗体标题与正文合并
            subgroups = self._split_by_style_boundary(group_blocks)
            for sub_blocks in subgroups:
                combined = " ".join(b.text for b in sub_blocks)
                ubbox = sub_blocks[0].bbox
                for b in sub_blocks[1:]:
                    ubbox = _union_bbox(ubbox, b.bbox)
                seg_type = sub_blocks[0].block_type
                if seg_type not in ("heading", "table_cell", "header", "footer", "margin"):
                    seg_type = "paragraph"
                # 颜色使用子组中第一个非零颜色
                rep_color = sub_blocks[0].color
                for b in sub_blocks:
                    if b.color != 0:
                        rep_color = b.color
                        break
                pre_merged.append(MergedSegment(
                    text=combined,
                    source_blocks=list(sub_blocks),
                    page_num=sub_blocks[0].page_num,
                    segment_type=seg_type,
                    bbox=ubbox,
                    alignment=sub_blocks[0].alignment,
                    zone=sub_blocks[0].zone,
                    font_name=sub_blocks[0].font_name,
                    font_size=sub_blocks[0].font_size,
                    is_bold=sub_blocks[0].is_bold,
                    is_italic=sub_blocks[0].is_italic,
                    color=rep_color,
                ))

        # ── 第 1 步：在预合并段上运行合并规则 ──
        segments: list[MergedSegment] = []
        current: MergedSegment | None = None

        for i, seg in enumerate(pre_merged):
            # 页眉/页脚/边距块：独立保持
            if seg.zone in ("header", "footer", "left_margin", "right_margin"):
                if current is not None:
                    segments.append(current)
                    current = None
                segments.append(seg)
                continue

            if current is None:
                current = seg
                continue

            # 尝试合并相邻段
            if self._segments_should_merge(current, seg):
                current.text += " " + seg.text
                current.source_blocks.extend(seg.source_blocks)
                current.bbox = _union_bbox(current.bbox, seg.bbox)
            else:
                segments.append(current)
                current = seg

        if current is not None:
            segments.append(current)

        # 语义校验
        segments = self._validate_merged(segments)
        # 作者/机构信息合并
        segments = self._merge_author_blocks(segments)
        return segments

    def _segments_should_merge(
        self, prev: MergedSegment, curr: MergedSegment,
    ) -> bool:
        """判断两个预合并段是否应合并。"""
        # 不同页面不合并（除非跨页段落续接）
        if prev.page_num != curr.page_num:
            prev_text = prev.text.strip()
            curr_text = curr.text.strip()
            if prev_text and curr_text:
                if (prev_text[-1] not in SENTENCE_END_CHARS
                        and curr_text[0].islower()):
                    return True
            return False

        # 不同区域绝不合并
        if prev.zone != curr.zone:
            return False

        # 页眉/页脚/边距不合并到正文
        if prev.zone != "main" or curr.zone != "main":
            return False

        # y 坐标差（必须为正且合理范围）
        y_diff = curr.bbox[1] - prev.bbox[1]
        if y_diff <= 0 or y_diff > 80:
            return False

        pb = prev.source_blocks[-1]
        cb = curr.source_blocks[0]

        # 标题只与标题合并
        if prev.segment_type == "heading" and curr.segment_type == "heading":
            return self._headings_should_merge(pb, cb)

        # 标题与正文不合并
        if prev.segment_type == "heading" or curr.segment_type == "heading":
            return False

        # 枚举项检测：H1/H2/1./2. 等 → 不合并
        prev_stripped = prev.text.strip()
        curr_stripped = curr.text.strip()
        if _RE_ENUM_LEAD.match(prev_stripped) and _RE_ENUM_LEAD.match(curr_stripped):
            return False

        # 短行标题检测：prev 短且无句末标点，curr 长 → prev 可能是小标题
        if (len(prev_stripped) < 100
                and prev_stripped
                and prev_stripped[-1] not in SENTENCE_END_CHARS
                and len(curr_stripped) > 40):
            return False

        # 字体完全一致且在同行高内 → 强制合并
        if (pb.font_name == cb.font_name
                and abs(pb.font_size - cb.font_size) < 1.0
                and pb.color == cb.color
                and pb.is_bold == cb.is_bold
                and pb.is_italic == cb.is_italic
                and y_diff <= pb.font_size * 2.0):
            return True

        # 常规同行高合并
        line_height = pb.font_size * 1.4
        if y_diff <= self.line_height_tolerance * line_height:
            if prev.text.strip()[-1] not in SENTENCE_END_CHARS:
                return True
            if curr.text.strip() and curr.text.strip()[0].islower():
                return True

        return False

    def _headings_should_merge(self, prev: TextBlock, curr: TextBlock) -> bool:
        """判断两个标题块是否应合并（跨行大标题）。"""
        # 同 block_group 必合并
        if prev.block_group == curr.block_group:
            return True
        if prev.page_num != curr.page_num:
            return False
        y_diff = curr.bbox[1] - prev.bbox[1]
        line_height = max(prev.font_size, curr.font_size) * 1.4
        # x 中心位置差
        prev_cx = (prev.bbox[0] + prev.bbox[2]) / 2
        curr_cx = (curr.bbox[0] + curr.bbox[2]) / 2
        x_ok = abs(prev_cx - curr_cx) < 80  # 同列范围
        # 字号相近且 y 差 ≤ 2 倍行高
        size_ok = abs(prev.font_size - curr.font_size) < 2.0
        y_ok = y_diff > 0 and y_diff <= 2.0 * line_height
        # 内容类型一致（都是纯文本，非纯数字）
        prev_pure_num = prev.text.strip().isdigit()
        curr_pure_num = curr.text.strip().isdigit()
        content_ok = prev_pure_num == curr_pure_num  # 同为数字或同为非数字
        if size_ok and y_ok and x_ok and content_ok:
            return True
        # 字体完全一致 → 强制合并（同一标题跨行）
        if (prev.font_name == curr.font_name
                and abs(prev.font_size - curr.font_size) < 1.0
                and prev.color == curr.color
                and prev.is_bold == curr.is_bold
                and prev.is_italic == curr.is_italic):
            return True
        return False

    def _is_large_font_pair(self, prev: TextBlock, curr: TextBlock) -> bool:
        """检测是否为大字号连续行（如标题下方副标题/引文）。"""
        if prev.page_num != curr.page_num:
            return False
        threshold = self._avg_font_size * 1.4  # 仅显著大于正文的才合并
        if prev.font_size < threshold or curr.font_size < threshold:
            return False
        y_diff = curr.bbox[1] - prev.bbox[1]
        line_height = max(prev.font_size, curr.font_size) * 1.4
        # x 位置必须接近
        prev_cx = (prev.bbox[0] + prev.bbox[2]) / 2
        curr_cx = (curr.bbox[0] + curr.bbox[2]) / 2
        x_ok = abs(prev_cx - curr_cx) < 80
        return y_diff <= 2.0 * line_height and x_ok

    def _merge_author_blocks(self, segments: list[MergedSegment]) -> list[MergedSegment]:
        """合并作者名、机构名等短居中块。"""
        if len(segments) < 2:
            return segments

        result: list[MergedSegment] = []
        pending: list[MergedSegment] = []

        for seg in segments:
            # 判定是否为短居中块
            is_short = len(seg.text) < 60  # 字符数
            is_centered = any(
                b.alignment == "center" for b in seg.source_blocks
            )
            is_not_heading = seg.segment_type != "heading"
            font_ok = all(
                abs(b.font_size - self._avg_font_size) < 6.0
                for b in seg.source_blocks
            )

            if is_short and is_centered and is_not_heading and font_ok:
                pending.append(seg)
            else:
                # 刷新 pending 中的短块
                if pending:
                    result.append(self._collapse_pending(pending))
                    pending.clear()
                result.append(seg)

        if pending:
            result.append(self._collapse_pending(pending))

        return result

    def _collapse_pending(self, pending: list[MergedSegment]) -> MergedSegment:
        """将多个短居中块合并为一个段落。"""
        if len(pending) == 1:
            return pending[0]
        combined_text = "; ".join(s.text for s in pending)
        combined_blocks: list[TextBlock] = []
        ubbox = pending[0].bbox
        for s in pending:
            combined_blocks.extend(s.source_blocks)
            ubbox = _union_bbox(ubbox, s.bbox)
        return MergedSegment(
            text=combined_text,
            source_blocks=combined_blocks,
            page_num=pending[0].page_num,
            segment_type="paragraph",
            bbox=ubbox,
            alignment=pending[0].alignment,
            zone=pending[0].zone,
            font_name=pending[0].font_name,
            font_size=pending[0].font_size,
            is_bold=pending[0].is_bold,
            is_italic=pending[0].is_italic,
            color=pending[0].color,
        )

    def _should_merge(
        self,
        prev: TextBlock,
        curr: TextBlock,
        all_blocks: list[TextBlock],
        curr_idx: int,
    ) -> bool:
        """判断 curr 是否应该合并到 prev 所在段落。"""
        # 规则 0：同一原始文本块（block_group）→ 强制合并
        if prev.block_group == curr.block_group:
            return True

        # 规则 7：跨页合并
        if prev.page_num != curr.page_num:
            # 如果上一页的最后一块末尾无句号，当前页第一块首字母小写 → 跨页合并
            prev_text = prev.text.strip()
            curr_text = curr.text.strip()
            if prev_text and curr_text:
                if (prev_text[-1] not in SENTENCE_END_CHARS
                        and curr_text[0].islower()):
                    return True
            return False

        # 计算 y 坐标差和行高
        y_diff = curr.bbox[1] - prev.bbox[1]
        line_height = prev.font_size * 1.4  # 估算行高
        x_diff = abs(curr.bbox[0] - prev.bbox[0])

        # 规则 2：视觉流连续（字体样式完全一致）→ 强制合并
        if (prev.font_name == curr.font_name
                and abs(prev.font_size - curr.font_size) < 1.0
                and prev.color == curr.color
                and prev.is_bold == curr.is_bold
                and prev.is_italic == curr.is_italic):
            return True

        # 规则 1：同段连续行
        if (y_diff >= 0
                and y_diff <= self.line_height_tolerance * line_height
                and x_diff <= self.column_x_tolerance):
            # 规则 3：上一块没有句子结束符
            if prev.text.strip() and prev.text.strip()[-1] not in SENTENCE_END_CHARS:
                return True

            # 规则 4：下一块首字母小写（缩进换行）
            if curr.text.strip() and curr.text.strip()[0].islower():
                return True

        # 规则 5：y 坐标跳跃过大 → 不合并（独立块）
        if y_diff > 3 * line_height:
            return False

        return False

    def _single_segment(self, block: TextBlock) -> MergedSegment:
        """创建单一块的合并段。"""
        seg_type = block.block_type
        if seg_type not in ("heading", "table_cell", "header", "footer", "margin"):
            seg_type = "paragraph"
        return MergedSegment(
            text=block.text,
            source_blocks=[block],
            page_num=block.page_num,
            segment_type=seg_type,
            bbox=block.bbox,
            alignment=block.alignment,
            zone=block.zone,
            font_name=block.font_name,
            font_size=block.font_size,
            is_bold=block.is_bold,
            is_italic=block.is_italic,
            color=block.color,
        )

    def _validate_merged(self, segments: list[MergedSegment]) -> list[MergedSegment]:
        """语义校验：检查合并段是否有异常，异常段退回到碎片状态。"""
        validated: list[MergedSegment] = []

        for seg in segments:
            if len(seg.source_blocks) <= 1:
                validated.append(seg)
                continue

            # 检查：句号后紧跟小写字母（异常模式）
            text = seg.text
            suspicious = False
            for i, ch in enumerate(text):
                if ch in SENTENCE_END_CHARS and i + 2 < len(text):
                    next_non_space = text[i + 1:].lstrip()
                    if next_non_space and next_non_space[0].islower():
                        suspicious = True
                        break

            if suspicious:
                # 退回为独立碎片（保留各自的 bbox）
                for blk in seg.source_blocks:
                    validated.append(self._single_segment(blk))
            else:
                validated.append(seg)

        return validated
