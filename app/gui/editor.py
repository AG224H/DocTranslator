"""ReviewEditor - Translation review and export dialog."""

import os
from pathlib import Path
from typing import Optional
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QWidget, QSplitter, QTextEdit, QFrame,
    QMessageBox, QComboBox, QProgressBar, QApplication,
)
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot, QThread
from PyQt6.QtGui import QFont, QPixmap, QImage, QColor, QPalette

from app.parsers.segment_merger import MergedSegment


# Paragraph edit state tracking

class SegmentEditState:
    """Single segment edit state."""
    __slots__ = ("original", "translated", "original_translated", "status", "source")

    def __init__(self, original: str, translated: str) -> None:
        self.original = original
        self.translated = translated
        self.original_translated = translated  # engine original translation (immutable baseline)
        self.status = "confirmed"  # confirmed | modified | tm | skipped
        self.source = ""  # engine name


class SegmentRow(QFrame):
    """Single segment side-by-side edit row."""

    restore_requested = pyqtSignal(int)  # emits row_index
    translation_changed = pyqtSignal(int, str)  # (row_index, new_text)

    def __init__(self, seg_index: int, state: SegmentEditState, parent=None) -> None:
        super().__init__(parent)
        self._index = seg_index
        self._state = state
        self._setup_ui()
        self._update_status()

    def _setup_ui(self) -> None:
        self.setFrameStyle(QFrame.Shape.Box | QFrame.Shadow.Plain)
        self.setStyleSheet("SegmentRow { background: white; border: 1px solid #e0e0e0; border-radius: 4px; margin: 2px 0; }")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(8)

        # Index number
        idx_label = QLabel(f"[{self._index + 1}]")
        idx_label.setFixedWidth(40)
        idx_label.setAlignment(Qt.AlignmentFlag.AlignTop)
        idx_label.setStyleSheet("color: #999; font-size: 11px; border: none;")
        layout.addWidget(idx_label)

        # Left: original text
        self._orig_edit = QTextEdit()
        self._orig_edit.setPlainText(self._state.original)
        self._orig_edit.setReadOnly(True)
        self._orig_edit.setMaximumHeight(120)
        self._orig_edit.setMinimumWidth(200)
        self._orig_edit.setStyleSheet("QTextEdit { background: #f8f8f8; border: 1px solid #ddd; font-size: 12px; }")
        layout.addWidget(self._orig_edit, stretch=2)

        # Right: translation (editable)
        self._trans_edit = QTextEdit()
        self._trans_edit.setPlainText(self._state.translated)
        self._trans_edit.setMaximumHeight(120)
        self._trans_edit.setMinimumWidth(200)
        self._trans_edit.setStyleSheet("QTextEdit { border: 1px solid #c0d0c0; font-size: 12px; }")
        self._trans_edit.textChanged.connect(self._on_text_changed)
        layout.addWidget(self._trans_edit, stretch=2)

        # Control panel
        ctrl_panel = QVBoxLayout()
        ctrl_panel.setSpacing(4)

        self._status_label = QLabel("OK")
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status_label.setStyleSheet("font-size: 14px; font-weight: bold; border: none;")
        self._status_label.setToolTip("Confirmed")
        ctrl_panel.addWidget(self._status_label)

        restore_btn = QPushButton("R")
        restore_btn.setFixedSize(28, 28)
        restore_btn.setToolTip("Restore engine original translation")
        restore_btn.setStyleSheet("QPushButton { font-size: 14px; border: 1px solid #ccc; border-radius: 4px; } QPushButton:hover { background: #fee; }")
        restore_btn.clicked.connect(lambda: self.restore_requested.emit(self._index))
        ctrl_panel.addWidget(restore_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        layout.addLayout(ctrl_panel)

    def _on_text_changed(self) -> None:
        current = self._trans_edit.toPlainText()
        if current != self._state.original_translated:
            self._state.status = "modified"
            self._state.translated = current
        else:
            self._state.status = "confirmed"
        self._update_status()
        self.translation_changed.emit(self._index, current)

    def _update_status(self) -> None:
        status = self._state.status
        if status == "confirmed":
            self._status_label.setText("OK")
            self._status_label.setStyleSheet("color: #2e7d32; font-size: 14px; font-weight: bold; border: none;")
            self._status_label.setToolTip("Confirmed")
            self._trans_edit.setStyleSheet("QTextEdit { border: 1px solid #a5d6a7; font-size: 12px; }")
        elif status == "modified":
            self._status_label.setText("*")
            self._status_label.setStyleSheet("color: #e65100; font-size: 14px; font-weight: bold; border: none;")
            self._status_label.setToolTip("Manually modified")
            self._trans_edit.setStyleSheet("QTextEdit { border: 1px solid #ffcc02; background: #fffde7; font-size: 12px; }")
        elif status == "tm":
            self._status_label.setText("TM")
            self._status_label.setStyleSheet("color: #1565c0; font-size: 11px; font-weight: bold; border: none;")
            self._status_label.setToolTip("From translation memory")
        elif status == "skipped":
            self._status_label.setText("SKIP")
            self._status_label.setToolTip("Intelligently skipped")

    @property
    def state(self) -> SegmentEditState:
        return self._state

    @state.setter
    def state(self, val: SegmentEditState) -> None:
        self._state = val

    def restore_original_translation(self, text: str) -> None:
        """Restore engine original translation."""
        self._state.translated = text
        self._state.status = "confirmed"
        self._trans_edit.blockSignals(True)
        self._trans_edit.setPlainText(text)
        self._trans_edit.blockSignals(False)
        self._update_status()


class ImageRow(QFrame):
    """Image row showing thumbnail and skip indicator."""

    def __init__(self, img_index: int, image_bytes: bytes, reason: str = "", parent=None) -> None:
        super().__init__(parent)
        self._index = img_index
        self._skipped = bool(reason)

        self.setFrameStyle(QFrame.Shape.Box | QFrame.Shadow.Plain)
        self.setStyleSheet("ImageRow { background: #fffef5; border: 1px solid #e0dcc0; border-radius: 4px; margin: 2px 0; }")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)

        # Thumbnail
        try:
            pixmap = QPixmap()
            pixmap.loadFromData(image_bytes)
            thumb = pixmap.scaled(120, 80, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            thumb_label = QLabel()
            thumb_label.setPixmap(thumb)
            thumb_label.setFixedSize(130, 90)
            if self._skipped:
                thumb_label.setStyleSheet("border: 2px dashed #FF9800; padding: 2px;")
                thumb_label.setToolTip(f"Image skipped: {reason}")
            layout.addWidget(thumb_label)
        except Exception:
            layout.addWidget(QLabel("[Image load failed]"))

        # Info
        info_layout = QVBoxLayout()
        info_label = QLabel(f"Image #{self._index + 1}")
        info_label.setStyleSheet("font-weight: bold; font-size: 12px; border: none;")
        info_layout.addWidget(info_label)

        status_label = QLabel()
        if self._skipped:
            status_label.setText(f"Skipped -- {reason}")
            status_label.setStyleSheet("color: #e65100; font-size: 11px; border: none;")
        else:
            status_label.setText("OK - Translated")
            status_label.setStyleSheet("color: #2e7d32; font-size: 11px; border: none;")
        info_layout.addWidget(status_label)

        info_layout.addStretch()
        layout.addLayout(info_layout)
        layout.addStretch()


# Review editor main window

class ReviewEditor(QDialog):
    """Review editor dialog."""

    export_requested = pyqtSignal(str)  # output_mode

    def __init__(
        self,
        file_path: str,
        segments: list[tuple[MergedSegment, str]],
        engine=None,
        output_mode: str = "target_only",
        bilingual_style: str = "vertical",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Review Editor - {Path(file_path).name}")
        self.setMinimumSize(900, 650)
        self.setAcceptDrops(False)

        self._file_path = file_path
        self._file_type = Path(file_path).suffix.lower().lstrip(".") if file_path else ""
        self._engine = engine
        self._output_mode = output_mode
        self._bilingual_style = bilingual_style
        self._states: list[SegmentEditState] = []
        self._image_data: list[dict] = []  # [{bytes, reason}]

        for orig_seg, trans_text in segments:
            state = SegmentEditState(orig_seg.text, trans_text)
            state.original_translated = trans_text
            state.source = orig_seg.source_blocks[0].__class__.__name__ if orig_seg.source_blocks else ""
            self._states.append(state)

        self._setup_ui()
        self._populate_segments()

    def add_image_row(self, image_bytes: bytes, reason: str = "") -> None:
        """Add image row (skipped image)."""
        self._image_data.append({"bytes": image_bytes, "reason": reason})

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        # Top operations bar
        top_bar = QHBoxLayout()

        title = QLabel(f"Review Editor - {Path(self._file_path).name}")
        title_font = QFont()
        title_font.setPointSize(13)
        title_font.setBold(True)
        title.setFont(title_font)
        top_bar.addWidget(title)
        top_bar.addStretch()

        # Status stats
        self._stats_label = QLabel("")
        top_bar.addWidget(self._stats_label)
        top_bar.addSpacing(16)

        # Search bar
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search...")
        self._search_edit.setMaximumWidth(200)
        self._search_edit.textChanged.connect(self._on_search)
        top_bar.addWidget(self._search_edit)

        self._replace_edit = QLineEdit()
        self._replace_edit.setPlaceholderText("Replace with...")
        self._replace_edit.setMaximumWidth(200)
        top_bar.addWidget(self._replace_edit)

        replace_btn = QPushButton("Replace")
        replace_btn.clicked.connect(self._on_replace)
        top_bar.addWidget(replace_btn)

        replace_all_btn = QPushButton("Replace All")
        replace_all_btn.clicked.connect(self._on_replace_all)
        top_bar.addWidget(replace_all_btn)

        top_bar.addSpacing(16)

        # Batch operations
        confirm_all_btn = QPushButton("Confirm All")
        confirm_all_btn.clicked.connect(self._on_confirm_all)
        top_bar.addWidget(confirm_all_btn)

        restore_all_btn = QPushButton("Restore All")
        restore_all_btn.clicked.connect(self._on_restore_all)
        top_bar.addWidget(restore_all_btn)

        top_bar.addSpacing(16)

        # Mode switch
        self._mode_combo = QComboBox()
        self._mode_combo.addItem("Target Only", "target_only")
        self._mode_combo.addItem("Bilingual - Vertical", "bilingual_vertical")
        self._mode_combo.addItem("Bilingual - Side by Side", "bilingual_side_by_side")
        if self._output_mode == "bilingual":
            if self._bilingual_style == "side_by_side":
                self._mode_combo.setCurrentIndex(2)
            else:
                self._mode_combo.setCurrentIndex(1)
        top_bar.addWidget(QLabel("Layout:"))
        top_bar.addWidget(self._mode_combo)

        export_btn = QPushButton("Export Final Document")
        export_btn.setMinimumWidth(120)
        export_btn.setStyleSheet("QPushButton { background: #4a90d9; color: white; font-weight: bold; border-radius: 4px; padding: 6px 16px; } QPushButton:hover { background: #357abd; }")
        export_btn.clicked.connect(self._on_export)
        top_bar.addWidget(export_btn)

        close_btn = QPushButton("Back")
        close_btn.clicked.connect(self.accept)
        top_bar.addWidget(close_btn)

        layout.addLayout(top_bar)

        # Hint bar
        hint = QLabel("Tip: Edit text directly in the right-side translation box. Modified segments are marked with *. Click R to restore engine original translation. Ctrl+F Search, Ctrl+H Find & Replace")
        hint.setStyleSheet("color: #666; font-size: 11px; padding: 4px; background: #f0f7ff; border-radius: 3px;")
        layout.addWidget(hint)

        # Scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._segments_widget = QWidget()
        self._segments_layout = QVBoxLayout(self._segments_widget)

        self._segments_layout.addStretch()
        scroll.setWidget(self._segments_widget)

        layout.addWidget(scroll, stretch=1)
        self._update_stats()

    def _populate_segments(self) -> None:
        """Populate all segments and images."""
        # Remove existing items
        for i in reversed(range(self._segments_layout.count())):
            item = self._segments_layout.itemAt(i)
            if item.widget():
                item.widget().deleteLater()
            elif item.spacerItem():
                self._segments_layout.removeItem(item)

        for idx, state in enumerate(self._states):
            row = SegmentRow(idx, state)
            row.restore_requested.connect(self._on_restore)
            row.translation_changed.connect(self._on_translation_changed)
            self._segments_layout.addWidget(row)

        for img in self._image_data:
            img_row = ImageRow(len(self._image_data), img["bytes"], img.get("reason", ""))
            self._segments_layout.addWidget(img_row)

        self._segments_layout.addStretch()
        self._update_stats()

    def _update_stats(self) -> None:
        total = len(self._states)
        confirmed = sum(1 for s in self._states if s.status == "confirmed")
        modified = sum(1 for s in self._states if s.status == "modified")
        tm_count = sum(1 for s in self._states if s.status == "tm")
        parts = [f"Total: {total} segments"]
        if confirmed:
            parts.append(f"OK: {confirmed}")
        if modified:
            parts.append(f"*{modified}")
        if tm_count:
            parts.append(f"TM: {tm_count}")
        self._stats_label.setText("  ".join(parts))

    def _on_search(self, text: str) -> None:
        """Highlight segments matching search text in translated column."""
        search = text.strip().lower()
        for i in range(self._segments_layout.count()):
            item = self._segments_layout.itemAt(i)
            widget = item.widget()
            if isinstance(widget, SegmentRow):
                trans = widget._trans_edit.toPlainText().lower()
                if not search or search in trans:
                    widget.setVisible(True)
                else:
                    widget.setVisible(False)

    def _on_replace(self) -> None:
        """Replace first occurrence in visible segments."""
        search = self._search_edit.text().strip()
        replace = self._replace_edit.text()
        if not search:
            return
        for i in range(self._segments_layout.count()):
            item = self._segments_layout.itemAt(i)
            widget = item.widget()
            if isinstance(widget, SegmentRow) and widget.isVisible():
                text = widget._trans_edit.toPlainText()
                if search in text:
                    new_text = text.replace(search, replace, 1)
                    widget._trans_edit.setPlainText(new_text)
                    return  # only first occurrence

    def _on_replace_all(self) -> None:
        """Replace all occurrences in all segments."""
        search = self._search_edit.text().strip()
        replace = self._replace_edit.text()
        if not search:
            return
        count = 0
        for i in range(self._segments_layout.count()):
            item = self._segments_layout.itemAt(i)
            widget = item.widget()
            if isinstance(widget, SegmentRow) and widget.isVisible():
                text = widget._trans_edit.toPlainText()
                if search in text:
                    new_text = text.replace(search, replace)
                    widget._trans_edit.setPlainText(new_text)
                    count += text.count(search)
        QMessageBox.information(self, "Replace Complete", f"Replaced {count} occurrences.")

    def _on_confirm_all(self) -> None:
        """Mark all segments as confirmed."""
        for state in self._states:
            state.status = "confirmed"
        for i in range(self._segments_layout.count()):
            item = self._segments_layout.itemAt(i)
            widget = item.widget()
            if isinstance(widget, SegmentRow):
                widget._state.status = "confirmed"
                widget._update_status()
        self._update_stats()

    def _on_restore_all(self) -> None:
        """Restore all to engine original."""
        reply = QMessageBox.question(
            self, "Confirm", "Are you sure you want to restore all segments to engine original? All modifications will be lost.",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        for state in self._states:
            state.translated = state.original_translated
            state.status = "confirmed"
        self._populate_segments()
        self._update_stats()

    def keyPressEvent(self, event) -> None:
        """Hotkey support."""
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_F:
                self._search_edit.setFocus()
            elif event.key() == Qt.Key.Key_H:
                self._replace_edit.setFocus()
            elif event.key() == Qt.Key.Key_S:
                self._on_export()
        super().keyPressEvent(event)

    @pyqtSlot(int)
    def _on_restore(self, row_index: int) -> None:
        """Restore engine original translation."""
        if row_index < 0 or row_index >= len(self._states):
            return
        state = self._states[row_index]
        original = state.original_translated

        # Re-translate if engine available
        if self._engine is not None:
            try:
                result = self._engine.translate(
                    state.original,
                    src_lang="en",
                    tgt_lang="zh",
                    tone="formal",
                )
                original = result.target_text
                state.original_translated = original
            except Exception as e:
                QMessageBox.warning(self, "Restore Failed", f"Re-translation failed: {e}")
                return

        # Find and update corresponding segment row
        for i in range(self._segments_layout.count()):
            item = self._segments_layout.itemAt(i)
            widget = item.widget()
            if isinstance(widget, SegmentRow) and widget._index == row_index:
                widget.restore_original_translation(original)
                break

    @pyqtSlot(int, str)
    def _on_translation_changed(self, row_index: int, new_text: str) -> None:
        if 0 <= row_index < len(self._states):
            self._states[row_index].translated = new_text
        self._update_stats()

    def _on_export(self) -> None:
        """Export final document based on current layout mode and file type."""
        self._update_all_states()

        mode = self._mode_combo.currentData()
        output_dir = Path(self._file_path).parent / "translated"
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(self._file_path).stem

        # Collect edited translations
        edited_translations = [s.translated for s in self._states]
        bilingual_style = "side_by_side" if mode == "bilingual_side_by_side" else "vertical"

        try:
            if self._file_type == "docx":
                self._export_docx(output_dir, stem, mode, edited_translations, bilingual_style)
            elif self._file_type == "xlsx":
                self._export_xlsx(output_dir, stem, mode, edited_translations, bilingual_style)
            else:
                self._export_pdf_fallback(output_dir, stem, mode, edited_translations, bilingual_style)
        except Exception as e:
            QMessageBox.critical(self, "Export Failed", f"Export failed: {e}")

    def _export_docx(self, output_dir, stem, mode, translations, bilingual_style) -> None:
        """Export Word document using DocxExporter."""
        from app.parsers.docx_parser import DocxParser
        from app.exporters.docx_exporter import DocxExporter

        out_path = self._make_output_path(output_dir, stem, mode, ".docx")
        parser = DocxParser(self._file_path)
        try:
            parser.open()
            parsed = parser.parse()
        finally:
            parser.close()

        translatable = [p for p in parsed.all_text_paragraphs if p.text.strip()]
        translation_map: dict[int, str] = {}
        for i, para in enumerate(translatable):
            translation_map[para.para_index] = translations[i]

        exporter = DocxExporter(out_path)
        if mode == "target_only":
            exporter.export_target_only(parsed, translation_map)
        elif bilingual_style == "side_by_side":
            exporter.export_bilingual_side_by_side(parsed, translation_map)
        else:
            exporter.export_bilingual_vertical(parsed, translation_map)

        QMessageBox.information(self, "Export Complete", f"Document saved to:\n{out_path}")
        os.startfile(out_path)

    def _export_xlsx(self, output_dir, stem, mode, translations, bilingual_style) -> None:
        """Export Excel document using XlsxExporter."""
        from app.parsers.xlsx_parser import XlsxParser
        from app.exporters.xlsx_exporter import XlsxExporter

        out_path = self._make_output_path(output_dir, stem, mode, ".xlsx")
        parser = XlsxParser(self._file_path)
        try:
            parser.open()
            parsed = parser.parse()
        finally:
            parser.close()

        cells = parsed.translatable_cells
        cell_translations: dict[str, str] = {}
        for i, cell in enumerate(cells):
            if i < len(translations):
                cell_translations[cell.cell_ref] = translations[i]

        if mode == "target_only":
            exporter = XlsxExporter(out_path)
            exporter.export_to_xlsx(parsed, cell_translations)
        elif bilingual_style == "side_by_side":
            # Side-by-side: Word table
            docx_path = out_path.replace(".xlsx", ".docx")
            exporter = XlsxExporter(docx_path)
            exporter.export_bilingual_docx(parsed, cell_translations)
            out_path = docx_path
        else:
            exporter = XlsxExporter(out_path)
            exporter.export_bilingual_xlsx(parsed, cell_translations)

        QMessageBox.information(self, "Export Complete", f"Document saved to:\n{out_path}")
        os.startfile(out_path)

    def _export_pdf_fallback(self, output_dir, stem, mode, translations, bilingual_style) -> None:
        """PDF / image fallback export using PdfToDocxExporter."""
        from app.exporters.pdf_to_docx_exporter import PdfToDocxExporter

        out_path = self._make_output_path(output_dir, stem, mode, ".docx")
        exporter = PdfToDocxExporter(out_path)

        results = []
        for i, state in enumerate(self._states):
            seg = MergedSegment(text=state.original, page_num=0)
            results.append((seg, state.translated))

        if mode == "target_only":
            exporter.export_target_only([r[0] for r in results])
        elif bilingual_style == "side_by_side":
            exporter.export_bilingual_side_by_side(results)
        else:
            exporter.export_bilingual_vertical(results)

        QMessageBox.information(self, "Export Complete", f"Document saved to:\n{out_path}")
        os.startfile(out_path)

    def _make_output_path(self, output_dir, stem, mode, ext) -> str:
        """Construct output file path."""
        if mode == "target_only":
            return str(output_dir / f"{stem}_reviewed{ext}")
        return str(output_dir / f"{stem}_bilingual_reviewed{ext}")

    def _update_all_states(self) -> None:
        """Sync translations from UI controls to state objects."""
        for i in range(self._segments_layout.count()):
            item = self._segments_layout.itemAt(i)
            widget = item.widget()
            if isinstance(widget, SegmentRow):
                idx = widget._index
                if 0 <= idx < len(self._states):
                    text = widget._trans_edit.toPlainText()
                    self._states[idx].translated = text

    def get_edited_translations(self) -> list[tuple[str, str, str]]:
        """Return edited translation list [(original, translated, status), ...]. Caller should use after dialog.exec()."""
        self._update_all_states()
        return [(s.original, s.translated, s.status) for s in self._states]
