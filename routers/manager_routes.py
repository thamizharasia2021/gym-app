from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from shared_templates import templates as _shared_tmpl
from sqlalchemy.orm import Session
from datetime import datetime, date, timedelta

from database import get_db
from models import User, Attendance, Payment, Membership, Alert
from auth import get_current_user, hash_password
from utils import auto_close_sessions, today_ist, IST_OFFSET
import analytics

router = APIRouter(prefix="/manager")
templates = _shared_tmpl


def _require_manager(request: Request, db: Session):
    user = get_current_user(request, db)
    if not user or user.role not in ("manager", "owner"):
        return None
    return user


def _generate_alerts(db: Session) -> list[dict]:
    """Compute live alerts from current DB state (no persistence needed for live view)."""
    today = date.today()
    alerts = []
    members = db.query(User).filter(
        User.role.in_(["member", "pt_client"]), User.is_active == True
    ).all()
    for m in members:
        mem = m.active_membership
        # Membership expiry
        if mem:
            dr = mem.days_remaining
            if dr <= 3:
                alerts.append({"type": "membership_expiry", "severity": "danger",
                                "msg": f"{m.name}'s membership expires in {dr} day(s)", "user": m})
            elif dr <= 7:
                alerts.append({"type": "membership_expiry", "severity": "warning",
                                "msg": f"{m.name}'s membership expires in {dr} days", "user": m})
        else:
            alerts.append({"type": "membership_expiry", "severity": "danger",
                            "msg": f"{m.name} has no active membership", "user": m})

        # Payment overdue
        pp = m.pending_payment
        if pp and pp.status == "overdue":
            alerts.append({"type": "payment_overdue", "severity": "danger",
                            "msg": f"{m.name} — overdue payment ₹{pp.amount:,.0f}", "user": m})
        elif pp and pp.status == "pending":
            days_overdue = (today - pp.due_date).days if pp.due_date < today else 0
            if days_overdue > 0:
                alerts.append({"type": "payment_due", "severity": "warning",
                                "msg": f"{m.name} — payment ₹{pp.amount:,.0f} due {pp.due_date.strftime('%d %b')}", "user": m})

        # Absence
        lv = m.last_visit
        if lv:
            absent = (today - lv.date()).days
            if absent >= 21:
                alerts.append({"type": "absence", "severity": "danger",
                                "msg": f"{m.name} — absent {absent} days", "user": m})
            elif absent >= 14:
                alerts.append({"type": "absence", "severity": "warning",
                                "msg": f"{m.name} — absent {absent} days", "user": m})
        elif m.joining_date and (today - m.joining_date).days > 7:
            alerts.append({"type": "absence", "severity": "warning",
                            "msg": f"{m.name} — never checked in since joining", "user": m})

    alerts.sort(key=lambda a: {"danger": 0, "warning": 1, "info": 2}[a["severity"]])
    return alerts


# ─────────────────────────────────────────────
# DASHBOARD
# ─────────────────────────────────────────────
@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    mgr = _require_manager(request, db)
    if not mgr:
        return RedirectResponse("/login")

    auto_close_sessions(db)

    members = db.query(User).filter(
        User.role.in_(["member", "pt_client"]), User.is_active == True
    ).all()
    trainers = db.query(User).filter(User.role == "trainer", User.is_active == True).all()

    today_start = datetime.combine(date.today(), datetime.min.time())
    today_visits = db.query(Attendance).filter(Attendance.check_in >= today_start).count()
    currently_in = analytics.currently_in_gym(db)

    active_members = sum(1 for m in members if m.active_membership)
    expiring_soon = sum(
        1 for m in members
        if m.active_membership and m.active_membership.days_remaining <= 7
    )
    overdue_payments = db.query(Payment).filter(Payment.status == "overdue").count()

    alerts = _generate_alerts(db)
    danger_alerts = [a for a in alerts if a["severity"] == "danger"]
    warning_alerts = [a for a in alerts if a["severity"] == "warning"]

    revenue_chart = analytics.monthly_revenue(db)
    avail = analytics.trainer_availability(db)

    return templates.TemplateResponse("manager/dashboard.html", {
        "request": request, "user": mgr,
        "total_members": len(members),
        "active_members": active_members,
        "total_trainers": len(trainers),
        "today_visits": today_visits,
        "currently_in": currently_in,
        "expiring_soon": expiring_soon,
        "overdue_payments": overdue_payments,
        "alerts": alerts[:10],
        "danger_count": len(danger_alerts),
        "warning_count": len(warning_alerts),
        "revenue_chart": revenue_chart,
        "avail": avail,
        "msg": request.query_params.get("msg"),
    })


