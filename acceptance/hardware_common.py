"""Hardware acceptance control/report helpers. No device access here."""
import json
import os
from pathlib import Path
import tempfile
import zipfile

GROUPS = {
    'acquisition': 'Detection, sustained acquisition and repeated start/stop',
    'settings': 'Live gain, FFT, sample rate and frequency changes',
    'calibration': 'Background compatibility and baseline safety',
    'reconnect': 'Guided USB interruption and automatic reconnect',
    'cancel_retry': 'Guided cancellation of automatic reconnect',
    'auto_background': 'Patch 08: automatic background, cancellation and pointing boundary',
}


def hardware_allowed(platform, env, approved):
    return platform == 'win32' and approved and not any(
        env.get(k, '').lower() not in ('', '0', 'false', 'no')
        for k in ('CI', 'GITHUB_ACTIONS'))


def validate_groups(groups):
    if not groups or len(groups) != len(set(groups)) or any(k not in GROUPS for k in groups):
        raise ValueError('Select unique known hardware tests')
    return list(groups)


def create_run(output):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='HLS_Hardware_', dir=output))
    (root / '.hardware-sandbox').write_text('HLS hardware acceptance v1', encoding='utf-8')
    return root


def validate_run(root):
    root = Path(root).resolve()
    if not root.name.startswith('HLS_Hardware_') or (root / '.hardware-sandbox').read_text(encoding='utf-8') != 'HLS hardware acceptance v1':
        raise ValueError('Not an isolated hardware acceptance directory')
    return root


def write_json(path, value):
    path = Path(path)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False), encoding='utf-8')
    os.replace(tmp, path)


def make_report(root):
    root = validate_run(root)
    archive = root.with_suffix('.zip')
    # Include only generated diagnostics and isolated spectra, never settings,
    # driver binaries, control files or the operator's original user data.
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED) as z:
        for name in ('summary.json', 'worker.log', 'parent_status.json'):
            p = root / name
            if p.is_file(): z.write(p, name)
        for base in (root / 'observations', root / 'private' / 'HLineStation' / 'calibrations'):
            if base.is_dir():
                for p in sorted(base.glob('*.npz')):
                    if p.is_file() and not p.is_symlink(): z.write(p, p.relative_to(root).as_posix())
    return archive
