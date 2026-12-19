"""Dialogs: text editing, text boxes, form fields, signature pad, security, page numbers."""
from __future__ import annotations

import os
import shutil

import dahon as pymupdf  # the suite's PDF engine (PDFium + pikepdf), with PyMuPDF's names
from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, QSize, QStandardPaths, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget, QAbstractItemView)


def config_dir() -> str:
    d = QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation)
    os.makedirs(d, exist_ok=True)
    return d


def _legacy_config_dir(name: str = "Folio") -> str:
    """Where the app kept its files under an older name (organisation and app both "Folio", later "Adobo")."""
    from PySide6.QtCore import QCoreApplication
    org, app = QCoreApplication.organizationName(), QCoreApplication.applicationName()
    QCoreApplication.setOrganizationName(name)
    QCoreApplication.setApplicationName(name)
    try:
        return QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation)
    finally:
        QCoreApplication.setOrganizationName(org)
        QCoreApplication.setApplicationName(app)


def signature_path() -> str:
    path = os.path.join(config_dir(), "signature.png")
    if not os.path.exists(path):
        # renamed Folio -> Adobo -> Kulo: bring over the signature drawn before the rename
        for name in ("Adobo", "Folio"):
            old = os.path.join(_legacy_config_dir(name), "signature.png")
            if os.path.normcase(old) != os.path.normcase(path) and os.path.exists(old):
                try:
                    shutil.copyfile(old, path)
                except OSError:
                    return old
                break
    return path


def signatures_dir() -> str:
    """Folder of the saved signatures: one <name>.png each. KULO_SIGNATURES overrides it (tests).
    Made on first use; the single signature.png of older versions comes along as "My signature"."""
    override = os.environ.get("KULO_SIGNATURES")
    d = override or os.path.join(config_dir(), "signatures")
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
        old = None if override else signature_path()
        if old and os.path.exists(old):
            try:
                shutil.copyfile(old, os.path.join(d, "My signature.png"))
            except OSError:
                pass
    return d


def _sig_file(name: str) -> str:
    safe = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name).strip().rstrip(".")
    return os.path.join(signatures_dir(), (safe or "Signature") + ".png")


def list_signatures() -> list[str]:
    """Saved signature names, oldest first."""
    d = signatures_dir()
    files = [f for f in os.listdir(d) if f.lower().endswith(".png")]
    files.sort(key=lambda f: (os.path.getmtime(os.path.join(d, f)), f.lower()))
    return [f[:-4] for f in files]


def signature_png(name: str) -> bytes | None:
    p = _sig_file(name)
    if os.path.exists(p):
        with open(p, "rb") as f:
            return f.read()
    return None


def save_signature(name: str, png: bytes) -> str:
    """Save (or replace) a named signature and make it the one used. Returns the stored name."""
    p = _sig_file(name)
    with open(p, "wb") as f:
        f.write(png)
    name = os.path.basename(p)[:-4]
    set_current_signature(name)
    return name


def delete_signature(name: str):
    try:
        os.remove(_sig_file(name))
    except OSError:
        pass


def rename_signature(old: str, new: str) -> str:
    was_current = current_signature_name() == old
    src, dst = _sig_file(old), _sig_file(new)
    if src != dst:
        os.replace(src, dst)
    name = os.path.basename(dst)[:-4]
    if was_current:
        set_current_signature(name)
    return name


def _current_file() -> str:
    return os.path.join(signatures_dir(), ".current")


def current_signature_name() -> str | None:
    """The signature the Sign tool places: the one last chosen, else the first saved; None if none."""
    names = list_signatures()
    try:
        with open(_current_file(), encoding="utf-8") as f:
            chosen = f.read().strip()
        if chosen in names:
            return chosen
    except OSError:
        pass
    return names[0] if names else None


def set_current_signature(name: str):
    with open(_current_file(), "w", encoding="utf-8") as f:
        f.write(name)


