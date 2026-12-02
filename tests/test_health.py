import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import health  # noqa: E402


def test_age_hours_handles_dates_and_timestamps():
    now = dt.datetime(2026, 12, 3, 12, tzinfo=dt.timezone.utc)
    assert health.age_hours("2026-12-03T06:00:00Z", now) == 6
    assert health.age_hours("2026-12-02", now) == 36
    assert health.age_hours(None, now) is None
