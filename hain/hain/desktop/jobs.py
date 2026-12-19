"""Background jobs: run a function on a thread, deliver the result on the GUI thread."""
from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QObject, Signal


_LIVE: set = set()


class Job(QObject):
    """Run a function on a thread; deliver the result on the GUI thread."""
    done = Signal(object, object)
    progress = Signal(str, float)

    def __init__(self, fn, *args, **kw):
        super().__init__()
        self.fn, self.args, self.kw = fn, args, kw

    def start(self):
        # keep a reference until the result has been delivered on the GUI thread
        _LIVE.add(self)
        self.done.connect(lambda *_: _LIVE.discard(self))
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        try:
            r = self.fn(*self.args, **self.kw)
            self.done.emit(r, None)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.done.emit(None, e)
