import os
from pathlib import Path
import pytest

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from hline.drift_dialog import DriftDialog
from test_patch10 import observation
from hline import astro


def test_drift_dialog_empty_and_populated(tmp_path, monkeypatch):
    qt=QApplication.instance() or QApplication([])
    dlg=DriftDialog(tmp_path)
    assert not dlg.export.isEnabled()
    dlg.close()
    store,cfg,integ,raw,bg=observation(tmp_path,monkeypatch)
    path=store.save(cfg,integ,{},"timed_observation",astro.utc_now().isoformat())
    original=path.read_bytes()
    dlg=DriftDialog(store.root)
    assert dlg.export.isEnabled()
    assert len(dlg.rows)==1 and dlg.rows[0]["quality"]["classification"]=="good"
    dlg.filter.setChecked(True)
    dlg.refresh()
    assert dlg.table.rowCount()==1
    dlg.close()
    qt.processEvents()
    assert path.read_bytes()==original