def load_signature():
    """The PNG of the signature in use, or None."""
    name = current_signature_name()
    return signature_png(name) if name else None


class ColorButton(QPushButton):
    """Colour swatch. Emits `changed` when the user picks. With allow_none, offers 'No fill'."""
    changed = Signal()
    SWATCHES = [(0, 0, 0), (0.45, 0.45, 0.45), (1, 1, 1), (0.9, 0.1, 0.1), (1, 0.55, 0), (1, 0.85, 0.1),
                (0.2, 0.7, 0.3), (0.04, 0.52, 1), (0.45, 0.25, 0.85), (1, 0.35, 0.65)]

    def __init__(self, rgb=(0, 0, 0), allow_none=False, tip=""):
        super().__init__()
        self.allow_none = allow_none
        self.rgb = tuple(rgb) if rgb else None
        self.setFixedSize(30, 24)
        self.setToolTip(tip)
        self.setAccessibleName(tip or "Colour")
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._menu)
        self._paint()

    def set_rgb(self, rgb):
        self.rgb = tuple(rgb) if rgb else None
        self._paint()

    def _paint(self):
        if self.rgb is None:
            self.setText("∅")
            self.setStyleSheet("background:transparent; border:1px dashed rgba(110,113,153,.7); border-radius:7px;"
                               "color:rgba(110,113,153,.9); padding:0")
        else:
            self.setText("")
            c = QColor.fromRgbF(*self.rgb)
            self.setStyleSheet(f"background:{c.name()}; border:1px solid rgba(34,36,79,.28); border-radius:7px;"
                               "padding:0")

    def _set(self, rgb):
        self.set_rgb(rgb)
        self.changed.emit()

    def _menu(self):
        from PySide6.QtWidgets import QMenu, QWidgetAction, QGridLayout, QToolButton
        m = QMenu(self)
        grid_w = QWidget()
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(4)
        for n, rgb in enumerate(self.SWATCHES):
            b = QToolButton()
            b.setFixedSize(22, 22)
            b.setAccessibleName(QColor.fromRgbF(*rgb).name())
            b.setToolTip(QColor.fromRgbF(*rgb).name())
            b.setStyleSheet(f"background:{QColor.fromRgbF(*rgb).name()}; border:1px solid rgba(34,36,79,.28);"
                            "border-radius:11px;")
            b.clicked.connect(lambda _=False, c=rgb: (m.close(), self._set(c)))
            grid.addWidget(b, n // 5, n % 5)
        wa = QWidgetAction(m)
        wa.setDefaultWidget(grid_w)
        m.addAction(wa)
        if self.allow_none:
            m.addAction("No fill", lambda: self._set(None))
        m.addAction("More colours…", self._pick)
        m.exec(self.mapToGlobal(self.rect().bottomLeft()))

    def _pick(self):
        c = QColorDialog.getColor(QColor.fromRgbF(*(self.rgb or (0, 0, 0))), self, "Pick colour")
        if c.isValid():
            self._set((c.redF(), c.greenF(), c.blueF()))


def _buttons(dlg):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


class EditTextDialog(QDialog):
    def __init__(self, parent, line):
        super().__init__(parent)
        self.setWindowTitle("Edit text")
        self.setMinimumWidth(460)
        from .ops import int_to_rgb, base14_for
        f = QFormLayout(self)
        self.text = QLineEdit(line["text"])
        self.text.selectAll()
        self.size = QDoubleSpinBox()
        self.size.setRange(2, 300)
        self.size.setValue(line["size"])
        self.color = ColorButton(int_to_rgb(line["color"]))
        f.addRow("Text:", self.text)
        f.addRow("Size:", self.size)
        f.addRow("Colour:", self.color)
        hint = QLabel(f"Original font: {line['font']} → written as built-in “{base14_for(line['font'], line['flags'])}”.\n"
                      "Leave empty to delete the line.")
        hint.setStyleSheet("color:gray")
        f.addRow(hint)
        f.addRow(_buttons(self))

    def values(self):
        return self.text.text(), self.size.value(), self.color.rgb


class TextBoxDialog(QDialog):
    def __init__(self, parent, color=(0, 0, 0)):
        super().__init__(parent)
        self.setWindowTitle("Add text")
        f = QFormLayout(self)
        self.text = QPlainTextEdit()
        self.text.setMinimumSize(380, 110)
        self.size = QDoubleSpinBox()
        self.size.setRange(4, 200)
        self.size.setValue(12)
        self.color = ColorButton((0, 0, 0))
        f.addRow("Text:", self.text)
        f.addRow("Size:", self.size)
        f.addRow("Colour:", self.color)
        f.addRow(_buttons(self))

    def values(self):
        return self.text.toPlainText(), self.size.value(), self.color.rgb


class FormFieldDialog(QDialog):
    def __init__(self, parent, wdg):
        super().__init__(parent)
        self.setWindowTitle(f"Fill field: {wdg.field_label or wdg.field_name}")
        f = QVBoxLayout(self)
        f.addWidget(QLabel(wdg.field_label or wdg.field_name or "Field"))
        self.kind = wdg.field_type
        if self.kind in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX):
            self.w = QComboBox()
            self.w.setEditable(self.kind == pymupdf.PDF_WIDGET_TYPE_COMBOBOX)
            for c in wdg.choice_values or []:
                self.w.addItem(c[1] if isinstance(c, (list, tuple)) else str(c))
            if wdg.field_value:
                self.w.setCurrentText(str(wdg.field_value))
        elif wdg.field_flags & 4096:  # multiline
            self.w = QPlainTextEdit(str(wdg.field_value or ""))
        else:
            self.w = QLineEdit(str(wdg.field_value or ""))
            if wdg.text_maxlen:
                self.w.setMaxLength(wdg.text_maxlen)
        f.addWidget(self.w)
        f.addWidget(_buttons(self))
        self.setMinimumWidth(380)

    def value(self):
        if isinstance(self.w, QComboBox):
            return self.w.currentText()
        if isinstance(self.w, QPlainTextEdit):
            return self.w.toPlainText()
        return self.w.text()


