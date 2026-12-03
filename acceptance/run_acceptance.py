"""Isolated, selectable simulator acceptance runner with ZIP reports."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    'start_stop': ('Repeated start / stop', 'test_start_stop_three_times'),
    'gain': ('Live gain change', 'test_live_settings[gain-40.2]'),
    'fft': ('Live FFT change', 'test_live_settings[nfft-4096]'),
    'rate': ('Live sample rate change', 'test_live_settings[sample_rate-2048000.0]'),
    'frequency': ('Live frequency change', 'test_live_settings[center_mhz-1420.5]'),
    'storage': ('Live storage folder change', 'test_storage_switch_while_receiving'),
    'background': ('Background capture and restoration', 'test_background_capture_reject_restore_restart'),
    'save_failure': ('Save-failure protection', 'test_save_failure_retains_average'),
    'recovery': ('Checkpoint recovery', 'test_checkpoint_recovery_on_startup'),
    'process_crash': ('Abrupt process exit and recovery', 'test_actual_process_crash'),
}


def fingerprint(root=ROOT):
    files = sorted([*root.glob('hline/**/*.py'), *root.glob('acceptance/*.py'),
                    *root.glob('tests/*.py'), *root.glob('data/**/*'), *root.glob('assets/**/*'),
                    root/'HLineStation.py',root/'requirements.txt',root/'.github/workflows/tests.yml'])
    raw, normalized = {}, {}
    for p in files:
        if not p.is_file(): continue
        key = p.relative_to(root).as_posix()
        b = p.read_bytes()
        raw[key] = hashlib.sha256(b).hexdigest()
        if p.suffix.lower() in ('.py','.txt','.yml','.yaml','.json','.csv','.md'):
            b = b.replace(b'\r\n',b'\n').replace(b'\r',b'\n')
        normalized[key] = hashlib.sha256(b).hexdigest()
    import shutil
    git_exe = shutil.which('git')
    if not git_exe and sys.platform == 'win32':
        desktop = Path(os.environ.get('LOCALAPPDATA', '')) / 'GitHubDesktop'
        candidates = sorted(desktop.glob('app-*/resources/app/git/cmd/git.exe'), reverse=True)
        if candidates:
            git_exe = str(candidates[0])
    git = {}
    for key,cmd in [('commit',['rev-parse','HEAD']),('status',['status','--porcelain','--untracked-files=no'])]:
        try:
            git[key] = subprocess.check_output([git_exe or 'git',*cmd],cwd=root,stderr=subprocess.DEVNULL,text=True,timeout=5).strip()
        except (OSError, subprocess.SubprocessError): git[key] = None
    return {'git':git,'source_sha256':raw,'normalized_sha256':normalized}


def junit_status(path, code):
    if code != 0: return 'failed'
    try:
        cases=ET.parse(path).getroot().findall('.//testcase')
        if len(cases)!=1: return 'failed'
        return 'failed' if any(cases[0].find(k) is not None for k in ('failure','error','skipped')) else 'passed'
    except (OSError, ET.ParseError): return 'failed'


def run_suite(selected, output, timeout=90, canceled=lambda:False, notify=lambda *a:None):
    if not selected or len(set(selected))!=len(selected) or any(k not in CASES for k in selected):
        raise ValueError('Select unique known tests')
    if not 45<=timeout<=300: raise ValueError('Per-test timeout must be 45–300 seconds')
    output=Path(output).resolve(); output.mkdir(parents=True,exist_ok=True)
    run=Path(tempfile.mkdtemp(prefix='HLS_Acceptance_',dir=output))
    before=fingerprint(); results=[]
    (run/"scratch").mkdir()
    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',APPDATA=str(run/'private'),PYTHONDONTWRITEBYTECODE='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    for key in ('PYTEST_ADDOPTS','PYTEST_PLUGINS','PYTHONPATH'): env.pop(key,None)
    for key in selected:
        if canceled():
            results.append({'case':key,'status':'canceled'}); notify(key,'canceled',''); continue
        notify(key,'running',''); start=time.monotonic()
        xml=run/f'{key}.xml'; logpath=run/f'{key}.log'; code=1
        cmd=[sys.executable,'-m','pytest','-q','-ra','-p','no:cacheprovider',str(ROOT/'acceptance'/'test_workflows.py')+'::'+CASES[key][1], '--basetemp',str(run/'scratch'/key),'--junitxml',str(xml)]
        with logpath.open('wb') as log:
            try:
                code=subprocess.run(cmd,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=timeout).returncode
            except subprocess.TimeoutExpired:
                code=124; log.write(b'\nTest timed out; child terminated.\n')
            except OSError as exc:
                log.write(str(exc).encode('utf-8',errors='replace'))
        status=junit_status(xml,code)
        results.append({'case':key,'status':status,'exit_code':code,'seconds':round(time.monotonic()-start,3)})
        notify(key,status,logpath.read_text(encoding='utf-8',errors='replace')[-16000:])
    after=fingerprint(); consistent=before['normalized_sha256']==after['normalized_sha256'] and before['git']['commit']==after['git']['commit']
    code=0 if consistent and all(r['status']=='passed' for r in results) else 1
    if any(r['status']=='canceled' for r in results): code=130
    metadata={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit_code':code,'python':sys.version,'platform':sys.platform,'mode':'simulator-only','source_unchanged_during_run':consistent,'results':results,**before}
    (run/'summary.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    archive=run.with_suffix('.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(run.iterdir()):
            if p.is_file() and p.suffix in ('.json','.xml','.log'): z.write(p,p.name)
    return code, archive


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,default=Path.cwd()/'AcceptanceReports')
    ap.add_argument('--timeout',type=int,default=90,help='Per-test timeout in seconds')
    ap.add_argument('--case',choices=CASES,action='append')
    args=ap.parse_args()
    code,archive=run_suite(args.case or list(CASES),args.output,args.timeout,notify=lambda k,s,l:print(k,s,l,flush=True))
    print('Report:',archive,flush=True)
    return code

if __name__=='__main__': sys.exit(main())
