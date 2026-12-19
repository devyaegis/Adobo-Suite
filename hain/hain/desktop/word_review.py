"""Review commands: footnotes/endnotes, tracked changes, comments and spelling."""
from __future__ import annotations

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QInputDialog, QMenu

from . import comments as cm
from . import docio, icons, notes, spell
from . import trackchanges as tc
from .word_common import _review_icon


class WordReviewMixin:
    """Notes, tracked changes, comments and spelling (mixed into WordMixin)."""

    # ---- footnotes and endnotes
    def insert_footnote(self, _checked=False, kind: str = "foot"):
        if self.md_mode:
            return
        doc = self.editor.document()
        c = self.editor.textCursor()
        if c.currentFrame() != doc.rootFrame() and c.currentTable() is None:
            self.statusBar().showMessage("Footnotes go in the main text.", 4000)
            return
        word = "footnote" if kind == "foot" else "endnote"
        nc = notes.insert(doc, c, kind)
        if kind == "foot" and self.editor.paged:
            # Print layout shows footnotes at the foot of the page, painted: ask for the text instead
            nid = nc.block().blockFormat().property(docio.NOTE_PROP)
            notes.set_paged(doc, True)
            text, ok = QInputDialog.getMultiLineText(self, "Footnote", "Footnote text:")
            if not ok:
                doc.undo()
                return
            notes.set_text(doc, nid, text)
            end = next((e for n, _s, e in notes.refs(doc) if n == nid), None)
            if end is not None:
                c = QTextCursor(doc)
                c.setPosition(end)
                self.editor.setTextCursor(c)
            self.statusBar().showMessage("Footnote added at the foot of the page. Right-click its number to edit "
                                         "it; it's saved to Word as a real footnote.", 6000)
            return
        self.editor.setTextCursor(nc)
        self.editor.ensureCursorVisible()
        self.editor.setFocus()
        self.statusBar().showMessage(f"Type the {word}. It's saved to Word as a real {word}.", 5000)

    def insert_endnote(self, _checked=False):
        self.insert_footnote(kind="end")

    def edit_footnote(self, nid: str):
        doc = self.editor.document()
        text, ok = QInputDialog.getMultiLineText(self, "Edit footnote", "Footnote text:", notes.text_of(doc, nid))
        if ok:
            notes.set_text(doc, nid, text)

    def _note_hook(self, menu: QMenu, cursor, click):
        if self.md_mode:
            return
        nc = QTextCursor(click)
        nc.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
        cf = nc.charFormat() if nc.charFormat().hasProperty(docio.NOTE_PROP) else click.charFormat()
        nid = cf.property(docio.NOTE_PROP)
        if not nid:
            return
        if notes.kind_of(cf) == "foot":
            menu.addAction(icons.get("footnote"), "Edit footnote…", lambda: self.edit_footnote(nid))
        else:
            menu.addAction(icons.get("footnote"), "Go to endnote", lambda: self._go_note(nid))

    def _go_note(self, nid: str):
        b = notes.note_block(self.editor.document(), nid)
        if b is not None:
            c = QTextCursor(b)
            c.movePosition(QTextCursor.EndOfBlock)
            self.editor.setTextCursor(c)
            self.editor.ensureCursorVisible()

    def _renumber_notes(self):
        if self.md_mode:
            return
        doc = self.editor.document()
        for kind in notes.KINDS:
            if notes.notes_frame(doc, kind) is not None:
                notes.renumber(doc, kind=kind)
        notes.set_paged(doc, self.editor.paged)

    # ---- tracked changes
    def _changes_here(self) -> list:
        doc = self.editor.document()
        c = self.editor.textCursor()
        if c.hasSelection():
            return tc.in_range(doc, c.selectionStart(), c.selectionEnd())
        ch = tc.change_at(doc, c.position())
        return [ch] if ch else []

    def _resolve_changes(self, accept: bool):
        if self.md_mode:
            return
        doc = self.editor.document()
        items = self._changes_here()
        if not items:
            self.statusBar().showMessage("No tracked change at the cursor. Use Next change to find one.", 4000)
            return
        start = min(ch.start for ch in items)
        (tc.accept if accept else tc.reject)(doc, items)
        n = len(items)
        what = ("Accepted" if accept else "Rejected") + (f" {n} changes" if n > 1 else " the change")
        if not self.step_change(1, start, quiet=True):
            c = QTextCursor(doc)
            c.setPosition(min(start, doc.characterCount() - 1))
            self.editor.setTextCursor(c)
            what += ". No more tracked changes after it"
        self.statusBar().showMessage(what + ".", 5000)

    def toggle_track(self, on: bool):
        e = self.editor
        if self.md_mode:
            self.a_track.setChecked(False)
            self.statusBar().showMessage("Track changes works in Word documents, not in Markdown source.", 5000)
            return
        e.track_author = cm.user_name(self.settings)
        e.set_tracking(on)
        self.a_track.setChecked(on)
        self.statusBar().showMessage(f"Track changes on: your edits are recorded as changes by {e.author()}."
                                     if on else "Track changes off.", 5000)

    def accept_change(self):
        self._resolve_changes(True)

    def reject_change(self):
        self._resolve_changes(False)

    def accept_all_changes(self):
        n = tc.accept_all(self.editor.document())
        self.statusBar().showMessage(f"Accepted {n} tracked change{'s' if n != 1 else ''}." if n else
                                     "There are no tracked changes.", 5000)

    def reject_all_changes(self):
        n = tc.reject_all(self.editor.document())
        self.statusBar().showMessage(f"Rejected {n} tracked change{'s' if n != 1 else ''}." if n else
                                     "There are no tracked changes.", 5000)

    def step_change(self, d: int, from_pos: int | None = None, quiet: bool = False) -> bool:
        """Select the next (d > 0) or previous tracked change; returns False if there is none."""
        doc = self.editor.document()
        chs = tc.changes(doc)
        c = self.editor.textCursor()
        if d > 0:
            pos = from_pos if from_pos is not None else max(c.selectionEnd(), c.position())
            found = next((ch for ch in chs if ch.start >= pos), None)
        else:
            pos = c.selectionStart()
            found = next((ch for ch in reversed(chs) if ch.end <= pos), None)
        if found is None:
            if not quiet:
                self.statusBar().showMessage("No more tracked changes." if chs else
                                             "There are no tracked changes.", 4000)
            return False
        c = QTextCursor(doc)
        c.setPosition(found.start)
        c.setPosition(found.end, QTextCursor.KeepAnchor)
        self.editor.setTextCursor(c)
        self.editor.ensureCursorVisible()
        if not quiet:
            self.statusBar().showMessage(found.describe(), 5000)
        return True

    def _change_cursor(self):
        """Text typed next to a tracked change isn't part of it (neither an insertion/deletion nor a formatting
        change); the status bar says whose change is here."""
        e = self.editor
        c = e.textCursor()
        cf = c.charFormat()
        i = tc.info(cf)
        if self.md_mode or (i is None and not cf.hasProperty(tc.REV_FMT_PROP)):
            return
        if not c.hasSelection():
            e.setCurrentCharFormat(tc.typed_format(cf))
        if i is not None and not e.tracking():        # while recording, the status bar would flicker with every key
            self.statusBar().showMessage(tc.Change(*i, 0, 0).describe(), 4000)

    def _change_hook(self, menu: QMenu, cursor, click):
        if self.md_mode:
            return
        doc = self.editor.document()
        ch = tc.change_at(doc, click.position())
        if ch is None or not (ch.start <= click.position() < ch.end):
            return
        menu.addAction(_review_icon(True), f"Accept change ({ch.author or 'unknown'})",
                       lambda: (tc.accept(doc, [ch]), None)[1])
        menu.addAction(_review_icon(False), "Reject change", lambda: (tc.reject(doc, [ch]), None)[1])

    # ================================================================ Layout
    # ---- comments
    def _comment_tip(self, cid: str) -> str:
        d = cm.all_comments(self.editor.document()).get(cid)
        if not d:
            return ""
        from .editor import _esc
        return f"<b>{_esc(d.get('author') or 'Comment')}</b>: {_esc(d.get('text', ''))}"

    def new_comment(self):
        if self.md_mode:
            return
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        if not c.hasSelection():
            self.statusBar().showMessage("Select the text you want to comment on.", 4000)
            return
        dlg = cm.CommentDialog(c.selectedText().replace(" ", " "), parent=self)
        if not dlg.exec() or not dlg.text():
            return
        cid = cm.add(self.editor.document(), c, dlg.text(), cm.user_name(self.settings))
        self.editor.active_comment = cid
        self._refresh_side(select=cid)
        self.right.setCurrentWidget(self.comments_panel)

    def edit_comment(self, cid: str | None = None):
        cid = cid or self.comments_panel.current() or self.editor.comment_at(self.editor.textCursor().position())
        d = cm.all_comments(self.editor.document()).get(cid or "")
        if not d:
            return
        rng = next(((s, e) for k, s, e in self.editor.comment_ranges() if k == cid), None)
        quoted = ""
        if rng:
            c = QTextCursor(self.editor.document())
            c.setPosition(rng[0])
            c.setPosition(rng[1], QTextCursor.KeepAnchor)
            quoted = c.selectedText()
        dlg = cm.CommentDialog(quoted, d.get("text", ""), self, "Edit comment")
        if dlg.exec() and dlg.text():
            cm.set_text(self.editor.document(), cid, dlg.text())
            self._refresh_side(select=cid)

    def delete_comment(self, cid: str | None = None):
        if not isinstance(cid, str):
            cid = None
        cid = cid or self.comments_panel.current() or self.editor.comment_at(self.editor.textCursor().position())
        if not cid:
            self.statusBar().showMessage("Put the cursor in commented text, or pick a comment in the pane.", 4000)
            return
        cm.remove(self.editor.document(), cid)
        self.editor.active_comment = None
        self.editor.refresh_marks()
        self._refresh_side()

    def select_comment(self, cid: str):
        rng = next(((s, e) for k, s, e in self.editor.comment_ranges() if k == cid), None)
        if not rng:
            return
        c = QTextCursor(self.editor.document())
        c.setPosition(rng[0])
        c.setPosition(rng[1], QTextCursor.KeepAnchor)
        self.editor.setTextCursor(c)
        self.editor.scroll_to_cursor(c)
        self.editor.active_comment = cid
        self.editor.refresh_marks()

    def step_comment(self, d: int):
        rs = self.editor.comment_ranges()
        if not rs:
            self.statusBar().showMessage("No comments.", 3000)
            return
        pos = self.editor.textCursor().selectionStart()
        starts = sorted({(s, k) for k, s, e in rs})
        if d > 0:
            nxt = next((k for s, k in starts if s > pos), starts[0][1])
        else:
            nxt = next((k for s, k in reversed(starts) if s < pos), starts[-1][1])
        self.select_comment(nxt)
        self._refresh_side(select=nxt)
        self.right.setCurrentWidget(self.comments_panel)

    def show_comments(self):
        self._refresh_side()
        self.right.setCurrentWidget(self.comments_panel)

    def _comment_clicked(self, cid: str):
        self.editor.active_comment = cid
        self.editor.refresh_marks()
        self._refresh_side(select=cid)

    def _comment_hook(self, menu: QMenu, cursor, click):
        if self.md_mode:
            return
        cid = self.editor.comment_at(click.position())
        if cid:
            menu.addAction(icons.get("comment"), "Edit comment…", lambda: self.edit_comment(cid))
            menu.addAction(icons.get("comment_delete"), "Delete comment", lambda: self.delete_comment(cid))
        elif cursor.hasSelection():
            menu.addAction(icons.get("comment"), "New comment…", self.new_comment)

    def _refresh_side(self, select: str | None = None):
        doc = self.editor.document()
        self.a_track.setChecked(self.editor.tracking())     # a Word file can open with Track changes on
        self.comments_panel.refresh(doc, self.editor.comment_ranges(), select)
        if self.nav.isVisible():
            self.nav.refresh(doc, self.editor.textCursor().blockNumber())

    # ---- spelling
    def toggle_spell(self, on: bool):
        if not spell.AVAILABLE:
            self.a_spell.setChecked(False)
            return
        self.settings.setValue("spell", "true" if on else "false")
        if on and not self.md_mode:
            if self.speller is None:
                try:
                    self.speller = spell.Speller()
                except Exception as err:  # noqa: BLE001 - a broken dictionary shouldn't stop the editor
                    self.statusBar().showMessage(f"Spell check unavailable: {err}", 6000)
                    self.a_spell.setChecked(False)
                    return
            if self.spell_hl is None:
                self.spell_hl = spell.SpellHighlighter(self.editor.document(), self.speller)
        elif self.spell_hl is not None:
            self.spell_hl.setDocument(None)
            self.spell_hl = None

    def _spell_hook(self, menu: QMenu, cursor, click):
        if self.spell_hl is None:
            return
        b = click.block()
        hit = spell.word_at(b.text(), click.position() - b.position())
        if not hit or not self.speller.bad(hit[2]):
            return
        s, e_, word = hit
        sugg = self.speller.suggestions(word)

        def replace(w):
            c = QTextCursor(self.editor.document())
            c.setPosition(b.position() + s)
            c.setPosition(b.position() + e_, QTextCursor.KeepAnchor)
            self.editor.replace_text(c, w, c.charFormat())       # tracked while Track changes is on
        for w in sugg:
            a = menu.addAction(w, lambda w=w: replace(w))
            f = a.font()
            f.setBold(True)
            a.setFont(f)
        if not sugg:
            menu.addAction("(no suggestions)").setEnabled(False)
        menu.addAction("Add to dictionary", lambda: (self.speller.add(word), self.spell_hl.rehighlight()))
        menu.addAction("Ignore", lambda: (self.speller.ignore(word), self.spell_hl.rehighlight()))

    # ================================================================ View
    # ================================================================ markdown mode hook
    def set_md_mode(self, on: bool):
        super().set_md_mode(on)
        if getattr(self, "speller", "missing") == "missing":
            return
        if on and self.spell_hl is not None:
            self.spell_hl.setDocument(None)
            self.spell_hl = None
        elif not on and self.a_spell.isChecked():
            self.toggle_spell(True)
        if on:
            self.editor.active_comment = None
