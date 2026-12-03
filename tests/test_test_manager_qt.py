import os
import sys
from pathlib import Path
import pytest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication


def test_manager_selection_and_cancel(tmp_path,monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'acceptance'))
    from test_manager import Manager, Worker
    qt=QApplication.instance() or QApplication([])
    w=Manager(); w.output=tmp_path
    assert len(w.checks)==10
    w.select(False); assert not any(c.isChecked() for c in w.checks.values())
    w.checks['gain'].setChecked(True)
    monkeypatch.setattr(Worker,'start',lambda self:None)
    w.start(); assert w.worker.selected==['gain']
    w.cancel(); assert w.worker.cancel.is_set()
    w.unlock(); assert w.go.isEnabled()
    w.close(); qt.processEvents()
