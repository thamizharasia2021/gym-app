from datetime import datetime, date, timedelta, time as dtime
from collections import defaultdict
from sqlalchemy.orm import Session
from sqlalchemy import or_, func

# IST offset for slot boundary conversions
_IST_OFFSET = timedelta(hours=5, minutes=30)

GYM_OPEN  = 5   # 5 AM IST
GYM_CLOSE = 22  # 10 PM IST (last slot 21:00–22:00)


def dropout_risk(user, db) -> dict:
    """Returns dict with risk level (High/Medium/Safe) and score."""
    from models import Attendance
    today = date.today()
    score = 0

    # Days since last visit
    last = user.last_visit
    if last is None:
        days_absent = 999
    else:
        days_absent = (today - last.date()).days

    if days_absent > 21:
        score += 4
    elif days_absent > 14:
        score += 3
    elif days_absent > 7:
        score += 1

    # Attendance frequency last 30 days
    since = datetime.combine(today - timedelta(days=30), datetime.min.time())
    monthly = db.query(Attendance).filter(
        Attendance.user_id == user.id,
        Attendance.check_in >= since
    ).count()
    if monthly < 4:
        score += 3
    elif monthly < 8:
        score += 1

    # Membership expiry
    mem = user.active_membership
    if mem is None:
        score += 4
    elif mem.days_remaining < 7:
        score += 2
    elif mem.days_remaining < 14:
        score += 1

    # Payment status
    if user.pending_payment:
        score += 1

    if score >= 6:
        level = "High"
    elif score >= 3:
        level = "Medium"
    else:
        level = "Safe"

    return {
        "level": level,
        "score": score,
        "days_absent": days_absent if days_absent < 999 else None,
        "monthly_visits": monthly,
    }


def trainer_metrics(trainer, db) -> dict:
    """Performance metrics for a trainer."""
    from models import Attendance, User
    clients = trainer.clients
    total = len(clients)
    if total == 0:
        return {"total": 0, "active": 0, "retention_pct": 0, "avg_monthly_attendance": 0, "at_risk": 0}

    active = sum(1 for c in clients if c.active_membership)
    retention_pct = round(active / total * 100)

    since = datetime.combine(date.today() - timedelta(days=30), datetime.min.time())
    total_visits = 0
    at_risk = 0
    for c in clients:
        visits = db.query(Attendance).filter(
            Attendance.user_id == c.id,
            Attendance.check_in >= since
        ).count()
        total_visits += visits
        risk = dropout_risk(c, db)
        if risk["level"] == "High":
            at_risk += 1

    return {
        "total": total,
        "active": active,
        "retention_pct": retention_pct,
        "avg_monthly_attendance": round(total_visits / total, 1),
        "at_risk": at_risk,
    }


