"""Research features for the main window: sources, citation styles, bibliography, Markdown mode, AI on sources."""
from __future__ import annotations

import os
import re
import urllib.parse

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout)

from .. import llm, styles
from .. import sourcenote as sn
from ..citations import PANDOC_PART, PANDOC_RE, find_references_section, surnames
from ..library import Source, create_note, load_sources, save_source
from . import docio, layout
from .markdown import MarkdownHighlighter, render_for_export
from .sources_ui import SourceDialog

APP = "Hain"


def blank_out(text: str) -> str:
    """Hide frontmatter, HTML comments and code blocks from the checker (same length, so positions stay)."""
    def sp(m):
        return re.sub(r"[^\n]", " ", m.group())
    text = re.sub(r"\A---[ \t]*\n.*?\n---[ \t]*(?:\n|\Z)", sp, text, flags=re.S)
    text = re.sub(r"<!--.*?-->", sp, text, flags=re.S)
    return re.sub(r"^```.*?^```", sp, text, flags=re.S | re.M)


def page_of(locator: str) -> str:
    m = re.search(r"(\d+(?:\s*[-–]\s*\d+)?)", locator or "")
    return re.sub(r"\s*[-–]\s*", "–", m.group(1)) if m else ""


def insert_markup(cur: QTextCursor, text: str, base: QTextCharFormat):
    """Insert text where *x* becomes italic."""
    for i, part in enumerate(re.split(r"\*([^*]+)\*", text)):
        if not part:
            continue
        f = QTextCharFormat(base)
        if i % 2:
            f.setFontItalic(True)
        cur.insertText(part, f)


