"""Local opt-in hardware test panel; owns one disposable worker process."""
import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox,
    QPushButton, QPlainTextEdit, QFileDialog, QMessageBox)
if __package__:
    from .hardware_common import GROUPS, hardware_allowed, create_run, make_report, write_json
else:
    from hardware_common import GROUPS, hardware_allowed, create_run, make_report, write_json


class HardwarePanel(QWidget):
    busy_changed = Signal(bool)
    def __init__(self):
        super().__init__(); self.process=None; self.root=None; self.pending=None
        self.buffer=b''; self.timed_out=False; self.finalized=False
        self.output=Path.home()/'Downloads'/'HLineStation_Test_Reports'
        self.driver=Path.home()/'Downloads'/'HLineStation'
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel('Guided physical RTL-SDR bench tests'))
        warning=QLabel('Disconnect the Discovery Dish/LNA and any DC-short RF load. Leave the antenna port open, or use a suitable DC-safe antenna or DC-blocked termination. Some RTL-SDR models have an always-on bias tee; software OFF does not remove that voltage. Close all SDR programs. Connect exactly one RTL-SDR. No RSP1B tests yet.')
        warning.setWordWrap(True); layout.addWidget(warning)
        self.driver_label=QLabel(str(self.driver/'drivers'/'rtlsdr.dll')); self.driver_label.setWordWrap(True); layout.addWidget(self.driver_label)
        self.pick=QPushButton('Choose trusted original application folder'); self.pick.clicked.connect(self.choose_driver); layout.addWidget(self.pick)
        self.out_label=QLabel(str(self.output)); layout.addWidget(self.out_label)
        self.pick_out=QPushButton('Choose report folder'); self.pick_out.clicked.connect(self.choose_output); layout.addWidget(self.pick_out)
        self.checks={}; self.states={}
        for key,label in GROUPS.items():
            row=QHBoxLayout(); cb=QCheckBox(label); cb.setChecked(key not in ('reconnect','cancel_retry','auto_background'))
            st=QLabel('Ready'); row.addWidget(cb,1); row.addWidget(st); layout.addLayout(row)
            self.checks[key]=cb; self.states[key]=st
        self.approve=QCheckBox('I confirm the safety conditions above and approve real RTL-SDR access.'); layout.addWidget(self.approve)
        row=QHBoxLayout(); self.go=QPushButton('Run selected hardware tests'); self.cancel=QPushButton('Cancel safely'); self.cancel.setEnabled(False)
        self.go.clicked.connect(self.start); self.cancel.clicked.connect(self.request_cancel); row.addWidget(self.go); row.addWidget(self.cancel); layout.addLayout(row)
        self.prompt=QLabel('Ready'); self.prompt.setWordWrap(True); layout.addWidget(self.prompt)
        self.ack=QPushButton('Continue after physical action'); self.ack.setEnabled(False); self.ack.clicked.connect(self.acknowledge); layout.addWidget(self.ack)
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.document().setMaximumBlockCount(1000); layout.addWidget(self.log,1)
        self.watchdog=QTimer(self); self.watchdog.setSingleShot(True); self.watchdog.timeout.connect(self.timeout)
        self.cancel_timer=QTimer(self); self.cancel_timer.setSingleShot(True); self.cancel_timer.timeout.connect(self.timeout)
    def busy(self): return self.process is not None and self.process.state()!=QProcess.ProcessState.NotRunning
    def choose_driver(self):
        path=QFileDialog.getExistingDirectory(self,'Trusted application folder',str(self.driver))
        if path: self.driver=Path(path); self.driver_label.setText(str(self.driver/'drivers'/'rtlsdr.dll'))
    def choose_output(self):
        path=QFileDialog.getExistingDirectory(self,'Report folder',str(self.output.parent))
        if path: self.output=Path(path); self.out_label.setText(path)
    def lock(self,active):
        for w in [self.go,self.pick,self.pick_out,self.approve,*self.checks.values()]: w.setEnabled(not active)
        self.cancel.setEnabled(active); self.busy_changed.emit(active)
    def start(self):
        if self.busy(): return
        if not hardware_allowed(sys.platform,os.environ,self.approve.isChecked()):
            QMessageBox.warning(self,'Hardware access refused','Local Windows and explicit safety confirmation are required. Hardware access is disabled in CI.'); return
        groups=[k for k,c in self.checks.items() if c.isChecked()]
        if not groups: QMessageBox.information(self,'Select tests','Select at least one test.'); return
        if not (self.driver/'drivers'/'rtlsdr.dll').is_file():
            QMessageBox.warning(self,'Missing driver','Choose the trusted original H-Line Station folder containing drivers/rtlsdr.dll.'); return
        if QMessageBox.question(self,'Start physical hardware testing','This opens the real RTL-SDR. Keep the same single device connected except when prompted. Test observations are isolated. Continue?')!=QMessageBox.StandardButton.Yes: return
        try: self.root=create_run(self.output)
        except OSError as exc: QMessageBox.critical(self,'Report folder',str(exc)); return
        self.buffer=b''; self.pending=None; self.timed_out=False; self.finalized=False; self.log.clear()
        for k,st in self.states.items(): st.setText('Queued' if k in groups else 'Not selected')
        self.process=QProcess(self); self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env=QProcessEnvironment.systemEnvironment(); env.insert('APPDATA',str(self.root/'private')); env.insert('PYTHONDONTWRITEBYTECODE','1')
        env.remove('PYTHONPATH'); self.process.setProcessEnvironment(env)
        worker=Path(__file__).with_name('hardware_worker.py'); self.process.setWorkingDirectory(str(worker.parent.parent))
        args=['-u',str(worker),'--root',str(self.root),'--driver-root',str(self.driver),'--operator-approved']
        for key in groups: args+=['--case',key]
        self.process.readyReadStandardOutput.connect(self.read_output); self.process.finished.connect(self.finish)
        self.process.errorOccurred.connect(self.process_error)
        self.lock(True); self.prompt.setText('Starting isolated RTL-SDR worker…'); self.watchdog.start(12*60*1000)
        self.process.start(sys.executable,args)
    def read_output(self):
        data=bytes(self.process.readAllStandardOutput())
        if not data: return
        with (self.root/'worker.log').open('ab') as f: f.write(data)
        self.buffer+=data
        while b'\n' in self.buffer:
            line,self.buffer=self.buffer.split(b'\n',1); text=line.decode('utf-8',errors='replace').strip()
            if text.startswith('HLS_EVENT '):
                try: self.handle_worker_event(json.loads(text[10:]))
                except (ValueError,KeyError): self.log.appendPlainText(text)
            else: self.log.appendPlainText(text)
    def handle_worker_event(self,e):
        kind=e['kind']
        if kind=='case':
            self.states[e['key']].setText(e['status'].title()); self.log.appendPlainText(GROUPS[e['key']]+': '+e['status'])
            if e['status']!='running': self.ack.setEnabled(False); self.pending=None
        elif kind=='prompt':
            self.prompt.setText(e['text']); self.pending=e['key'] if e.get('acknowledge') else None; self.ack.setEnabled(bool(self.pending)); self.log.appendPlainText(e['text'])
        elif kind=='log': self.log.appendPlainText(e['text'])
    def acknowledge(self):
        if self.pending and self.root:
            (self.root/f'ack_{self.pending}').touch(); self.pending=None; self.ack.setEnabled(False)
    def request_cancel(self):
        if self.busy():
            (self.root/'cancel').touch(); self.cancel.setEnabled(False); self.ack.setEnabled(False)
            self.prompt.setText('Cancel requested; stopping acquisition safely.'); self.cancel_timer.start(20000)
    def timeout(self):
        if self.busy():
            self.timed_out=True; self.process.kill(); self.log.appendPlainText('Worker exceeded timeout; only the isolated worker was terminated.')
    def process_error(self,error):
        if error==QProcess.ProcessError.FailedToStart: self.finish(1,QProcess.ExitStatus.CrashExit)
    def finish(self,code,status):
        if self.finalized: return
        self.finalized=True; self.read_output(); self.watchdog.stop(); self.cancel_timer.stop(); self.ack.setEnabled(False); self.pending=None
        summary=None
        try: summary=json.loads((self.root/'summary.json').read_text(encoding='utf-8'))
        except (OSError,ValueError): pass
        ok=bool(code==0 and status==QProcess.ExitStatus.NormalExit and summary and summary.get('exit_code')==0 and summary.get('cleanup_ok') and not self.timed_out)
        canceled=bool(code==130 and summary and summary.get('exit_code')==130 and summary.get('cleanup_ok') and not self.timed_out)
        outcome='Passed' if ok else 'Canceled' if canceled else 'Failed / incomplete'
        try:
            write_json(self.root/'parent_status.json',dict(outcome=outcome,exit_code=code,timed_out=self.timed_out,worker_summary_present=summary is not None))
            archive=make_report(self.root); self.prompt.setText(f'{outcome} — {archive}'); self.log.appendPlainText(str(archive))
        except Exception as exc: self.prompt.setText(f'{outcome}; report error: {exc}. Raw logs retained at {self.root}')
        if summary:
            for r in summary.get('results',[]): self.states[r['case']].setText(r['status'].replace('_',' ').title())
        for st in self.states.values():
            if st.text() in ('Queued','Running'): st.setText('Incomplete')
        self.approve.setChecked(False); self.lock(False)