def monthly_revenue(db, months: int = 6) -> dict:
    """Returns Chart.js-ready labels + data for paid payments."""
    from models import Payment
    today = date.today()
    labels, data = [], []
    for i in range(months - 1, -1, -1):
        d = today.replace(day=1) - timedelta(days=i * 30)
        month_start = d.replace(day=1)
        if d.month == 12:
            month_end = d.replace(year=d.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            month_end = d.replace(month=d.month + 1, day=1) - timedelta(days=1)
        payments = db.query(Payment).filter(
            Payment.paid_date >= month_start,
            Payment.paid_date <= month_end,
            Payment.status == "paid"
        ).all()
        rev = sum(p.amount for p in payments)
        labels.append(month_start.strftime("%b %Y"))
        data.append(round(rev, 2))
    return {"labels": labels, "data": data}


def member_growth(db, months: int = 6) -> dict:
    """Returns Chart.js-ready labels + data for new member registrations."""
    from models import User
    today = date.today()
    labels, data = [], []
    for i in range(months - 1, -1, -1):
        d = today.replace(day=1) - timedelta(days=i * 30)
        month_start = d.replace(day=1)
        if d.month == 12:
            month_end = d.replace(year=d.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            month_end = d.replace(month=d.month + 1, day=1) - timedelta(days=1)
        count = db.query(User).filter(
            User.role.in_(["member", "pt_client"]),
            User.created_at >= datetime.combine(month_start, datetime.min.time()),
            User.created_at <= datetime.combine(month_end, datetime.max.time()),
        ).count()
        labels.append(month_start.strftime("%b %Y"))
        data.append(count)
    return {"labels": labels, "data": data}


# ─────────────────────────────────────────────
# ATTENDANCE SLOT / TIME-BASED ANALYTICS
# ─────────────────────────────────────────────

def _slot_utc_bounds(target_date: date, hour: int):
    """Return (slot_start_utc, slot_end_utc) as naive datetimes for a given IST hour slot."""
    slot_start_ist = datetime.combine(target_date, dtime(hour, 0)) - _IST_OFFSET
    slot_end_ist   = slot_start_ist + timedelta(hours=1)
    return slot_start_ist, slot_end_ist   # stored naive-UTC in DB


def slot_counts_for_date(db, target_date: date, roles=("member", "pt_client")) -> dict:
    """Return {hour: count} for each 1-hour slot GYM_OPEN..GYM_CLOSE on target_date (IST)."""
    from models import Attendance, User
    result = {}
    for hour in range(GYM_OPEN, GYM_CLOSE):
        s, e = _slot_utc_bounds(target_date, hour)
        count = (
            db.query(Attendance)
            .join(User, Attendance.user_id == User.id)
            .filter(
                User.role.in_(roles),
                Attendance.check_in < e,
                or_(Attendance.check_out.is_(None), Attendance.check_out > s),
            )
            .count()
        )
        result[hour] = count
    return result


def peak_stats_for_date(db, target_date: date) -> dict:
    """Peak hour, lowest hour, and total unique visitors for a date (IST)."""
    from models import Attendance, User
    slots = slot_counts_for_date(db, target_date)
    peak_hour = max(slots, key=slots.get) if slots else None
    nonzero = {h: c for h, c in slots.items() if c > 0}
    low_hour = min(nonzero, key=nonzero.get) if nonzero else None

    # Total unique member check-ins for the day (IST midnight → midnight UTC bounds)
    day_start_utc = datetime.combine(target_date, dtime(0, 0)) - _IST_OFFSET
    day_end_utc   = day_start_utc + timedelta(hours=24)
    total = (
        db.query(Attendance)
        .join(User, Attendance.user_id == User.id)
        .filter(
            User.role.in_(("member", "pt_client")),
            Attendance.check_in >= day_start_utc,
            Attendance.check_in < day_end_utc,
        )
        .count()
    )
    return {
        "slots": slots,
        "peak_hour": peak_hour,
        "peak_count": slots.get(peak_hour, 0) if peak_hour else 0,
        "low_hour": low_hour,
        "low_count": nonzero.get(low_hour, 0) if low_hour else 0,
        "total": total,
    }


def daily_counts_range(db, start: date, end: date) -> list:
    """Return [(date, count)] for each IST date in [start, end] inclusive."""
    from models import Attendance, User
    result = []
    d = start
    while d <= end:
        day_start_utc = datetime.combine(d, dtime(0, 0)) - _IST_OFFSET
        day_end_utc   = day_start_utc + timedelta(hours=24)
        count = (
            db.query(Attendance)
            .join(User, Attendance.user_id == User.id)
            .filter(
                User.role.in_(("member", "pt_client")),
                Attendance.check_in >= day_start_utc,
                Attendance.check_in < day_end_utc,
            )
            .count()
        )
        result.append((d, count))
        d += timedelta(days=1)
    return result


def week_report(db, ref_date: date = None) -> dict:
    """7-day report for the ISO week containing ref_date (IST today if None)."""
    from utils import today_ist
    if ref_date is None:
        ref_date = today_ist()
    week_start = ref_date - timedelta(days=ref_date.weekday())  # Monday
    week_end   = week_start + timedelta(days=6)
    days = daily_counts_range(db, week_start, week_end)
    labels = [d.strftime("%a %d %b") for d, _ in days]
    data   = [c for _, c in days]
    peak_day   = days[data.index(max(data))][0].strftime("%A") if data else "—"
    low_day    = days[data.index(min(data))][0].strftime("%A") if data else "—"
    return {
        "labels": labels, "data": data,
        "peak_day": peak_day, "low_day": low_day,
        "total": sum(data), "week_start": week_start, "week_end": week_end,
    }


def month_report(db, ref_date: date = None) -> dict:
    """Month report for the calendar month containing ref_date (IST today if None)."""
    from utils import today_ist
    if ref_date is None:
        ref_date = today_ist()
    month_start = ref_date.replace(day=1)
    # last day of month
    if ref_date.month == 12:
        month_end = ref_date.replace(year=ref_date.year + 1, month=1, day=1) - timedelta(days=1)
    else:
        month_end = ref_date.replace(month=ref_date.month + 1, day=1) - timedelta(days=1)
    month_end = min(month_end, ref_date)  # don't go into the future
    days = daily_counts_range(db, month_start, month_end)
    labels = [d.strftime("%d") for d, _ in days]
    data   = [c for _, c in days]
    peak_idx = data.index(max(data)) if data and max(data) > 0 else None
    low_idx  = data.index(min(c for c in data if c > 0)) if any(c > 0 for c in data) else None
    return {
        "labels": labels, "data": data,
        "peak_day": days[peak_idx][0].strftime("%d %b (%A)") if peak_idx is not None else "—",
        "low_day":  days[low_idx][0].strftime("%d %b (%A)") if low_idx  is not None else "—",
        "total": sum(data),
        "month_start": month_start, "month_end": month_end,
    }


def currently_in_gym(db) -> list:
    """Return list of Users currently checked in (no check_out)."""
    from models import Attendance, User
    open_atts = (
        db.query(Attendance)
        .join(User, Attendance.user_id == User.id)
        .filter(Attendance.check_out.is_(None))
        .all()
    )
    return [a.user for a in open_atts]


def trainer_availability(db) -> list:
    """Return [{trainer, checked_in, clients_in_gym, max_capacity}] for all active trainers."""
    from models import User, Attendance
    trainers = db.query(User).filter(User.role == "trainer", User.is_active == True).all()
    now = datetime.utcnow()
    result = []
    for t in trainers:
        t_in = db.query(Attendance).filter(
            Attendance.user_id == t.id,
            Attendance.check_out.is_(None),
        ).first() is not None
        clients_in = (
            db.query(Attendance)
            .join(User, Attendance.user_id == User.id)
            .filter(
                User.trainer_id == t.id,
                Attendance.check_out.is_(None),
            )
            .count()
        )
        max_cap = (t.trainer_profile.max_capacity if t.trainer_profile else 100) or 100
        result.append({
            "trainer": t,
            "checked_in": t_in,
            "clients_in_gym": clients_in,
            "max_capacity": max_cap,
            "available_slots": max(0, max_cap - clients_in),
        })
    return result


# ─────────────────────────────────────────────
# MEMBER PREMIUM ANALYTICS
# ─────────────────────────────────────────────

def member_analytics(member, db) -> dict:
    """Rich analytics for a member (used in premium dashboard)."""
    from models import Attendance
    today = date.today()

    # --- Attendance streak (consecutive days attended, going back from today) ---
    streak = 0
    check_day = today
    while True:
        day_s = datetime.combine(check_day, dtime(0, 0)) - _IST_OFFSET
        day_e = day_s + timedelta(hours=24)
        visited = db.query(Attendance).filter(
            Attendance.user_id == member.id,
            Attendance.check_in >= day_s,
            Attendance.check_in < day_e,
        ).count()
        if visited:
            streak += 1
            check_day -= timedelta(days=1)
        else:
            break
        if streak > 365:
            break

    # --- This month vs last month ---
    mo_start  = today.replace(day=1)
    lmo_end   = mo_start - timedelta(days=1)
    lmo_start = lmo_end.replace(day=1)

    def _month_count(s, e):
        return db.query(Attendance).filter(
            Attendance.user_id == member.id,
            Attendance.check_in >= datetime.combine(s, dtime(0, 0)) - _IST_OFFSET,
            Attendance.check_in < datetime.combine(e, dtime(23, 59)) - _IST_OFFSET,
        ).count()

    this_month  = _month_count(mo_start, today)
    last_month  = _month_count(lmo_start, lmo_end)

    # --- Best day of week (most visits) ---
    since_90 = datetime.combine(today - timedelta(days=90), dtime(0, 0))
    all_atts = db.query(Attendance).filter(
        Attendance.user_id == member.id,
        Attendance.check_in >= since_90,
    ).all()
    dow_counts = defaultdict(int)
    hour_counts = defaultdict(int)
    for a in all_atts:
        ist_dt = (a.check_in + _IST_OFFSET)
        dow_counts[ist_dt.strftime("%A")] += 1
        hour_counts[ist_dt.hour] += 1

    best_day  = max(dow_counts, key=dow_counts.get) if dow_counts else "—"
    best_hour = max(hour_counts, key=hour_counts.get) if hour_counts else None
    best_time = f"{best_hour:02d}:00–{best_hour+1:02d}:00" if best_hour is not None else "—"

    # --- Weekly consistency (last 8 weeks: % of weeks with ≥3 visits) ---
    consistent_weeks = 0
    for i in range(8):
        ws = today - timedelta(days=(i + 1) * 7)
        we = ws + timedelta(days=6)
        wc = db.query(Attendance).filter(
            Attendance.user_id == member.id,
            Attendance.check_in >= datetime.combine(ws, dtime(0, 0)),
            Attendance.check_in <= datetime.combine(we, dtime(23, 59)),
        ).count()
        if wc >= 3:
            consistent_weeks += 1
    consistency_pct = round(consistent_weeks / 8 * 100)

    # --- Goal: 12 sessions/month ---
    goal = 12
    goal_pct = min(100, round(this_month / goal * 100))

    return {
        "streak": streak,
        "this_month": this_month,
        "last_month": last_month,
        "mom_delta": this_month - last_month,
        "best_day": best_day,
        "best_time": best_time,
        "consistency_pct": consistency_pct,
        "goal": goal,
        "goal_pct": goal_pct,
    }


def weight_chart(user) -> dict:
    """Weight progress data for Chart.js line chart."""
    logs = sorted(user.weight_logs, key=lambda w: w.logged_at)
    return {
        "labels": [w.logged_at.strftime("%d %b") for w in logs],
        "data": [w.weight for w in logs],
    }


def attendance_chart(user, db, days: int = 30) -> dict:
    """Weekly attendance bar chart for a user."""
    from models import Attendance
    today = date.today()
    labels, data = [], []
    for i in range(3, -1, -1):
        week_end = today - timedelta(days=i * 7)
        week_start = week_end - timedelta(days=6)
        count = db.query(Attendance).filter(
            Attendance.user_id == user.id,
            Attendance.check_in >= datetime.combine(week_start, datetime.min.time()),
            Attendance.check_in <= datetime.combine(week_end, datetime.max.time()),
        ).count()
        labels.append(f"Week of {week_start.strftime('%d %b')}")
        data.append(count)
    return {"labels": labels, "data": data}