def obsidian_vault(path: str) -> str | None:
    d = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isdir(os.path.join(d, ".obsidian")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


class ResearchMixin:
    """Mixed into MainWindow (needs: editor, project, result, sources_panel, source, settings, ...)."""

    # ------------------------------------------------------------ settings
    @property
    def style(self) -> str:
        s = self.project.settings.get("style") or self.settings.value("style", "APA 7")
        return s if s in styles.STYLES else "APA 7"

    def set_style(self, s: str):
        self.project.settings["style"] = s
        self.settings.setValue("style", s)
        if self.project.doc_path:
            self.project.save()
        self.sources_panel.style = s
        self.sources_panel.set_data(self.sources, self.result, self.notes_dirs())
        self.statusBar().showMessage(f"Citation style: {s}. Use Update bibliography / Convert citations to apply.",
                                     6000)

    def notes_dirs(self) -> list[str]:
        g = self.settings.value("notes_dirs", []) or []
        if isinstance(g, str):
            g = [g]
        # opened from a Sarsa skill: that skill's notes come first
        g = [d for d in os.environ.get("ADOBO_NOTES_DIRS", "").split(os.pathsep) if d] + list(g)
        return [d for d in list(dict.fromkeys(list(g) + list(self.project.note_dirs))) if os.path.isdir(d)]

    def choose_notes_folder(self):
        start = (self.notes_dirs() or [os.path.expanduser("~")])[0]
        d = QFileDialog.getExistingDirectory(self, "Folder with your source notes (e.g. your Obsidian vault)", start)
        if d:
            self.settings.setValue("notes_dirs", [d])
            self.reload_sources(self.quick_check)

    # ------------------------------------------------------------ sources
    def reload_sources(self, then=None):
        from .app import Job
        job = Job(load_sources, self.project, self.notes_dirs())

        def done(srcs, err):
            if err:
                self.statusBar().showMessage(f"Couldn't load sources: {err}", 8000)
                srcs = []
            self.sources = srcs
            self.sources_panel.style = self.style
            self.sources_panel.set_data(self.sources, self.result, self.notes_dirs())
            if then:
                then()
        job.done.connect(done)
        job.start()

    def edit_source(self, s: Source):
        dlg = SourceDialog(s.meta, self.style, self)
        if dlg.exec():
            old_key = s.key
            s.meta = dlg.result_meta()
            save_source(self.project, s)
            if old_key != s.key:
                self.statusBar().showMessage(f"Citekey changed: {old_key} → {s.key}", 6000)
            self.reload_sources(self.quick_check)

    def make_note(self, s: Source):
        dirs = self.notes_dirs()
        folder = dirs[0] if dirs else None
        if not folder:
            folder = QFileDialog.getExistingDirectory(self, "Where should source notes go? (e.g. a folder in your "
                                                      "Obsidian vault)", os.path.expanduser("~"))
            if not folder:
                return
            self.settings.setValue("notes_dirs", [folder])
        path = create_note(self.project, s, folder)
        self.statusBar().showMessage(f"Created {path}", 6000)
        self.open_note(s)
        self.reload_sources()

    def open_note(self, s: Source):
        if not s.note:
            return
        vault = obsidian_vault(s.note)
        if vault:
            QDesktopServices.openUrl(QUrl("obsidian://open?path=" + urllib.parse.quote(os.path.abspath(s.note))))
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(s.note))

    def _source_for_entry(self, e):
        return self.result.entry_source.get(e.index) if self.result is not None else None

    def _meta_for_entry(self, e) -> sn.SourceMeta:
        s = self._source_for_entry(e)
        if s is not None:
            return s.meta
        return sn.SourceMeta(title=e.title, authors=[f"{x}," for x in surnames(e.authors)] or [e.surname.title()],
                             year=e.year)

    # ------------------------------------------------------------ citation text
    def _uses_citekeys(self) -> bool:
        return self.md_mode and "[@" in self.editor.document().toPlainText()

    def _ieee_number(self, meta: sn.SourceMeta) -> int:
        order = self._cited_sources()
        for i, s in enumerate(order):
            if s.meta is meta or s.key == (meta.citekey or sn.make_citekey(meta)):
                return i + 1
        return len(order) + 1

    def cite_text(self, meta: sn.SourceMeta, page: str = "", narrative=False, citekey=None) -> str:
        if citekey is None:
            citekey = self._uses_citekeys()
        if citekey:
            key = meta.citekey or sn.make_citekey(meta)
            loc = f", p. {page}" if page and "–" not in page else f", pp. {page}" if page else ""
            return f"@{key} [{loc[2:]}]" if narrative and loc else f"@{key}" if narrative else f"[@{key}{loc}]"
        item = styles.CiteItem(meta, page, self._ieee_number(meta) if self.style == "IEEE" else None)
        return styles.narrative(item, self.style) if narrative else styles.in_text([item], self.style)

    def _insert_at_cursor(self, text: str, select=False):
        c = self.editor.textCursor()
        prev = self.editor.document().characterAt(c.position() - 1)
        lead = "" if c.atBlockStart() or prev in "  (\n" else " "
        start = c.position() + len(lead)
        c.insertText(lead + text, docio.base_char_format() if not self.md_mode else QTextCharFormat())
        if select:
            c.setPosition(start)
            c.setPosition(start + len(text), QTextCursor.KeepAnchor)
            self.editor.setTextCursor(c)
        self.editor.setFocus()

    def insert_citation_dialog(self, preselect: Source | None = None):
        items = [(s.label + (f" — {s.meta.title}" if s.meta.title else ""), s.meta, s) for s in
                 sorted(self.sources, key=lambda s: styles.sort_key(s.meta))]
        if self.result is not None:
            for e in self.result.entries:
                if e.index not in self.result.entry_source:
                    items.append((f"{e.label} (reference list only)", self._meta_for_entry(e), None))
        if not items:
            QMessageBox.information(self, APP, "No sources yet. Add PDFs or choose your notes folder in the "
                                    "Sources tab, or write a “References” section.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Insert citation · {self.style}")
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        lst.setTextElideMode(Qt.ElideRight)    # long titles end in “…”
        for label, meta, s in items:
            it = QListWidgetItem(label)
            it.setData(0x0100, meta)
            lst.addItem(it)
            if preselect is not None and s is preselect:
                lst.setCurrentItem(it)
        if lst.currentRow() < 0:
            lst.setCurrentRow(0)
        page = QLineEdit(placeholderText="e.g. 12 or 12–14 (optional)")
        narr = QCheckBox("In the sentence: Smith and Jones (2020)")
        key = QCheckBox("As a citekey [@key] (Pandoc/Obsidian)")
        key.setChecked(self._uses_citekeys())
        key.setVisible(self.md_mode)
        form = QFormLayout()
        form.addRow("Page", page)
        form.addRow(narr)
        form.addRow(key)
        lay.addWidget(lst)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Insert")
        lay.addWidget(bb)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lst.itemDoubleClicked.connect(lambda *_: dlg.accept())
        dlg.resize(600, 420)
        if dlg.exec() and lst.currentItem():
            meta = lst.currentItem().data(0x0100)
            pg = re.sub(r"\s*[-–]\s*", "–", page.text().strip())
            self._insert_at_cursor(self.cite_text(meta, pg, narr.isChecked(), key.isChecked() and self.md_mode))

    def insert_highlight(self, s: Source, h: sn.Highlight):
        text = h.text or h.comment
        self._insert_at_cursor(f"“{text}” {self.cite_text(s.meta, h.page)}")

    def insert_pdf_selection(self, text: str, pdf: str, page: int):
        from ..refindex import get_refdoc
        label = get_refdoc(pdf).label(page if page is not None else 0)
        s = next((x for x in self.sources if x.pdf and os.path.normcase(x.pdf) == os.path.normcase(pdf)), None)
        if s is not None:
            self._insert_at_cursor(f"“{text}” {self.cite_text(s.meta, label)}")
        else:
            self._insert_at_cursor(f"“{text}” (Author, Year, p. {label})")
            self.statusBar().showMessage("This PDF isn't one of your sources yet. Fill in the author and year.", 8000)

    def paraphrase_highlight(self, s: Source, h: sn.Highlight):
        from .app import Job
        if not self.assistant.model.count() or not self.assistant.b_crit.isEnabled():
            QMessageBox.information(self, APP, "Paraphrasing uses Gisa, the local AI (Ollama). Start it with "
                                    "“ollama serve”, then press ↻ in the Gisa tab.")
            return
        self.statusBar().showMessage("Gisa is paraphrasing…")
        cite = self.cite_text(s.meta, h.page)
        job = Job(llm.paraphrase_checked, h.text or h.comment, model=self.assistant.model.currentText())
        job.kw["progress"] = lambda n: job.progress.emit(f"Gisa is paraphrasing… {n} tokens", 0.0)
        job.progress.connect(self._gisa_progress)

        def done(res, err):
            out, ok = res if res else ("", True)
            if err or not out:
                why = llm.describe_error(err) if err else "Gisa returned an empty answer. Try again."
                self.statusBar().showMessage(f"Paraphrase failed: {why}", 8000)
                return
            out = out.rstrip(". ")
            if not ok:
                self.statusBar().clearMessage()
                box = QMessageBox(QMessageBox.Icon.Warning, APP,
                                  "Gisa's paraphrase still repeats the source's wording (tried twice), so it wasn't "
                                  "inserted.", parent=self)
                box.setInformativeText(f"{out} {cite}.\n\nRewrite it in your own words, or insert it and rework it.")
                insert = box.addButton("Insert anyway", QMessageBox.ButtonRole.AcceptRole)
                box.addButton(QMessageBox.StandardButton.Cancel)
                box.exec()
                if box.clickedButton() is not insert:
                    return
            self._insert_at_cursor(f"{out} {cite}.", select=True)
            self.statusBar().showMessage("Gisa's paraphrase inserted and selected. Check it matches the source; "
                                         "Check document (F7) flags wording that's still too close.", 10000)
        job.done.connect(done)
        job.start()

    def _gisa_progress(self, msg: str, _frac: float = 0.0):
        self.statusBar().showMessage(msg)

    def show_highlight(self, s: Source, h: sn.Highlight):
        from ..refindex import get_refdoc
        from ..review import _target
        if not s.pdf:
            QMessageBox.information(self, APP, "This source has no PDF attached.")
            return
        rd = get_refdoc(s.pdf)
        hit = rd.find_quote(h.text) if h.text else None
        if hit:
            self.source.show_target(_target(rd, hit[0], hit[1], hit[2], s.label), s.label)
        else:
            p = rd.page_for_label(h.page) or 0
            self.source.show_pdf(s.pdf, s.label)
            self.source.view().go_to_page(p)
        self.right.setCurrentIndex(0)

    # ------------------------------------------------------------ bibliography
    def _cited_sources(self) -> list[Source]:
        """Sources in order of first citation."""
        res = self.result
        out = []
        if res is None:
            return out
        for c in sorted(res.cites, key=lambda c: c.start):
            s = c.source or (res.entry_source.get(c.entry.index) if c.entry is not None else None)
            if s is not None and s not in out:
                out.append(s)
        return out

    def update_bibliography(self):
        res = self.result
        cited = self._cited_sources()
        orphans = []
        if res is not None:
            orphans = [e for e in res.entries if e.index not in res.entry_source and e.cites]
        if not cited and not orphans:
            if not self.sources:
                QMessageBox.information(self, APP, "No cited sources found. Cite your sources first "
                                        "(References → Insert citation).")
                return
            if QMessageBox.question(self, APP, f"Nothing is cited yet. List all {len(self.sources)} sources?") \
                    != QMessageBox.Yes:
                return
            cited = list(self.sources)
        lines = styles.bibliography([s.meta for s in cited], self.style)
        lines += [e.text for e in orphans]  # entries without source details stay as written
        heading = styles.HEADINGS[self.style]
        doc = self.editor.document()
        text = doc.toPlainText()
        sec = find_references_section(blank_out(text) if self.md_mode else text)
        c = QTextCursor(doc)
        c.beginEditBlock()
        if sec:
            hs, cs, end = sec
            # stop at the next heading after the list (appendices etc.)
            if self.md_mode:
                m = re.search(r"^#{1,6}\s|^<!--", text[cs:], re.M)
                end = cs + m.start() if m else len(text)
                old_head = text[hs:cs]
                level = re.match(r"\s*(#*)", old_head).group(1) or "##"
            else:
                b = doc.findBlock(cs).next() if doc.findBlock(cs).position() < cs else doc.findBlock(cs)
                while b.isValid() and b.blockFormat().headingLevel() == 0:
                    b = b.next()
                end = b.position() - 1 if b.isValid() else len(text)
                level = doc.findBlock(hs).blockFormat().headingLevel() or 1
            c.setPosition(hs)
            c.setPosition(max(hs, end), QTextCursor.KeepAnchor)
            c.removeSelectedText()
        else:
            c.movePosition(QTextCursor.End)
            level = "##" if self.md_mode else 1
            if self.md_mode:
                c.insertText("\n\n" if not text.endswith("\n") else "\n")
            else:
                c.insertBlock()
        if self.md_mode:
            body = f"{level} {heading}\n\n" + "\n\n".join(lines) + "\n"
            c.insertText(body)
        else:
            bf = docio.block_format()
            bf.setHeadingLevel(level)
            bf.setTopMargin(12)
            bf.setBottomMargin(4)
            c.setBlockFormat(bf)
            c.setBlockCharFormat(docio.heading_char_format(level))
            c.insertText(heading, docio.heading_char_format(level))
            for line in lines:
                ef = docio.block_format()
                ef.setLeftMargin(48)
                ef.setTextIndent(-48 if self.style != "IEEE" else 0)
                ef.setBottomMargin(6)
                c.insertBlock(ef, docio.base_char_format())
                insert_markup(c, line, docio.base_char_format())
        c.endEditBlock()
        msg = f"Bibliography updated: {len(lines)} entries in {self.style}."
        if orphans:
            msg += f" {len(orphans)} entr{'y' if len(orphans) == 1 else 'ies'} without source details kept as written."
        self.statusBar().showMessage(msg, 8000)
        self.quick_check()

    def convert_citations(self):
        res = self.result
        if res is None or not res.cites:
            QMessageBox.information(self, APP, "No citations found to convert.")
            return
        groups: dict[tuple, list] = {}
        for c in res.cites:
            groups.setdefault((c.start, c.end), []).append(c)
        plan = []
        skipped = 0
        for (start, end), cs in sorted(groups.items(), reverse=True):
            metas = []
            for c in cs:
                s = c.source or (res.entry_source.get(c.entry.index) if c.entry is not None else None)
                meta = s.meta if s is not None else (self._meta_for_entry(c.entry) if c.entry is not None else None)
                if meta is None:
                    break
                metas.append((meta, page_of(c.locator)))
            if len(metas) != len(cs):
                skipped += 1
                continue
            if cs[0].narrative and len(cs) == 1:
                new = self.cite_text(metas[0][0], metas[0][1], narrative=True, citekey=False)
            else:
                items = [styles.CiteItem(m, p, self._ieee_number(m) if self.style == "IEEE" else None)
                         for m, p in metas]
                new = styles.in_text(items, self.style)
            if new != res.text[start:end]:
                plan.append((start, end, new))
        if not plan:
            QMessageBox.information(self, APP, f"All citations already match {self.style}." +
                                    (f" ({skipped} couldn't be matched to a source.)" if skipped else ""))
            return
        if QMessageBox.question(self, APP, f"Rewrite {len(plan)} in-text citation(s) in {self.style}?"
                                + (f"\n{skipped} citation(s) without a matching source are left alone." if skipped
                                   else "") + "\n\nYou can undo this with Ctrl+Z.") != QMessageBox.Yes:
            return
        if self._review_text() != res.text:
            QMessageBox.information(self, APP, "The document changed since the last check. Try again in a moment.")
            self.quick_check()
            return
        c = QTextCursor(self.editor.document())
        c.beginEditBlock()
        for start, end, new in plan:
            c.setPosition(start)
            c.setPosition(end, QTextCursor.KeepAnchor)
            c.insertText(new)
        c.endEditBlock()
        self.statusBar().showMessage(f"Converted {len(plan)} citations to {self.style}.", 6000)
        self.quick_check()

    # ------------------------------------------------------------ markdown mode & export
    def set_md_mode(self, on: bool):
        self.md_mode = on
        self.editor.setAcceptRichText(not on)
        if on and self.highlighter is None:
            self.highlighter = MarkdownHighlighter(self.editor.document())
        elif not on and self.highlighter is not None:
            self.highlighter.setDocument(None)
            self.highlighter = None
        for a in self.rich_only:
            if isinstance(a, QFont):
                continue
            a.setEnabled(not on)
        self.mode_label.setText("Markdown" if on else "Rich text")

    def md_wrap(self, marker: str):
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        t = c.selectedText()
        if t.startswith(marker) and t.endswith(marker) and len(t) > 2 * len(marker):
            c.insertText(t[len(marker):-len(marker)])
        else:
            c.insertText(f"{marker}{t}{marker}")

    def md_heading(self, level: int):
        c = self.editor.textCursor()
        c.movePosition(QTextCursor.StartOfBlock)
        c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        line = re.sub(r"^#{1,6}\s+", "", c.selectedText())
        c.insertText(("#" * level + " " if level else "") + line)

    def export_dialog(self):
        base = os.path.splitext(self.path or "Untitled")[0]
        path, filt = QFileDialog.getSaveFileName(self, "Export", base + ".docx", docio.EXPORT_FILTER)
        if not path:
            return
        ext = os.path.splitext(path)[1].lower() or (".pdf" if "PDF" in filt else ".docx")
        path = os.path.splitext(path)[0] + ext
        doc = self._export_document()
        try:
            if ext == ".pdf":
                docio.export_pdf(path, doc)
            elif ext in (".html", ".htm"):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(doc.toHtml())
            else:
                docio.save(path, doc)
        except PermissionError:
            QMessageBox.critical(self, APP, f"Couldn't write {os.path.basename(path)}. Is it open in Word?")
            return
        self.statusBar().showMessage(f"Exported {os.path.basename(path)}", 5000)

    def _export_document(self) -> QTextDocument:
        if not self.md_mode:
            return self.editor.document()
        by_key = {s.key.lower(): s for s in self.sources}
        used: list[Source] = []

        def cite(m):
            items = []
            for part in m.group("inner").split(";"):
                pm = PANDOC_PART.match(part)
                s = by_key.get(pm.group("key").rstrip(".,").lower()) if pm else None
                if s is None:
                    return None
                if s not in used:
                    used.append(s)
                items.append(styles.CiteItem(s.meta, page_of(pm.group("loc") or ""), used.index(s) + 1))
            return styles.in_text(items, self.style)
        md = render_for_export(self.editor.document().toPlainText(), cite)
        if used and not find_references_section(md):
            entries = styles.bibliography([s.meta for s in used], self.style)
            md = md.rstrip() + f"\n\n## {styles.HEADINGS[self.style]}\n\n" + "\n\n".join(entries) + "\n"
        doc = QTextDocument()
        docio.setup_document(doc)
        layout.copy_meta(self.editor.document(), doc)   # page setup, header/footer, properties
        doc.setMarkdown(md)
        docio.set_line_height(doc)
        return doc
