"""Write the guest scripts of shared volumes into a directory for shared_volume_outage.sh."""

import sys
from pathlib import Path

from app.services import gpu_shared_volume_guest as guest

target = Path(sys.argv[1])
target.mkdir(parents=True, exist_ok=True)
for name, text in {
    "script.sh": guest.SCRIPT,
    "prepare.sh": guest.PREPARE,
    "report.sh": guest.REPORT,
    "guard.py": guest.GUARD_SOURCE,
}.items():
    (target / name).write_text(text, encoding="utf-8")
