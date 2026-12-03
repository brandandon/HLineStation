"""Development-only graphical simulator Test Manager. No SDR access."""
import sys
import threading
from pathlib import Path
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QApplication,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QCheckBox,
                               QPushButton,QProgressBar,QPlainTextEdit,QFileDialog,QMessageBox,QTabWidget)
if __package__:
    from .run_acceptance import CASES, run_suite
    from .hardware_panel import HardwarePanel
else:
    from run_acceptance import CASES, run_suite
    from hardware_panel import HardwarePanel

class Worker(QThread):
    event = Signal(str,str,str)
    completed = Signal(int,str)
    def __init__(self, selected, output):
        super().__init__(); self.selected=selected; self.output=output; self.cancel=threading.Event()
    def run(self):
        try:
            code,archive=run_suite(self.selected,self.output,canceled=self.cancel.is_set,notify=self.event.emit)
            self.completed.emit(code,str(archive))
        except Exception as exc:
            self.completed.emit(1,f'Could not complete report: {exc}')

class Manager(QWidget):
    def __init__(self):
        super().__init__(); self.setWindowTitle('H-Line Station — Test Manager'); self.resize(730,750)
        self.worker=None; self.output=Path.home()/'Downloads'/'HLineStation_Test_Reports'
        outer=QVBoxLayout(self); self.tabs=QTabWidget(); outer.addWidget(self.tabs)
        simulator=QWidget(); self.tabs.addTab(simulator,"Simulator Tests")
        layout=QVBoxLayout(simulator)
        title=QLabel('Simulator acceptance tests'); title.setStyleSheet('font-size: 22px; font-weight: bold'); layout.addWidget(title)
        layout.addWidget(QLabel('Isolated settings and observations • No physical SDR access'))
        self.path=QLabel(str(self.output)); layout.addWidget(self.path)
        self.choose=QPushButton('Choose report folder'); self.choose.clicked.connect(self.choose_folder); layout.addWidget(self.choose)
        self.checks={}; self.states={}
        for key,(label,_) in CASES.items():
            row=QHBoxLayout(); check=QCheckBox(label); check.setChecked(True); row.addWidget(check,1)
            state=QLabel('Ready'); row.addWidget(state); layout.addLayout(row); self.checks[key]=check; self.states[key]=state
        row=QHBoxLayout(); self.all=QPushButton('Select all'); self.none=QPushButton('Clear selection')
        self.all.clicked.connect(lambda:self.select(True)); self.none.clicked.connect(lambda:self.select(False)); row.addWidget(self.all); row.addWidget(self.none); layout.addLayout(row)
        row=QHBoxLayout(); self.go=QPushButton('Run selected tests'); self.stop=QPushButton('Cancel after current test'); self.stop.setEnabled(False)
        self.go.clicked.connect(self.start); self.stop.clicked.connect(self.cancel); row.addWidget(self.go); row.addWidget(self.stop); layout.addLayout(row)
        self.progress=QProgressBar(); self.progress.setValue(0); layout.addWidget(self.progress)
        self.status=QLabel('Ready'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.document().setMaximumBlockCount(1500); layout.addWidget(self.log,1)
        self.hardware=HardwarePanel(); self.tabs.addTab(self.hardware,"Hardware Tests")
        self.hardware.busy_changed.connect(lambda active:self.tabs.setTabEnabled(0,not active))
    def select(self,v):
        for c in self.checks.values(): c.setChecked(v)
    def choose_folder(self):
        p=QFileDialog.getExistingDirectory(self,'Select report folder',str(self.output.parent))
        if p: self.output=Path(p); self.path.setText(p)
    def start(self):
        if self.hardware.busy() or (self.worker and self.worker.isRunning()): return
        selected=[k for k,c in self.checks.items() if c.isChecked()]
        if not selected: QMessageBox.information(self,'Select tests','Select at least one test.'); return
        self.progress.setRange(0,len(selected)); self.progress.setValue(0); self.log.clear()
        for k,s in self.states.items(): s.setText('Queued' if k in selected else 'Not selected')
        self.worker=Worker(selected,self.output); self.worker.event.connect(self.update_case); self.worker.completed.connect(self.done); self.worker.finished.connect(self.unlock)
        for b in [self.go,self.choose,self.all,self.none,*self.checks.values()]: b.setEnabled(False)
        self.tabs.setTabEnabled(1,False); self.stop.setEnabled(True); self.status.setText('Running isolated simulator tests'); self.worker.start()
    def cancel(self):
        if self.worker: self.worker.cancel.set(); self.stop.setEnabled(False); self.status.setText('Cancellation requested. Current test finishes or times out; report will be saved.')
    def update_case(self,key,state,log):
        self.states[key].setText(state.title()); self.states[key].setStyleSheet({'passed':'color: #198754','failed':'color: #dc3545'}.get(state,''))
        self.log.appendPlainText(f'{CASES[key][0]}: {state}\n{log}')
        if state in ('passed','failed'): self.progress.setValue(self.progress.value()+1)
        self.progress.setFormat('%v / %m executed')
    def done(self,code,report):
        self.status.setText(('Passed' if code==0 else 'Canceled' if code==130 else 'Failed')+' — '+report)
        self.log.appendPlainText(report)
    def unlock(self):
        for b in [self.go,self.choose,self.all,self.none,*self.checks.values()]: b.setEnabled(True)
        self.stop.setEnabled(False); self.tabs.setTabEnabled(1,True)
    def closeEvent(self,event):
        if self.hardware.busy():
            self.hardware.request_cancel(); event.ignore()
        elif self.worker and self.worker.isRunning():
            self.cancel(); event.ignore()
        else: event.accept()

if __name__=='__main__':
    app=QApplication(sys.argv); window=Manager(); window.show(); sys.exit(app.exec())