class SignaturePad(QWidget):
    """Draw a signature, or show one loaded from an image file (drawing again replaces the image)."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(520, 200)
        self.strokes: list[list[QPointF]] = []
        self.image: bytes | None = None
        self.setCursor(Qt.CrossCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), Qt.white)
        p.setPen(QPen(QColor("#bbb"), 1, Qt.DashLine))
        y = self.height() * 0.75
        p.drawLine(20, int(y), self.width() - 20, int(y))
        if self.image:
            img = QImage.fromData(self.image)
            box = QRectF(self.rect()).adjusted(20, 16, -20, -16)
            s = min(box.width() / max(img.width(), 1), box.height() / max(img.height(), 1), 1.0)
            w, h = img.width() * s, img.height() * s
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h), img)
        self._draw(p)

    def _draw(self, p, color=QColor(20, 30, 90)):
        p.setPen(QPen(color, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            if len(s) > 1:
                path = QPainterPath(s[0])
                for pt in s[1:]:
                    path.lineTo(pt)
                p.drawPath(path)

    def mousePressEvent(self, e):
        self.image = None
        self.strokes.append([e.position()])
        self.update()

    def mouseMoveEvent(self, e):
        if self.strokes:
            self.strokes[-1].append(e.position())
            self.update()

    def clear(self):
        self.strokes = []
        self.image = None
        self.update()

    def set_image(self, png: bytes):
        self.strokes = []
        self.image = png
        self.update()

    def to_png(self) -> bytes | None:
        if self.image and not self.strokes:
            return self.image
        pts = [p for s in self.strokes for p in s]
        if not pts:
            return None
        x0 = min(p.x() for p in pts) - 4
        y0 = min(p.y() for p in pts) - 4
        x1 = max(p.x() for p in pts) + 4
        y1 = max(p.y() for p in pts) + 4
        scale = 3
        img = QImage(int((x1 - x0) * scale), int((y1 - y0) * scale), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(scale, scale)
        p.translate(-x0, -y0)
        self._draw(p)
        p.end()
        return _png_bytes(img)


def _png_bytes(img: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _new_signature_name() -> str:
    names = set(list_signatures())
    if not names:
        return "My signature"
    n = len(names) + 1
    while f"Signature {n}" in names:
        n += 1
    return f"Signature {n}"


class SignatureDialog(QDialog):
    """Draw (or load) one named signature and save it. `name` = the saved name after OK."""

    def __init__(self, parent, name: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("New signature")
        self.name = None
        v = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit(name or _new_signature_name())
        self.name_edit.selectAll()
        form.addRow("Name", self.name_edit)
        v.addLayout(form)
        v.addWidget(QLabel("Draw with the mouse or pen, or use an image file. It's saved on this computer."))
        self.pad = SignaturePad()
        v.addWidget(self.pad)
        h = QHBoxLayout()
        clear = QPushButton("Clear")
        clear.clicked.connect(self.pad.clear)
        load = QPushButton("Use image file…")
        load.clicked.connect(self._load)
        h.addWidget(clear)
        h.addWidget(load)
        h.addStretch()
        v.addLayout(h)
        v.addWidget(_buttons(self))

    def _load(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Signature image", "", "Images (*.png *.jpg *.jpeg)")
        if path:
            img = QImage(path)
            if not img.isNull():
                self.pad.set_image(_png_bytes(img))

    def accept(self):
        png = self.pad.to_png()
        name = self.name_edit.text().strip()
        if not name:
            self.name_edit.setFocus()
            return
        if not png:
            return                                   # nothing drawn: keep the dialog open
        if name in list_signatures() and QMessageBox.question(
                self, "Replace signature", f"Replace the signature named \u201c{name}\u201d?") != QMessageBox.Yes:
            return
        self.name = save_signature(name, png)
        super().accept()


class SignaturesDialog(QDialog):
    """Your saved signatures: pick the one to place, add, rename or delete. `name` = the chosen one."""
    THUMB = QSize(220, 80)

    def __init__(self, parent, title="Choose a signature"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.name = None
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Pick the signature to place. Double-click to use it straight away."))
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setSpacing(6)
        self.list.setIconSize(self.THUMB)
        self.list.setGridSize(QSize(self.THUMB.width() + 28, self.THUMB.height() + 48))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True)
        self.list.setMinimumSize(520, 260)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        self.list.currentItemChanged.connect(lambda *_: self._enable())
        v.addWidget(self.list)
        h = QHBoxLayout()
        self.b_new = QPushButton("New signature…")
        self.b_new.clicked.connect(self._new)
        self.b_rename = QPushButton("Rename…")
        self.b_rename.clicked.connect(self._rename)
        self.b_delete = QPushButton("Delete")
        self.b_delete.clicked.connect(self._delete)
        for b in (self.b_new, self.b_rename, self.b_delete):
            h.addWidget(b)
        h.addStretch()
        v.addLayout(h)
        self.bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = self.bb.button(QDialogButtonBox.Ok)
        ok.setText("Use signature")
        ok.setMinimumWidth(ok.fontMetrics().horizontalAdvance("Use signature") + 32)
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        v.addWidget(self.bb)
        self._fill(current_signature_name())

    def _thumb(self, png: bytes) -> QIcon:
        pm = QPixmap(self.THUMB)
        pm.fill(Qt.white)
        img = QImage.fromData(png)
        if not img.isNull():
            box = QRectF(8, 8, self.THUMB.width() - 16, self.THUMB.height() - 16)
            s = min(box.width() / max(img.width(), 1), box.height() / max(img.height(), 1))
            w, h = img.width() * s, img.height() * s
            p = QPainter(pm)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h), img)
            p.end()
        icon = QIcon(pm)
        icon.addPixmap(pm, QIcon.Selected)          # keep the ink readable when selected (no tint)
        return icon

    def _fill(self, select=None):
        self.list.clear()
        for name in list_signatures():
            it = QListWidgetItem(self._thumb(signature_png(name) or b""), name)
            it.setData(Qt.UserRole, name)
            self.list.addItem(it)
            if name == select:
                self.list.setCurrentItem(it)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self._enable()

    def _enable(self):
        has = self.list.currentItem() is not None
        self.b_rename.setEnabled(has)
        self.b_delete.setEnabled(has)
        self.bb.button(QDialogButtonBox.Ok).setEnabled(has)

    def _selected(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _new(self):
        d = SignatureDialog(self)
        if d.exec():
            self._fill(d.name)

    def _rename(self):
        from PySide6.QtWidgets import QInputDialog
        old = self._selected()
        new, ok = QInputDialog.getText(self, "Rename signature", "Name", text=old)
        new = new.strip()
        if ok and new and new != old:
            if new in list_signatures():
                QMessageBox.information(self, "Rename signature", f"There's already a signature named \u201c{new}\u201d.")
                return
            self._fill(rename_signature(old, new))

    def _delete(self):
        name = self._selected()
        if QMessageBox.question(self, "Delete signature", f"Delete \u201c{name}\u201d?") == QMessageBox.Yes:
            delete_signature(name)
            self._fill(current_signature_name())

    def accept(self):
        name = self._selected()
        if not name:
            return
        set_current_signature(name)
        self.name = name
        super().accept()


class SecurityDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Password protect")
        self.setMinimumWidth(400)
        f = QFormLayout(self)
        self.user = QLineEdit()
        self.user.setEchoMode(QLineEdit.Password)
        self.user2 = QLineEdit()
        self.user2.setEchoMode(QLineEdit.Password)
        self.owner = QLineEdit()
        self.owner.setEchoMode(QLineEdit.Password)
        self.owner.setPlaceholderText("optional — needed to change permissions")
        self.print_ok = QCheckBox("Allow printing")
        self.print_ok.setChecked(True)
        self.copy_ok = QCheckBox("Allow copying text")
        self.copy_ok.setChecked(True)
        self.edit_ok = QCheckBox("Allow editing")
        self.edit_ok.setChecked(True)
        f.addRow("Open password:", self.user)
        f.addRow("Confirm:", self.user2)
        f.addRow("Owner password:", self.owner)
        f.addRow(self.print_ok)
        f.addRow(self.copy_ok)
        f.addRow(self.edit_ok)
        self.err = QLabel()
        self.err.setStyleSheet("color:#d33")
        f.addRow(self.err)
        f.addRow(_buttons(self))

    def accept(self):
        if not self.user.text():
            self.err.setText("Enter a password.")
            return
        if self.user.text() != self.user2.text():
            self.err.setText("Passwords don't match.")
            return
        super().accept()

    def values(self):
        perm = pymupdf.PDF_PERM_ACCESSIBILITY
        if self.print_ok.isChecked():
            perm |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
        if self.copy_ok.isChecked():
            perm |= pymupdf.PDF_PERM_COPY
        if self.edit_ok.isChecked():
            perm |= pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_ASSEMBLE
        return {"user": self.user.text(), "owner": self.owner.text() or self.user.text(), "permissions": perm}


class CertSignDialog(QDialog):
    """Sign with a certificate: the .pfx / .p12 file, its password, and an optional reason and place."""

    def __init__(self, parent, field=None, settings=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Sign with Certificate" + (f": {field}" if field else ""))
        self.setMinimumWidth(460)
        f = QFormLayout(self)
        intro = QLabel("A certificate signature proves who signed and that the document hasn't changed since. "
                       "Kulo saves a signed copy; edit the document before signing, not after.")
        intro.setWordWrap(True)
        f.addRow(intro)
        row = QHBoxLayout()
        self.path = QLineEdit((settings.value("cert_path", "") if settings is not None else "") or "")
        self.path.setPlaceholderText("your certificate (.pfx or .p12)")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        f.addRow("Certificate:", row)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        f.addRow("Password:", self.password)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("optional, e.g. I approve this document")
        f.addRow("Reason:", self.reason)
        self.location = QLineEdit()
        self.location.setPlaceholderText("optional, e.g. Manila")
        f.addRow("Place:", self.location)
        self.err = QLabel()
        self.err.setStyleSheet("color:#d33")
        self.err.setWordWrap(True)
        f.addRow(self.err)
        f.addRow(_buttons(self))

    def _browse(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Certificate", os.path.dirname(self.path.text()),
                                              "Certificates (*.pfx *.p12);;All files (*)")
        if path:
            self.path.setText(path)

    def accept(self):
        from dahon import sign
        if not os.path.isfile(self.path.text()):
            self.err.setText("Choose your certificate file (.pfx or .p12).")
            return
        try:
            sign.load_signer(self.path.text(), self.password.text())
        except sign.SigningError as e:
            self.err.setText(str(e)[0].upper() + str(e)[1:])
            return
        if self.settings is not None:
            self.settings.setValue("cert_path", self.path.text())
        super().accept()

    def values(self):
        return {"pfx": self.path.text(), "password": self.password.text(), "reason": self.reason.text().strip(),
                "location": self.location.text().strip()}


class PageNumbersDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Add page numbers")
        self.setMinimumWidth(360)
        f = QFormLayout(self)
        self.fmt = QLineEdit("{n} / {total}")
        self.pos = QComboBox()
        self.pos.addItems(["bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left"])
        self.size = QSpinBox()
        self.size.setRange(6, 36)
        self.size.setValue(10)
        f.addRow("Format:", self.fmt)
        f.addRow(QLabel("{n} = page number, {total} = page count"))
        f.addRow("Position:", self.pos)
        f.addRow("Size:", self.size)
        f.addRow(_buttons(self))

    def values(self):
        return self.fmt.text(), self.size.value(), self.pos.currentText()


class MergeDialog(QDialog):
    def __init__(self, parent, initial=None):
        super().__init__(parent)
        self.setWindowTitle("Merge files")
        self.resize(520, 380)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Files are merged top to bottom. Drag to reorder."))
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        for p in initial or []:
            self.list.addItem(p)
        v.addWidget(self.list)
        h = QHBoxLayout()
        add = QPushButton("Add files…")
        add.clicked.connect(self._add)
        rm = QPushButton("Remove")
        rm.clicked.connect(lambda: [self.list.takeItem(self.list.row(i)) for i in self.list.selectedItems()])
        h.addWidget(add)
        h.addWidget(rm)
        h.addStretch()
        v.addLayout(h)
        v.addWidget(_buttons(self))

    def _add(self):
        from PySide6.QtWidgets import QFileDialog
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files", "",
                                                "Documents (*.pdf *.xps *.epub *.png *.jpg *.jpeg *.tif *.tiff)")
        for p in paths:
            self.list.addItem(p)

    def paths(self):
        return [self.list.item(i).text() for i in range(self.list.count())]


class MetadataDialog(QDialog):
    FIELDS = ["title", "author", "subject", "keywords", "creator", "producer"]

    def __init__(self, parent, meta):
        super().__init__(parent)
        self.setWindowTitle("Document properties")
        f = QFormLayout(self)
        self.edits = {}
        for k in self.FIELDS:
            e = QLineEdit(meta.get(k) or "")
            self.edits[k] = e
            f.addRow(k.capitalize() + ":", e)
        for k in ("format", "creationDate", "modDate", "encryption"):
            if meta.get(k):
                f.addRow(k + ":", QLabel(str(meta[k])))
        f.addRow(_buttons(self))
        self.setMinimumWidth(440)

    def values(self):
        return {k: e.text() for k, e in self.edits.items()}
