"""Tables: the Insert ▸ Table grid picker and dialog, and row/column/merge commands (ribbon menu + right-click)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QTextBlockFormat, QTextCursor, QTextLength, QTextTable
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QMenu, QSpinBox, QVBoxLayout,
                               QWidget, QWidgetAction)

from . import docio

GRID_COLS, GRID_ROWS, CELL = 10, 8, 18


class TablePicker(QWidget):
    """Hover a grid to choose the size, click to insert (Word's Insert Table gallery)."""
    picked = Signal(int, int)    # rows, cols

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.r = self.c = 0
        self.setFixedSize(GRID_COLS * CELL + 16, GRID_ROWS * CELL + 40)

    def sizeHint(self):
        return QSize(GRID_COLS * CELL + 16, GRID_ROWS * CELL + 40)

    def _cell_at(self, pos):
        x, y = pos.x() - 8, pos.y() - 30
        if x < 0 or y < 0:
            return 0, 0
        return min(GRID_ROWS, int(y // CELL) + 1), min(GRID_COLS, int(x // CELL) + 1)

    def mouseMoveEvent(self, e):
        self.r, self.c = self._cell_at(e.position())
        self.update()

    def leaveEvent(self, e):
        self.r = self.c = 0
        self.update()

    def mouseReleaseEvent(self, e):
        r, c = self._cell_at(e.position())
        if r and c:
            self.picked.emit(r, c)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setPen(QColor("#5f6670"))
        label = f"{self.c} × {self.r} table" if self.r else "Insert table"
        p.drawText(QRectF(8, 4, self.width() - 16, 22), Qt.AlignVCenter | Qt.AlignLeft, label)
        for r in range(GRID_ROWS):
            for c in range(GRID_COLS):
                rect = QRectF(8 + c * CELL + 1, 30 + r * CELL + 1, CELL - 3, CELL - 3)
                on = r < self.r and c < self.c
                p.setPen(QColor("#2b579a") if on else QColor("#c3cad3"))
                p.setBrush(QColor("#dbe5f3") if on else QColor("white"))
                p.drawRect(rect)
        p.end()


class InsertTableDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Insert table")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        self.cols = QSpinBox(minimum=1, maximum=63, value=3)
        self.rows = QSpinBox(minimum=1, maximum=500, value=3)
        self.header = QCheckBox("Header row (bold, repeats on each page)")
        self.header.setChecked(True)
        form.addRow("Columns", self.cols)
        form.addRow("Rows", self.rows)
        form.addRow(self.header)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Insert")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(320, 0)


def cell_block_format() -> QTextBlockFormat:
    bf = QTextBlockFormat()
    bf.setLineHeight(100, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    bf.setTopMargin(0)
    bf.setBottomMargin(0)
    return bf


def tidy_cells(table: QTextTable):
    """Give cells that have no paragraph format yet (new rows/columns) the table paragraph format."""
    c = QTextCursor(table.document())
    for r in range(table.rows()):
        for k in range(table.columns()):
            cell = table.cellAt(r, k)
            b = cell.firstCursorPosition().block()
            end = cell.lastCursorPosition().block()
            while b.isValid():
                if b.blockFormat().lineHeightType() == QTextBlockFormat.LineHeightTypes.SingleHeight.value:
                    c.setPosition(b.position())
                    c.mergeBlockFormat(cell_block_format())
                if b == end:
                    break
                b = b.next()


def equal_widths(table: QTextTable):
    f = table.format()
    n = table.columns()
    f.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, 100 / n)] * n)
    table.setFormat(f)


def insert_table(editor, rows: int, cols: int, header: bool = True) -> QTextTable:
    c = editor.textCursor()
    c.beginEditBlock()
    if c.hasSelection():
        c.removeSelectedText()
    fmt = docio.table_format(cols)
    if header:
        fmt.setHeaderRowCount(1)
    if c.atBlockStart() and c.block().text():
        table = docio.insert_before_block(c.block(), lambda cur: cur.insertTable(rows, cols, fmt))
    else:
        table = c.insertTable(rows, cols, fmt)
    cf = docio.base_char_format()
    for r in range(rows):
        for k in range(cols):
            cc = table.cellAt(r, k).firstCursorPosition()
            cc.setBlockFormat(cell_block_format())
            f = docio.base_char_format()
            if header and r == 0:
                f.setFontWeight(700)
            cc.setBlockCharFormat(f)
    # the paragraph after the table: normal text
    after = QTextCursor(editor.document())
    after.setPosition(table.lastPosition() + 1)
    bf = docio.block_format()
    docio.apply_style_to_block_format(bf, "Normal")
    if after.block().text() == "":
        after.setBlockFormat(bf)
        after.setBlockCharFormat(cf)
    c.endEditBlock()
    editor.setTextCursor(table.cellAt(0, 0).firstCursorPosition())
    return table


# ------------------------------------------------------------------ commands on the table at the cursor
def _cell(c: QTextCursor):
    t = c.currentTable()
    return (t, t.cellAt(c)) if t is not None else (None, None)


def insert_rows(c: QTextCursor, below: bool):
    t, cell = _cell(c)
    if t is None:
        return
    t.insertRows(cell.row() + (cell.rowSpan() if below else 0), 1)
    tidy_cells(t)


def insert_cols(c: QTextCursor, right: bool):
    t, cell = _cell(c)
    if t is None:
        return
    t.insertColumns(cell.column() + (cell.columnSpan() if right else 0), 1)
    equal_widths(t)
    tidy_cells(t)


def delete_table(c: QTextCursor):
    t = c.currentTable()
    if t is None:
        return
    cur = QTextCursor(t.document())
    cur.setPosition(t.firstPosition() - 1)
    cur.setPosition(t.lastPosition() + 1, QTextCursor.KeepAnchor)
    cur.removeSelectedText()


def _selected_span(c: QTextCursor, t: QTextTable):
    if c.hasComplexSelection():
        r, nr, k, nc = c.selectedTableCells()
        return r, nr, k, nc
    cell = t.cellAt(c)
    return cell.row(), cell.rowSpan(), cell.column(), cell.columnSpan()


def delete_rows(c: QTextCursor):
    t = c.currentTable()
    if t is None:
        return
    r, nr, _, _ = _selected_span(c, t)
    if nr >= t.rows():
        delete_table(c)
    else:
        t.removeRows(r, nr)


def delete_cols(c: QTextCursor):
    t = c.currentTable()
    if t is None:
        return
    _, _, k, nc = _selected_span(c, t)
    if nc >= t.columns():
        delete_table(c)
    else:
        t.removeColumns(k, nc)
        equal_widths(t)


def merge(c: QTextCursor):
    t = c.currentTable()
    if t is not None and c.hasComplexSelection():
        t.mergeCells(c)


def split(c: QTextCursor):
    t, cell = _cell(c)
    if t is not None and (cell.rowSpan() > 1 or cell.columnSpan() > 1):
        t.splitCell(cell.row(), cell.column(), 1, 1)
        tidy_cells(t)


def fill_menu(menu: QMenu, editor, with_picker=False, on_pick=None, on_dialog=None):
    """Table commands for the cursor's table; `with_picker` adds the Insert Table gallery on top."""
    c = editor.textCursor()
    t = c.currentTable()
    if with_picker:
        picker = TablePicker(menu)
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(picker)
        menu.addAction(wa)
        picker.picked.connect(lambda r, k: (menu.close(), on_pick(r, k)))
        menu.addAction("Insert table…", on_dialog)
        menu.addSeparator()
    cell = t.cellAt(c) if t is not None else None

    def act(m, text, fn, enabled=True):
        a = m.addAction(text, lambda: (fn(editor.textCursor()), editor.setFocus()))
        a.setEnabled(t is not None and enabled)
        return a
    ins = menu.addMenu("Insert") if not with_picker else menu
    act(ins, "Insert row above", lambda cur: insert_rows(cur, False))
    act(ins, "Insert row below", lambda cur: insert_rows(cur, True))
    act(ins, "Insert column left", lambda cur: insert_cols(cur, False))
    act(ins, "Insert column right", lambda cur: insert_cols(cur, True))
    if with_picker:
        menu.addSeparator()
    dl = menu.addMenu("Delete") if not with_picker else menu
    act(dl, "Delete row", delete_rows)
    act(dl, "Delete column", delete_cols)
    act(dl, "Delete table", delete_table)
    menu.addSeparator()
    act(menu, "Merge cells", merge, c.hasComplexSelection())
    act(menu, "Split cell", split, cell is not None and (cell.rowSpan() > 1 or cell.columnSpan() > 1))


def context_hook(editor):
    def hook(menu: QMenu, cursor: QTextCursor, _click):
        if cursor.currentTable() is None or not editor.acceptRichText():
            return
        sub = menu.addMenu("Table")
        fill_menu(sub, editor)
    return hook
