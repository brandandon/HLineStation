"""Qt drift-scan reviewer for durable NPZ observations."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
    QLabel, QMessageBox, QPushButton, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget)

from . import drift_review as review


class DriftDialog(QDialog):
    def __init__(self, root, parent=None):
        super().__init__(parent)
        self.root = root
        self.setWindowTitle("H-Line Station – Drift scan review")
        self.resize(1000, 720)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.groups = QComboBox()
        self.groups.setMinimumWidth(360)
        self.refresh_button = QPushButton("Refresh saved observations")
        self.filter = QCheckBox("Plot Good observations only")
        self.export = QPushButton("Export quality CSV")
        controls.addWidget(self.groups,1)
        controls.addWidget(self.refresh_button)
        controls.addWidget(self.filter)
        controls.addWidget(self.export)
        layout.addLayout(controls)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs,1)
        self.heat = pg.PlotWidget()
        self.heat.setLabel("bottom","Receiver-frame velocity",units="km/s")
        self.heat.setLabel("left","Observation row (UTC labels)")
        self.heat.invertY(True)
        self.image = pg.ImageItem(axisOrder="row-major")
        self.image.setLookupTable(pg.colormap.get("viridis").getLookupTable(nPts=256))
        self.heat.addItem(self.image)
        heat_tab = QWidget()
        hl = QVBoxLayout(heat_tab)
        self.scale = QLabel("Corrected relative power (%); blank rows are excluded or unassessed.")
        hl.addWidget(self.scale)
        hl.addWidget(self.heat,1)
        self.tabs.addTab(heat_tab,"Spectrum heatmap")
        history = QWidget()
        h = QVBoxLayout(history)
        self.plots = []
        for label,units in [("Peak relative excess","%"),("Peak receiver-frame velocity","km/s"),
                            ("Integrated relative excess","%·km/s")]:
            plot = pg.PlotWidget()
            plot.setLabel("left",label,units=units)
            plot.setLabel("bottom","Observation row (UTC labels)")
            plot.showGrid(x=True,y=True,alpha=.2)
            self.plots.append(plot)
            h.addWidget(plot)
        self.tabs.addTab(history,"History")
        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels(["Saved UTC","Quality","Exposure s","Narrow features",
            "Noise % (before removal)","Peak %","Peak km/s (receiver)","Flags"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tabs.addTab(self.table,"Observations")
        self.refresh_button.clicked.connect(self.refresh)
        self.groups.currentIndexChanged.connect(self.select_group)
        self.filter.toggled.connect(self.render)
        self.export.clicked.connect(self.save_csv)
        self.records = []
        self.rows = []
        self.errors = []
        self.refresh()

    def refresh(self):
        self.records,self.errors = review.groups(self.root)
        self.groups.blockSignals(True)
        self.groups.clear()
        for records in self.records:
            m = records[-1][2]
            label = f"{m['saved_utc'][:16].replace('T',' ')} UTC | {m['settings']['center_mhz']:.5f} MHz | {len(records)} files"
            if m["synthetic"]:
                label += " (SIMULATED)"
            self.groups.addItem(label)
        self.groups.blockSignals(False)
        self.select_group(self.groups.currentIndex())

    def select_group(self,index):
        if 0 <= index < len(self.records):
            self.grid,self.rows = review.review_group(self.root,self.records[index])
        else:
            self.grid,self.rows = np.linspace(-120,120,241),[]
        self.render()

    def render(self,*_):
        good_only = self.filter.isChecked()
        n = len(self.rows)
        self.export.setEnabled(bool(n))
        counts = {k:sum(r["quality"]["classification"]==k for r in self.rows) for k in
                  ("good","suspect","contaminated","unassessed")}
        self.status.setText(f"Last {review.MAX_FILES} completed files searched. Selected group: {n} | "
                            +" | ".join(f"{k.title()}: {v}" for k,v in counts.items())
                            +f" | Unreadable files: {len(self.errors)}. "
                            "Advisory screening, not proof of RFI or H I. Receiver-frame velocities; no absolute temperature calibration.")
        self.status.setToolTip("\n".join(self.errors))
        image = np.full((max(1,n),len(self.grid)),np.nan)
        x = np.arange(1,n+1)
        for i,r in enumerate(self.rows):
            if review.include(r,good_only):
                image[i]=r["values"]
        finite = image[np.isfinite(image)]
        lo,hi = (float(np.percentile(finite,2)),float(np.percentile(finite,98))) if finite.size else (-1.,1.)
        if hi <= lo:
            hi=lo+1.
        self.image.setImage(image,autoLevels=False,levels=(lo,hi))
        self.image.setRect(QRectF(-120.5,.5,241,max(1,n)))
        self.heat.setXRange(-120,120,padding=0)
        self.heat.setYRange(.5,max(1,n)+.5,padding=0)
        ticks=[(i+1,self.rows[i]["saved_utc"][:16].replace("T"," ")) for i in range(0,n,max(1,n//8))]
        self.heat.getAxis("left").setTicks([ticks])
        self.scale.setText(f"Relative power color range: {lo:.2f}% to {hi:.2f}%. Blank rows = excluded/unassessed; rows are ordered, not uniform elapsed time.")
        for plot,key in zip(self.plots,("peak_relative_pct","peak_topocentric_kms","integrated_relative_pct_kms")):
            plot.clear()
            y=np.array([r["quality"].get(key) if review.include(r,good_only) and r["quality"].get(key) is not None else np.nan for r in self.rows],float)
            plot.plot(x,y,pen=pg.mkPen("#63b6ff",width=2),symbol="o",symbolSize=5,connect="finite")
            plot.getAxis("bottom").setTicks([ticks])
            for i,r in enumerate(self.rows):
                if np.isfinite(y[i]) and r["quality"]["classification"] in ("suspect","contaminated"):
                    color="#f5bd53" if r["quality"]["classification"]=="suspect" else "#ef6565"
                    plot.plot([x[i]],[y[i]],pen=None,symbol="o",symbolBrush=color,symbolSize=9)
        self.table.setRowCount(n)
        colors={"good":"#71d69a","suspect":"#f5bd53","contaminated":"#ef6565","unassessed":"#9ba7b5"}
        def fmt(x):
            return "—" if x is None else f"{x:.3f}" if isinstance(x,float) else str(x)
        for i,r in enumerate(self.rows):
            q=r["quality"]
            vals=[r["saved_utc"][:19],q["classification"].title(),r["exposure_s"],
                  q.get("narrow_features"),q.get("uncleaned_noise_pct"),q.get("peak_relative_pct"),
                  q.get("peak_topocentric_kms"),"; ".join(q["flags"])]
            for j,val in enumerate(vals):
                item=QTableWidgetItem(fmt(val))
                if j==1:
                    item.setForeground(QColor(colors[q["classification"]]))
                self.table.setItem(i,j,item)
        self.table.resizeColumnsToContents()

    def save_csv(self):
        path,_=QFileDialog.getSaveFileName(self,"Export quality and history summary","drift_quality.csv","CSV (*.csv)")
        if path:
            try:
                review.export_csv(path,self.rows,self.filter.isChecked())
            except OSError as exc:
                QMessageBox.warning(self,"Export failed",str(exc))
