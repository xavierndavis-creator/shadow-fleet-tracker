import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_no_flag_has_vanished_without_a_withdrawal_record():
    if not (ROOT / ".git").exists():
        return
    r = subprocess.run([sys.executable, "scripts/check_flags.py"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
