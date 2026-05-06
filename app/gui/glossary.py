"""
Glossary Management Dialog (GlossaryDialog)
- Glossary add/delete/modify/search (src_lang / tgt_lang / source_term / target_term / note)
- CSV import/export
- Real-time testing: enter text, instantly show glossary replacement effect (highlight matched terms)
"""

from typing import Optional

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QComboBox, QFileDialog, QMessageBox, QGroupBox, QTextEdit,
    QSplitter, QWidget, QFormLayout,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QTextCharFormat, QSyntaxHighlighter

from app.core.glossary_manager import GlossaryManager


LANG_OPTIONS = {
    "en": "English",
    "zh": "Chinese",
    "de": "German",
    "ja": "Japanese",
    "fr": "French",
    "ko": "Korean",
}


class GlossaryHighlighter(QSyntaxHighlighter):
    """Highlight matched glossary terms in test text."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._terms: list[tuple[str, str]] = []  # [(source, target)]

    def set_terms(self, terms: list[tuple[str, str]]) -> None:
        self._terms = terms
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#ffe082"))
        fmt.setForeground(QColor("#333"))
        fmt.setFontWeight(700)
        text_lower = text.lower()
        for src, _ in self._terms:
            src_lower = src.lower()
            pos = 0
            while True:
                pos = text_lower.find(src_lower, pos)
                if pos < 0:
                    break
                self.setFormat(pos, len(src), fmt)
                pos += len(src)


class GlossaryDialog(QDialog):
    """Glossary management dialog."""

    def __init__(self, parent=None) -> None:

        self._page_size = 50
        self._current_page = 0
        self._sort_col = -1
        self._sort_order = Qt.SortOrder.AscendingOrder
        super().__init__(parent)
        self.setWindowTitle("Glossary Manager")
        self.setMinimumSize(900, 650)
        self._mgr = GlossaryManager()
        self._setup_ui()
        self._refresh_table()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        # Top filter bar
        filter_layout = QHBoxLayout()

        filter_layout.addWidget(QLabel("Source Lang:"))
        self._filter_src = QComboBox()
        self._filter_src.addItem("All", "")
        for code, name in LANG_OPTIONS.items():
            self._filter_src.addItem(name, code)
        self._filter_src.currentIndexChanged.connect(self._refresh_table)
        filter_layout.addWidget(self._filter_src)

        filter_layout.addWidget(QLabel("Target Lang:"))
        self._filter_tgt = QComboBox()
        self._filter_tgt.addItem("All", "")
        for code, name in LANG_OPTIONS.items():
            self._filter_tgt.addItem(name, code)
        self._filter_tgt.currentIndexChanged.connect(self._refresh_table)
        filter_layout.addWidget(self._filter_tgt)

        filter_layout.addWidget(QLabel("Search:"))
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Enter keyword to filter...")
        self._search_input.textChanged.connect(self._refresh_table)
        filter_layout.addWidget(self._search_input)

        # Table + checkboxes
        self._table = QTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels(["", "ID", "Source Term", "Target Term", "Note", "Lang Pair"])
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(0, 30)
        self._table.setColumnHidden(1, True)
        # Sort support
        self._table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        self._table.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        # Double-click to edit
        self._table.cellDoubleClicked.connect(self._on_edit)
        # Action buttons
        btn_layout = QHBoxLayout()

        self._add_btn = QPushButton("Add Term")
        self._add_btn.clicked.connect(self._on_add)
        btn_layout.addWidget(self._add_btn)

        self._edit_btn = QPushButton("Edit")
        self._edit_btn.clicked.connect(self._on_edit)
        btn_layout.addWidget(self._edit_btn)

        self._delete_btn = QPushButton("Delete")
        self._delete_btn.clicked.connect(self._on_delete)
        btn_layout.addWidget(self._delete_btn)

        btn_layout.addStretch()

        import_btn = QPushButton("Import CSV")
        self._batch_delete_btn = QPushButton("Batch Delete")
        self._batch_delete_btn.clicked.connect(self._on_batch_delete)
        btn_layout.addWidget(self._batch_delete_btn)

        btn_layout.addStretch()
        import_btn.clicked.connect(self._on_import)
        btn_layout.addWidget(import_btn)

        # Pagination controls
        page_layout = QHBoxLayout()
        page_layout.addStretch()

        self._page_combo = QComboBox()
        for opt in [10, 20, 50, 100, 0]:
            label = "All" if opt == 0 else f"{opt} per page"
            self._page_combo.addItem(label, opt)
        self._page_combo.setCurrentIndex(2)  # default 50
        self._page_combo.currentIndexChanged.connect(self._on_page_size_changed)
        page_layout.addWidget(QLabel("Per page:"))
        page_layout.addWidget(self._page_combo)

        self._page_prev_btn = QPushButton("< Prev")
        self._page_prev_btn.clicked.connect(self._on_prev_page)
        page_layout.addWidget(self._page_prev_btn)

        self._page_label = QLabel("Page 0 / 0")
        self._page_label.setStyleSheet("font-weight: bold; margin: 0 8px;")
        page_layout.addWidget(self._page_label)

        self._page_next_btn = QPushButton("Next >")
        self._page_next_btn.clicked.connect(self._on_next_page)
        page_layout.addWidget(self._page_next_btn)

        self._stats_label = QLabel("")
        self._stats_label.setStyleSheet("color: #666; font-size: 11px;")
        page_layout.addWidget(self._stats_label)

        page_layout.addStretch()
        layout.addLayout(page_layout)


        export_btn = QPushButton("Export CSV")
        export_btn.clicked.connect(self._on_export)
        btn_layout.addWidget(export_btn)

        layout.addLayout(btn_layout)

        # Real-time testing area
        test_group = QGroupBox("Real-time Glossary Matching Test")
        test_layout = QVBoxLayout(test_group)

        test_hint = QLabel("Enter test source text below; matched glossary terms will be highlighted and replacement preview shown.")
        test_hint.setStyleSheet("color: #666; font-size: 11px;")
        test_layout.addWidget(test_hint)

        test_splitter = QSplitter(Qt.Orientation.Horizontal)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel("Test Source Text:"))
        self._test_input = QTextEdit()
        self._test_input.setPlaceholderText("Enter test text containing glossary terms...")
        self._test_input.textChanged.connect(self._on_test_text_changed)
        self._highlight = GlossaryHighlighter(self._test_input.document())
        left_layout.addWidget(self._test_input)
        test_splitter.addWidget(left_widget)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(QLabel("Term Replacement Preview:"))
        self._test_preview = QTextEdit()
        self._test_preview.setReadOnly(True)
        self._test_preview.setStyleSheet("QTextEdit { background: #fafafa; }")
        right_layout.addWidget(self._test_preview)
        test_splitter.addWidget(right_widget)

        test_layout.addWidget(test_splitter)

        self._test_match_label = QLabel("Matched 0 terms")
        self._test_match_label.setStyleSheet("color: #1565c0; font-size: 11px; font-weight: bold;")
        test_layout.addWidget(self._test_match_label)

        layout.addWidget(test_group)

        # Close button
        close_layout = QHBoxLayout()
        close_layout.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_layout.addWidget(close_btn)
        layout.addLayout(close_layout)

    def _refresh_table(self) -> None:
        src = self._filter_src.currentData()
        tgt = self._filter_tgt.currentData()
        search = self._search_input.text().strip() or None
        all_terms = self._mgr.list_terms(src_lang=src or None, tgt_lang=tgt or None, search=search)

        # Show stats info
        stats = self._mgr.stats()
        self._stats_label.setText(f"Total: {stats['total_terms']} terms, {len(stats['language_pairs'])} language pairs")

        # Calculate pagination
        page_size = self._page_size
        total = len(all_terms)
        total_pages = max(1, (total + page_size - 1) // page_size) if page_size > 0 else 1
        if self._current_page >= total_pages:
            self._current_page = total_pages - 1
        start = self._current_page * page_size if page_size > 0 else 0
        end = start + page_size if page_size > 0 else total
        page_terms = all_terms[start:end] if page_size > 0 else all_terms

        self._page_label.setText(f"Page {self._current_page + 1} / {total_pages}")
        self._page_prev_btn.setEnabled(self._current_page > 0)
        self._page_next_btn.setEnabled(self._current_page < total_pages - 1)

        self._table.setRowCount(len(page_terms))
        for row_idx, term in enumerate(page_terms):
            # Checkbox column
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk.setCheckState(Qt.CheckState.Unchecked)
            self._table.setItem(row_idx, 0, chk)
            self._table.setItem(row_idx, 1, QTableWidgetItem(str(term["id"])))
            self._table.setItem(row_idx, 2, QTableWidgetItem(term["source_term"]))
            self._table.setItem(row_idx, 3, QTableWidgetItem(term["target_term"]))
            self._table.setItem(row_idx, 4, QTableWidgetItem(term.get("note") or ""))
            lang_pair = f"{term[chr(115)+chr(114)+chr(99)+chr(95)+chr(108)+chr(97)+chr(110)+chr(103)]} -> {term[chr(116)+chr(103)+chr(116)+chr(95)+chr(108)+chr(97)+chr(110)+chr(103)]}"
            self._table.setItem(row_idx, 5, QTableWidgetItem(lang_pair))


    def _on_header_clicked(self, col: int) -> None:
        """Sort by column, toggle ascending/descending on repeated click."""
        map_col = [0, 1, 2, 3, 4, 5]
        if col <= 0:
            return
        if self._sort_col == map_col[col]:
            self._sort_order = Qt.SortOrder.DescendingOrder if self._sort_order == Qt.SortOrder.AscendingOrder else Qt.SortOrder.AscendingOrder
        else:
            self._sort_col = map_col[col]
            self._sort_order = Qt.SortOrder.AscendingOrder
        self._table.sortItems(self._sort_col, self._sort_order)

    def _on_page_size_changed(self) -> None:
        """Change page size and reset to first page."""
        self._page_size = self._page_combo.currentData()
        if self._page_size == 0:
            self._page_size = 999999
        self._current_page = 0
        self._refresh_table()

    def _on_prev_page(self) -> None:
        """Go to previous page."""
        if self._current_page > 0:
            self._current_page -= 1
            self._refresh_table()

    def _on_next_page(self) -> None:
        """Go to next page."""
        if True:
            self._current_page += 1
            self._refresh_table()

    def _get_selected_term_id(self) -> Optional[int]:
        rows = set()
        for idx in self._table.selectedIndexes():
            rows.add(idx.row())
        if len(rows) != 1:
            return None
        row = next(iter(rows))
        item = self._table.item(row, 1)  # ID is in column 1
        return int(item.text()) if item else None

    def _on_add(self) -> None:
        dlg = TermEditDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._mgr.add_term(
                source_term=dlg.source_term,
                target_term=dlg.target_term,
                src_lang=dlg.src_lang,
                tgt_lang=dlg.tgt_lang,
                note=dlg.note,
            )
            self._refresh_table()

    def _on_edit(self) -> None:
        term_id = self._get_selected_term_id()
        if term_id is None:
            QMessageBox.information(self, "Notice", "Please select a term first.")
            return
        existing = self._mgr.get_term(term_id)
        if existing is None:
            return
        dlg = TermEditDialog(
            source_term=existing["source_term"],
            target_term=existing["target_term"],
            src_lang=existing["src_lang"],
            tgt_lang=existing["tgt_lang"],
            note=existing.get("note") or "",
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._mgr.update_term(
                term_id,
                source_term=dlg.source_term,
                target_term=dlg.target_term,
                note=dlg.note,
            )
            self._refresh_table()

    def _on_delete(self) -> None:
        term_id = self._get_selected_term_id()
        if term_id is None:
            QMessageBox.information(self, "Notice", "Please select the term to delete.")
            return
        reply = QMessageBox.question(
            self, "Confirm Delete", "Are you sure you want to delete this term? This operation cannot be undone.",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._mgr.delete_term(term_id)
            self._refresh_table()

    def _on_import(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Import CSV", "", "CSV Files (*.csv);;All Files (*)",
        )
        if not file_path:
            return
        try:
            imported, skipped = self._mgr.import_csv(
                file_path,
                src_lang=self._filter_src.currentData() or "en",
                tgt_lang=self._filter_tgt.currentData() or "zh",
            )
            QMessageBox.information(
                self, "Import Complete",
                f"Successfully imported {imported} term(s).\nSkipped {skipped} row(s) (invalid format).",
            )
            self._refresh_table()
        except Exception as e:
            QMessageBox.critical(self, "Import Failed", f"CSV parsing error: {e}")

    def _on_export(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Export CSV", "glossary_export.csv", "CSV Files (*.csv)",
        )
        if not file_path:
            return
        try:
            count = self._mgr.export_csv(
                file_path,
                src_lang=self._filter_src.currentData() or None,
                tgt_lang=self._filter_tgt.currentData() or None,
            )
            QMessageBox.information(self, "Export Complete", f"Exported {count} term(s) to:\n{file_path}")
        except Exception as e:
            QMessageBox.critical(self, "Export Failed", f"Export error: {e}")

    def _on_test_text_changed(self) -> None:
        text = self._test_input.toPlainText()
        src = self._filter_src.currentData() or "en"
        tgt = self._filter_tgt.currentData() or "zh"

        matched = self._mgr.find_matching_terms(text, src_lang=src, tgt_lang=tgt)
        self._highlight.set_terms([(m["source"], m["target"]) for m in matched])

        preview = text
        for m in matched:
            preview = preview.replace(m["source"], f"[{m['target']}]")

        self._test_preview.setPlainText(preview)
        self._test_match_label.setText(f"Matched {len(matched)} terms")


class TermEditDialog(QDialog):
    """Add / Edit term dialog."""

    def __init__(
        self,
        source_term: str = "",
        target_term: str = "",
        src_lang: str = "en",
        tgt_lang: str = "zh",
        note: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Term")
        self.setMinimumWidth(420)
        self.source_term = source_term
        self.target_term = target_term
        self.src_lang = src_lang
        self.tgt_lang = tgt_lang
        self.note = note

        layout = QFormLayout(self)

        self._src_input = QLineEdit(source_term)
        self._src_input.setPlaceholderText("Example: neural network")
        layout.addRow("Source Term:", self._src_input)

        self._tgt_input = QLineEdit(target_term)
        self._tgt_input.setPlaceholderText("Example: neural network")
        layout.addRow("Target Term:", self._tgt_input)

        src_combo = QComboBox()
        for code, name in LANG_OPTIONS.items():
            src_combo.addItem(name, code)
        src_combo.setCurrentIndex(list(LANG_OPTIONS.keys()).index(src_lang))
        layout.addRow("Source Language:", src_combo)

        tgt_combo = QComboBox()
        for code, name in LANG_OPTIONS.items():
            tgt_combo.addItem(name, code)
        tgt_combo.setCurrentIndex(list(LANG_OPTIONS.keys()).index(tgt_lang))
        layout.addRow("Target Language:", tgt_combo)

        self._note_input = QLineEdit(note)
        self._note_input.setPlaceholderText("Optional note")
        layout.addRow("Note:", self._note_input)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        ok_btn = QPushButton("OK")
        ok_btn.clicked.connect(self._on_accept)
        btn_layout.addWidget(ok_btn)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)
        layout.addRow("", btn_layout)

        self._src_combo = src_combo
        self._tgt_combo = tgt_combo

    def _on_accept(self) -> None:
        src = self._src_input.text().strip()
        tgt = self._tgt_input.text().strip()
        if not src or not tgt:
            QMessageBox.warning(self, "Notice", "Source term and target term cannot be empty.")
            return
        self.source_term = src
        self.target_term = tgt
        self.src_lang = self._src_combo.currentData()
        self.tgt_lang = self._tgt_combo.currentData()
        self.note = self._note_input.text().strip()
        self.accept()
