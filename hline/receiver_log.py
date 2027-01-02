"""Best-effort UTC lifecycle log, separate from immutable scientific records."""
from datetime import datetime, timezone
import json
import threading
from pathlib import Path

_lock = threading.Lock()


def record(path, event, **fields):
    if not path:
        return
    try:
        row = dict(utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                   event=event, **fields)
        line = json.dumps(row, allow_nan=False, default=str) + "\n"
        with _lock:
            dest = Path(path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("a", encoding="utf-8") as f:
                f.write(line)
    except (OSError, TypeError, ValueError):
        # Diagnostics must not prevent acquisition or observation saving.
        pass
