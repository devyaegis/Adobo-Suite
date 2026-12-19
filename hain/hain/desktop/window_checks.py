"""Research side of the main window: citation/quote checks, the review list, linked PDFs and Gisa (AI) answers."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QFileDialog, QMessageBox

from .. import llm
from ..review import run_review
from .editor import Anchor
from .jobs import Job
from .research import blank_out
from .word_common import APP, doc_words


class _Empty:
    cites, entries, refdocs, warnings = [], [], {}, []
    plagiarism_ran = False
    score = 0
    empty = True

    def counts(self):
        return {"error": 0, "warning": 0, "info": 0}


class WindowChecksMixin:
    """Checks, sources and AI commands (mixed into MainWindow)."""

    # ================================================================ review
    def _changed(self):
        self._words()
        if self.editor.document().toPlainText().strip():
            self.auto_timer.start()

    def _words(self):
        n = doc_words(self.editor.document())
        self.words.setText(f"{n:,} words")

    def _review_args(self):
        return dict(pdfs=self.project.existing_pdfs(), links=dict(self.project.links), sources=list(self.sources))

    def _review_text(self) -> str:
        t = self.editor.document().toPlainText()
        return blank_out(t) if self.md_mode else t

    def full_check(self):
        text = self.editor.document().toPlainText()
        if not text.strip() or self.full_running:
            return
        self.full_running = True
        self.auto_timer.stop()
        rev = self.editor.document().revision()
        store = None
        if self.review_panel.c_lib.isChecked():
            from ..app import store as web_store  # the same library the web app uses (~/.hain)
            store = web_store
        args = self._review_args()
        job = Job(run_review, self._review_text(), args["pdfs"], args["links"], plagiarism=True,
                  check_web=self.review_panel.c_web.isChecked(), check_library=store is not None, store=store,
                  sources=args["sources"])
        job.kw["progress"] = lambda m, f: job.progress.emit(m, f)
        job.progress.connect(self.review_panel.set_busy)
        job.done.connect(lambda r, err: self._full_done(r, err, rev, text))
        self.review_panel.set_busy("Checking…", 0)
        job.start()

    def _full_done(self, res, err, rev, text):
        self.full_running = False
        self.review_panel.set_busy(None)
        if err:
            QMessageBox.warning(self, APP, f"The check failed:\n{err}")
            return
        if self.editor.document().toPlainText() != text:
            self.full_check()  # document changed while checking: run again on the new text
            return
        self._set_result(res, full=True)

    def quick_check(self):
        """Citations/quotes/pages only (fast); keeps the last copied-text results."""
        if self.full_running:
            self.auto_timer.start()
            return
        text = self.editor.document().toPlainText()
        args = self._review_args()
        job = Job(run_review, self._review_text(), args["pdfs"], args["links"], plagiarism=False,
                  sources=args["sources"])
        self.auto_job = job

        def done(res, err):
            if job is not self.auto_job or err or self.editor.document().toPlainText() != text:
                return
            self._set_result(res, full=False)
        job.done.connect(done)
        job.start()

    def _set_result(self, res, full=True):
        self.result = res if res is not None else None
        ed = self.editor
        if res is None:
            self._cite_anchors, self._issue_anchors, self._match_anchors, self._plag_issue_anchors = [], [], [], []
            self.plag_score = None   # don't carry the last document's copied-text score over
        else:
            self._cite_anchors = []
            seen = set()
            for c in res.cites:
                if (c.start, c.end) in seen and not res.target_for(c):
                    continue
                seen.add((c.start, c.end))
                self._cite_anchors.append(ed.make_anchor(c.start, c.end, "cite",
                                                         {"cite": c, "target": res.target_for(c)}))
            self._issue_anchors = [ed.make_anchor(i.start, i.end, "issue", i) for i in res.issues
                                   if i.category != "plagiarism"]
            if full:
                self._match_anchors = [ed.make_anchor(m.start, m.end, "match", m) for m in res.matches]
                self._plag_issue_anchors = [ed.make_anchor(i.start, i.end, "issue", i) for i in res.issues
                                            if i.category == "plagiarism"]
                self.plag_score = res.score
            else:
                res.plagiarism_ran = bool(self._match_anchors) or self.plag_score is not None
                res.score = self.plag_score or 0.0
                res.issues = [a.obj for a in self._issue_anchors] + [a.obj for a in self._plag_issue_anchors]
        ed.set_anchors(self._match_anchors + self._cite_anchors + self._issue_anchors + self._plag_issue_anchors)
        issues = self._issue_anchors + self._plag_issue_anchors
        order = {"error": 0, "warning": 1, "info": 2}
        issues.sort(key=lambda a: (order[a.obj.severity], a.start))
        if res is not None:
            self.review_panel.set_result(res, issues, lambda a: a.cursor.selectedText().replace(" ", " "))
        else:
            self.review_panel.set_result(_Empty(), [], lambda a: "")
        self.sources_panel.style = self.style
        self.sources_panel.set_data(self.sources, res, self.notes_dirs())

    def _issue_clicked(self, a):
        if not isinstance(a, Anchor) or not a.alive:
            return
        self.editor.focus_anchor(a)
        i = a.obj
        if i.target:
            self.source.show_target(i.target, i.target.title)
            self.right.setCurrentIndex(0)
            self.reveal_right()
        elif i.entry is not None and self.result and self.result.pdf_for(i.entry):
            self.source.show_pdf(self.result.pdf_for(i.entry), i.entry.label)
            self.right.setCurrentIndex(0)
            self.reveal_right()
        self.editor.setFocus()

    def _cite_entered(self, a):
        t = a.obj.get("target")
        c = a.obj["cite"]
        if t:
            self.source.show_target(t, f"{c.entry.label}" if c.entry else t.title)
            if self.split.sizes()[self.split.indexOf(self.right)] > 0:   # moving the cursor doesn't unfold the pane
                self.right.setCurrentIndex(0)
            self.statusBar().showMessage(f"{c.text} → {t.title}, {t.describe()}", 6000)
        elif c.entry is None:
            self.statusBar().showMessage(f"{c.text}: not in your reference list", 6000)
        else:
            self.statusBar().showMessage(f"{c.text}: no PDF linked. Add or link one in the Sources tab.", 6000)

    def _step_issue(self, d):
        items = [self.review_panel.list.item(i) for i in range(self.review_panel.list.count())]
        anchors = [it.data(Qt.UserRole) for it in items if isinstance(it.data(Qt.UserRole), Anchor)]
        if not anchors:
            return
        pos = self.editor.textCursor().position()
        ordered = sorted(anchors, key=lambda a: a.start)
        if d > 0:
            nxt = next((a for a in ordered if a.start > pos), ordered[0])
        else:
            nxt = next((a for a in reversed(ordered) if a.start < pos), ordered[-1])
        self.review_panel.list.setCurrentRow(anchors.index(nxt))
        self._issue_clicked(nxt)

    def _toggle_marks(self, on):
        self.editor.show_marks = on
        self.editor.refresh_marks()

    # ================================================================ references
    def add_pdfs(self):
        start = os.path.dirname(self.path) if self.path else self.settings.value("last_dir", os.path.expanduser("~"))
        paths, _ = QFileDialog.getOpenFileNames(self, "Add reference PDFs", start, "PDF (*.pdf)")
        self._add_pdf_paths(paths)

    def add_folder(self):
        start = os.path.dirname(self.path) if self.path else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, "Add every PDF in a folder", start)
        if d:
            self._add_pdf_paths([os.path.join(r, f) for r, _, fs in os.walk(d) for f in fs if f.lower().endswith(".pdf")])

    def _add_pdf_paths(self, paths):
        added = sum(1 for p in paths if self.project.add_pdf(p))
        if added:
            self.project.save()
            self.statusBar().showMessage(f"Added {added} PDF(s). Re-checking…", 4000)
            self.left.setCurrentWidget(self.sources_panel)
            self.reload_sources(self.full_check)

    def link_entry(self, entry):
        start = os.path.dirname(self.project.pdfs[0]) if self.project.pdfs else (
            os.path.dirname(self.path) if self.path else os.path.expanduser("~"))
        path, _ = QFileDialog.getOpenFileName(self, f"PDF for {entry.label}", start, "PDF (*.pdf)")
        if path:
            path = os.path.normpath(os.path.abspath(path))
            self.project.add_pdf(path)
            self.project.links = {k: v for k, v in self.project.links.items() if v != path}
            self.project.links[entry.key] = path
            self.project.save()
            self.quick_check()

    def unlink_entry(self, entry):
        self.project.links[entry.key] = ""
        self.project.save()
        self.quick_check()

    # ================================================================ assistant
    def _load_models(self):
        job = Job(llm.models)
        job.done.connect(lambda names, err: self.assistant.set_models(names or [], llm.DEFAULT_MODEL))
        job.start()

    def _run_ai(self, title, fn, *args):
        self.right.setCurrentWidget(self.assistant)
        self.reveal_right()
        self.assistant.show_busy(title)
        job = Job(fn, *args, model=self.assistant.model.currentText() or llm.DEFAULT_MODEL)
        if fn is llm.ask_source:                 # streams: show the answer growing instead of a silent minute
            job.kw["progress"] = lambda n: job.progress.emit(f"Gisa is answering… {n} tokens", 0.0)
            job.progress.connect(lambda msg, _f: self.statusBar().showMessage(msg))
            job.done.connect(lambda *_: self.statusBar().clearMessage())
        job.done.connect(lambda out, err: self.assistant.show_text(
            f"**{title}**\n\n" + (out if not err else f"Gisa couldn't answer. {llm.describe_error(err)}")))
        job.start()

    def _selection_or_paragraph(self) -> str:
        c = self.editor.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.BlockUnderCursor)
        return c.selectedText().replace(" ", "\n").strip()

    def ai_critique(self):
        text = self._selection_or_paragraph()
        if text:
            self._run_ai("Critique", llm.critique, text)

    def ai_ask(self, q):
        if self.assistant.scope.currentIndex() == 1:
            if not self.source.current:
                self.assistant.show_text("Open a source first: click a citation, or double-click a source.")
                return
            from ..refindex import get_refdoc
            rd = get_refdoc(self.source.current)
            s = next((x for x in self.sources if x.pdf and os.path.normcase(x.pdf) ==
                      os.path.normcase(self.source.current)), None)
            note = ""
            if s is not None and s.note:
                try:
                    with open(s.note, encoding="utf-8") as f:
                        note = f.read()
                except OSError:
                    pass
            title = s.label if s else rd.name
            self._run_ai(f"{q} ({title})", llm.ask_source, q, rd.top_passages(q, 6), title, note=note)
            return
        text = self._selection_or_paragraph()
        self._run_ai(q, lambda q, t, model: llm.chat(f"{q}\n\nTEXT:\n{t}", llm.WRITER, model), q, text)

    def ai_support(self):
        """Does the cited passage support the sentence that cites it?"""
        from ..citations import sentence_around
        res = self.result
        pos = self.editor.textCursor().position()
        a = next((x for x in self.editor.anchors_at(pos) if x.kind == "cite" and x.obj.get("target")), None)
        if a is None:
            # nearest cite before the cursor in the same paragraph
            cands = [x for x in self._cite_anchors if x.obj.get("target") and x.start <= pos + 200]
            a = min(cands, key=lambda x: abs(x.start - pos), default=None)
        if a is None or res is None:
            QMessageBox.information(self, APP, "Put the cursor on a citation whose PDF is linked, then try again.")
            return
        t = a.obj["target"]
        text = self.editor.document().toPlainText()
        s, e = sentence_around(text, a.start, a.end)
        claim = text[s:e]
        from ..refindex import get_refdoc
        rd = get_refdoc(t.pdf)
        idx = rd.text.find(t.snippet) if t.snippet else -1
        passage = rd.passage_around(idx, idx + len(t.snippet)) if idx >= 0 else rd.text[rd.page_starts[t.page]:][:1500]
        self._run_ai(f"Does {t.title}, {t.describe()} support this?", llm.check_support, claim, passage,
                     f"{t.title}, {t.describe()}")