# ─────────────────────────────────────────────
# LIVE ATTENDANCE MONITORING
# ─────────────────────────────────────────────
@router.get("/attendance", response_class=HTMLResponse)
async def attendance(
    request: Request,
    view: str = "day",
    date_str: str = "",
    db: Session = Depends(get_db),
):
    mgr = _require_manager(request, db)
    if not mgr:
        return RedirectResponse("/login")

    auto_close_sessions(db)

    try:
        target = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else today_ist()
    except ValueError:
        target = today_ist()

    currently_in = analytics.currently_in_gym(db)
    avail = analytics.trainer_availability(db)

    day_stats = week_stats = month_stats = None
    if view == "day":
        day_stats = analytics.peak_stats_for_date(db, target)
    elif view == "week":
        week_stats = analytics.week_report(db, target)
    else:
        month_stats = analytics.month_report(db, target)

    # Members not checked in today
    today_start_utc = datetime.combine(target, datetime.min.time()) - IST_OFFSET
    today_end_utc = today_start_utc + timedelta(hours=24)
    checked_in_ids = {
        a.user_id for a in db.query(Attendance).filter(
            Attendance.check_in >= today_start_utc,
            Attendance.check_in < today_end_utc,
        ).all()
    }
    all_members = db.query(User).filter(
        User.role.in_(["member", "pt_client"]), User.is_active == True
    ).all()
    absent_today = [m for m in all_members if m.id not in checked_in_ids]

    return templates.TemplateResponse("manager/attendance.html", {
        "request": request, "user": mgr,
        "view": view, "target": target,
        "currently_in": currently_in,
        "avail": avail,
        "day_stats": day_stats,
        "week_stats": week_stats,
        "month_stats": month_stats,
        "absent_today": absent_today,
        "msg": request.query_params.get("msg"),
    })


# Manager self check-in / check-out
@router.post("/checkin")
async def mgr_checkin(request: Request, db: Session = Depends(get_db)):
    mgr = _require_manager(request, db)
    if not mgr:
        return RedirectResponse("/login")
    open_att = db.query(Attendance).filter(
        Attendance.user_id == mgr.id, Attendance.check_out.is_(None)
    ).first()
    if not open_att:
        db.add(Attendance(user_id=mgr.id, check_in=datetime.utcnow()))
        db.commit()
    return RedirectResponse("/manager/attendance?msg=Checked+in", status_code=302)


@router.post("/checkout")
async def mgr_checkout(request: Request, db: Session = Depends(get_db)):
    mgr = _require_manager(request, db)
    if not mgr:
        return RedirectResponse("/login")
    open_att = db.query(Attendance).filter(
        Attendance.user_id == mgr.id, Attendance.check_out.is_(None)
    ).first()
    if open_att:
        open_att.check_out = datetime.utcnow()
        db.commit()
    return RedirectResponse("/manager/attendance?msg=Checked+out", status_code=302)


# Manual member check-in by manager
@router.post("/members/{member_id}/checkin")
async def mgr_member_checkin(member_id: int, request: Request, db: Session = Depends(get_db)):
    mgr = _require_manager(request, db)
    if not mgr:
        return RedirectResponse("/login")
    member = db.query(User).filter(User.id == member_id).first()
    if member and not member.is_checked_in:
        db.add(Attendance(user_id=member_id, check_in=datetime.utcnow()))
        db.commit()
    return RedirectResponse(f"/manager/members?msg={member.name if member else 'Member'}+checked+in", status_code=302)


@router.post("/members/{member_id}/checkout")
async def mgr_member_checkout(member_id: int, request: Request, db: Session = Depends(get_db)):
    mgr = _require_manager(request, db)
    if not mgr:
        return RedirectResponse("/login")
    open_att = db.query(Attendance).filter(
        Attendance.user_id == member_id, Attendance.check_out.is_(None)
    ).first()
    if open_att:
        open_att.check_out = datetime.utcnow()
        db.commit()
    return RedirectResponse("/manager/members?msg=Checked+out", status_code=302)


# ─────────────────────────────────────────────
# MEMBERS VIEW
# ─────────────────────────────────────────────
@router.get("/members", response_class=HTMLResponse)
async def members(request: Request, search: str = "", db: Session = Depends(get_db)):
    mgr = _require_manager(request, db)
    if not mgr:
        return RedirectResponse("/login")

    query = db.query(User).filter(User.role.in_(["member", "pt_client"]))
    if search:
        query = query.filter(
            User.name.ilike(f"%{search}%") | User.phone.ilike(f"%{search}%")
        )
    all_members = query.order_by(User.name).all()
    members_data = [{"user": m, "risk": analytics.dropout_risk(m, db)} for m in all_members]

    return templates.TemplateResponse("manager/members.html", {
        "request": request, "user": mgr,
        "members_data": members_data, "search": search,
        "msg": request.query_params.get("msg"),
    })


# ─────────────────────────────────────────────
# ALERTS CENTRE
# ─────────────────────────────────────────────
@router.get("/alerts", response_class=HTMLResponse)
async def alerts_page(request: Request, filter_type: str = "all", db: Session = Depends(get_db)):
    mgr = _require_manager(request, db)
    if not mgr:
        return RedirectResponse("/login")

    all_alerts = _generate_alerts(db)
    if filter_type != "all":
        all_alerts = [a for a in all_alerts if a["type"] == filter_type]

    counts = {
        "absence": sum(1 for a in _generate_alerts(db) if a["type"] == "absence"),
        "membership_expiry": sum(1 for a in _generate_alerts(db) if a["type"] == "membership_expiry"),
        "payment_overdue": sum(1 for a in _generate_alerts(db) if a["type"] == "payment_overdue"),
        "payment_due": sum(1 for a in _generate_alerts(db) if a["type"] == "payment_due"),
    }

    return templates.TemplateResponse("manager/alerts.html", {
        "request": request, "user": mgr,
        "alerts": all_alerts,
        "filter_type": filter_type,
        "counts": counts,
        "msg": request.query_params.get("msg"),
    })
