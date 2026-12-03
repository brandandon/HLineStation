"""Disposable simulator process; deliberately exits without Qt cleanup."""
import os
import sys
import time
from pathlib import Path


def main():
    root = Path(sys.argv[1]).resolve(strict=True)
    if not (root / '.hls-crash-sandbox').is_file():
        raise RuntimeError('Missing disposable test marker')
    os.environ['APPDATA'] = str(root / 'private')
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from PySide6.QtWidgets import QApplication
    from hline import config, app
    from hline.paths import user_dir
    from hline.observations import ObservationStore
    assert Path(user_dir()).resolve().is_relative_to(root)
    config.save(dict(config.DEFAULTS, source='simulator', autostart=False,
                     auto_reconnect=False, bias_tee=False,
                     observation_dir=str(root / 'obs'), integration_s=2.0))
    def forbidden(*args, **kwargs):
        raise AssertionError('Physical SDR forbidden')
    app.RtlSdrThread = forbidden
    qt = QApplication([])
    w = app.MainWindow()
    assert w.cfg['source'] == 'simulator'
    assert w.observations.root.resolve() == (root/'obs').resolve()
    w.start_rx()
    deadline = time.monotonic()+15
    while w.integ.n < 12 and time.monotonic() < deadline:
        qt.processEvents(); time.sleep(.02)
    assert w.integ.n >= 12
    w._checkpoint()
    _, meta = ObservationStore.read(w.observations.checkpoint)
    assert meta['spectrum_count'] >= 12
    print('Checkpoint validated; abrupt process exit', flush=True)
    os._exit(73)  # no closeEvent, finally blocks or atexit callbacks

if __name__ == '__main__':
    main()
