"""Shared helpers: IST timezone conversion + attendance auto-close."""
from datetime import datetime, timezone, timedelta

IST_OFFSET = timedelta(hours=5, minutes=30)
IST = timezone(IST_OFFSET)


def to_ist(dt) -> datetime | None:
    """Convert a naive-UTC datetime (as stored in DB) to IST-aware datetime."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist():
    return now_ist().date()


def ist_format(dt, fmt: str = "%d %b %Y %I:%M %p") -> str:
    """Jinja2 filter: convert UTC datetime to IST string."""
    if dt is None:
        return "—"
    return to_ist(dt).strftime(fmt)


def auto_close_sessions(db, max_minutes: int = 60) -> int:
    """Auto-close open attendance sessions older than max_minutes. Returns closed count."""
    from models import Attendance
    cutoff = datetime.utcnow() - timedelta(minutes=max_minutes)
    stale = db.query(Attendance).filter(
        Attendance.check_out.is_(None),
        Attendance.check_in <= cutoff,
    ).all()
    for att in stale:
        att.check_out = att.check_in + timedelta(minutes=max_minutes)
    if stale:
        db.commit()
    return len(stale)
