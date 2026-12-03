"""Run software-only acceptance tests in a bounded child process; export diagnostics."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[1]

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,default=Path.cwd()/'AcceptanceReports')
    ap.add_argument('--timeout',type=int,default=240)
    args=ap.parse_args()
    if not 30<=args.timeout<=900: ap.error('timeout must be between 30 and 900 seconds')
    out=args.output.resolve(); out.mkdir(parents=True,exist_ok=True)
    run=Path(tempfile.mkdtemp(prefix='HLS_Acceptance_',dir=out))
    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',APPDATA=str(run/'private'),PYTHONDONTWRITEBYTECODE='1')
    env.pop('PYTEST_ADDOPTS',None); env['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1'
    cmd=[sys.executable,'-m','pytest','-q','-ra','-p','no:cacheprovider',str(ROOT/'acceptance'/'test_workflows.py'), '--basetemp',str(run/'scratch'),'--junitxml',str(run/'results.xml')]
    print('Software-only test run:',run,flush=True)
    code=1
    with (run/'test.log').open('wb') as log:
        try:
            code=subprocess.run(cmd,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=args.timeout).returncode
        except subprocess.TimeoutExpired:
            log.write(b'\nAcceptance test timeout; child stopped.\n'); code=124
        except KeyboardInterrupt:
            log.write(b'\nOperator canceled.\n'); code=130
        except OSError as exc:
            log.write(str(exc).encode()); code=1
    metadata={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit_code':code,'python':sys.version,'platform':sys.platform,'mode':'simulator-only','source_sha256':{str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'hline').glob('*.py'))}}
    (run/'summary.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    archive=run.with_suffix('.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED) as z:
        for name in ('test.log','results.xml','summary.json'):
            p=run/name
            if p.is_file(): z.write(p,name)
    print((run/'test.log').read_text(encoding='utf-8',errors='replace'))
    print('Report:',archive)
    return code

if __name__=='__main__': sys.exit(main())
