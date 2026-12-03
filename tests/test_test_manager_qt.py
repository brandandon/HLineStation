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


def test_hardware_tab_defaults_and_approval_gate(tmp_path,monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'acceptance'))
    from test_manager import Manager
    from PySide6.QtWidgets import QMessageBox
    qt=QApplication.instance() or QApplication([])
    w=Manager(); h=w.hardware; h.output=tmp_path
    assert w.tabs.count()==2
    assert not h.approve.isChecked()
    assert not h.checks['reconnect'].isChecked()
    assert not h.checks['cancel_retry'].isChecked()
    messages=[]
    monkeypatch.setattr(QMessageBox,'warning',lambda *args:messages.append(args))
    h.start(); assert messages and h.process is None
    h.lock(True); assert not w.tabs.isTabEnabled(0)
    h.lock(False); assert w.tabs.isTabEnabled(0)
    h.event({'kind':'prompt','key':'replug_cancel','text':'Test prompt','acknowledge':True})
    assert h.ack.isEnabled()
    w.close(); qt.processEvents()
