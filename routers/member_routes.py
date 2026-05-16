from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from shared_templates import templates as _shared_tmpl
from sqlalchemy.orm import Session
from datetime import datetime, date, timedelta

from database import get_db
from models import User, Attendance, WeightLog, ExercisePlan, MemberPremium, Payment, Membership, DietLog, WorkoutSession
from auth import get_current_user
from utils import auto_close_sessions, today_ist
import analytics

router = APIRouter(prefix="/member")
templates = _shared_tmpl


def _require_member(request: Request, db: Session):
    user = get_current_user(request, db)
    if not user or user.role not in ("member", "pt_client"):
        return None
    return user


# ─────────────────────────────────────────────
# DASHBOARD
# ─────────────────────────────────────────────
@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")

    auto_close_sessions(db)

    risk = analytics.dropout_risk(member, db)
    weight_data = analytics.weight_chart(member)
    att_chart = analytics.attendance_chart(member, db)
    recent_att = sorted(member.attendances, key=lambda a: a.check_in, reverse=True)[:10]

    since = datetime.combine(date.today().replace(day=1), datetime.min.time())
    month_visits = db.query(Attendance).filter(
        Attendance.user_id == member.id, Attendance.check_in >= since
    ).count()

    # Premium analytics (always compute, template decides what to show)
    member_stats = analytics.member_analytics(member, db)

    return templates.TemplateResponse("member/dashboard.html", {
        "request": request, "user": member,
        "risk": risk, "weight_data": weight_data, "att_chart": att_chart,
        "recent_att": recent_att, "month_visits": month_visits,
        "member_stats": member_stats,
        "today_date": date.today(),
        "msg": request.query_params.get("msg"),
    })


# ─────────────────────────────────────────────
# CHECK-IN / CHECK-OUT
# ─────────────────────────────────────────────
@router.post("/checkin")
async def checkin(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")
    auto_close_sessions(db)
    if not member.is_checked_in:
        db.add(Attendance(user_id=member.id, check_in=datetime.utcnow()))
        db.commit()
    return RedirectResponse("/member/dashboard?msg=Checked+in+successfully", status_code=302)


@router.post("/checkout")
async def checkout(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")
    open_att = db.query(Attendance).filter(
        Attendance.user_id == member.id, Attendance.check_out == None
    ).first()
    if open_att:
        open_att.check_out = datetime.utcnow()
        db.commit()
    return RedirectResponse("/member/dashboard?msg=Checked+out+successfully", status_code=302)


# ─────────────────────────────────────────────
# LOG WEIGHT
# ─────────────────────────────────────────────
@router.post("/log-weight")
async def log_weight(
    request: Request,
    weight: float = Form(...),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")
    db.add(WeightLog(user_id=member.id, weight=weight, notes=notes or None))
    db.commit()
    return RedirectResponse("/member/dashboard?msg=Weight+logged", status_code=302)


# ─────────────────────────────────────────────
# WORKOUT PLAN
# ─────────────────────────────────────────────
@router.get("/workout", response_class=HTMLResponse)
async def workout(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")

    exercises = db.query(ExercisePlan).filter(
        ExercisePlan.client_id == member.id
    ).order_by(ExercisePlan.day_label, ExercisePlan.order_index).all()

    days = {}
    for ex in exercises:
        if ex.day_label not in days:
            days[ex.day_label] = {"focus": ex.day_focus, "exercises": []}
        days[ex.day_label]["exercises"].append(ex)

    return templates.TemplateResponse("member/workout.html", {
        "request": request, "user": member, "days": days,
    })


# ─────────────────────────────────────────────
# PAYMENT STATUS
# ─────────────────────────────────────────────
@router.get("/payments", response_class=HTMLResponse)
async def payments(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")
    payments = sorted(member.payments, key=lambda p: p.due_date, reverse=True)
    return templates.TemplateResponse("member/payments.html", {
        "request": request, "user": member, "payments": payments,
    })


# ─────────────────────────────────────────────
# PREMIUM SUBSCRIPTION (self-serve, ₹200/month)
# ─────────────────────────────────────────────
@router.post("/subscribe-premium")
async def subscribe_premium(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")

    sub = member.premium_sub
    if not sub:
        sub = MemberPremium(user_id=member.id)
        db.add(sub)
        db.flush()

    today = today_ist()
    if sub.valid_until and sub.valid_until >= today:
        sub.valid_until = sub.valid_until + timedelta(days=30)
    else:
        sub.valid_until = today + timedelta(days=30)

    db.add(Payment(
        user_id=member.id,
        membership_id=None,
        amount=200.0,
        due_date=today,
        paid_date=today,
        status="paid",
        notes="Premium Analytics Subscription",
    ))
    db.commit()
    return RedirectResponse("/member/dashboard?msg=Premium+activated!+Enjoy+your+analytics", status_code=302)


# ─────────────────────────────────────────────
# DIET LOG (premium feature for members)
# ─────────────────────────────────────────────
@router.get("/diet", response_class=HTMLResponse)
async def diet_page(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")

    logs = db.query(DietLog).filter(DietLog.user_id == member.id).order_by(
        DietLog.date.desc(), DietLog.logged_at.desc()
    ).limit(60).all()

    from collections import defaultdict
    daily = defaultdict(lambda: {"protein": 0, "carbs": 0, "fat": 0, "calories": 0, "water": 0, "entries": 0})
    for lg in logs:
        d = str(lg.date)
        daily[d]["protein"]  += lg.protein_g  or 0
        daily[d]["carbs"]    += lg.carbs_g    or 0
        daily[d]["fat"]      += lg.fat_g      or 0
        daily[d]["calories"] += lg.calories   or 0
        daily[d]["water"]    += lg.water_ml   or 0
        daily[d]["entries"]  += 1
    daily_list = sorted(daily.items(), reverse=True)[:14]

    # Calorie chart (last 14 days)
    calorie_labels = [d for d, _ in daily_list[::-1]]
    calorie_data   = [round(v["calories"]) for _, v in daily_list[::-1]]

    return templates.TemplateResponse("member/diet.html", {
        "request": request, "user": member,
        "logs": logs[:20], "daily_list": daily_list,
        "calorie_labels": calorie_labels, "calorie_data": calorie_data,
        "today": date.today().isoformat(),
        "msg": request.query_params.get("msg"),
    })


@router.post("/diet/log")
async def log_diet(
    request: Request,
    diet_date: str   = Form(...),
    meal_type: str   = Form("general"),
    protein_g: float = Form(0),
    carbs_g: float   = Form(0),
    fat_g: float     = Form(0),
    calories: float  = Form(0),
    water_ml: float  = Form(0),
    notes: str       = Form(""),
    db: Session      = Depends(get_db),
):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")

    from datetime import date as dclass
    try:
        log_date = dclass.fromisoformat(diet_date)
    except Exception:
        log_date = dclass.today()

    db.add(DietLog(
        user_id=member.id, date=log_date, meal_type=meal_type,
        protein_g=protein_g or None, carbs_g=carbs_g or None,
        fat_g=fat_g or None, calories=calories or None,
        water_ml=water_ml or None, notes=notes or None,
    ))
    db.commit()
    return RedirectResponse("/member/diet?msg=Diet+entry+logged", status_code=302)


@router.post("/diet/{log_id}/delete")
async def delete_diet_entry(log_id: int, request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")
    lg = db.query(DietLog).filter(DietLog.id == log_id, DietLog.user_id == member.id).first()
    if lg:
        db.delete(lg)
        db.commit()
    return RedirectResponse("/member/diet?msg=Entry+deleted", status_code=302)


# ─────────────────────────────────────────────
# PROGRESS PAGE (premium — weight + diet + sessions)
# ─────────────────────────────────────────────
@router.get("/progress", response_class=HTMLResponse)
async def progress_page(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")

    weight_data = analytics.weight_chart(member)
    sessions = db.query(WorkoutSession).filter(
        WorkoutSession.member_id == member.id,
        WorkoutSession.is_signed_off == True,
    ).order_by(WorkoutSession.date.desc()).limit(20).all()

    # Diet: last 30 days calorie average
    from collections import defaultdict
    since_30 = date.today() - timedelta(days=30)
    recent_diet = db.query(DietLog).filter(
        DietLog.user_id == member.id,
        DietLog.date >= since_30,
    ).all()
    daily_cals = defaultdict(float)
    for lg in recent_diet:
        daily_cals[lg.date] += (lg.calories or 0)
    avg_calories = round(sum(daily_cals.values()) / len(daily_cals)) if daily_cals else 0

    # Total volume over sessions
    total_volume = sum(s.total_volume_kg or 0 for s in sessions)
    avg_duration = round(sum(s.duration_min or 0 for s in sessions) / len(sessions)) if sessions else 0

    return templates.TemplateResponse("member/progress.html", {
        "request": request, "user": member,
        "weight_data": weight_data,
        "sessions": sessions,
        "avg_calories": avg_calories,
        "total_volume": round(total_volume, 1),
        "avg_duration": avg_duration,
        "session_count": len(sessions),
        "msg": request.query_params.get("msg"),
    })


# ─────────────────────────────────────────────
# CALORIE CALCULATOR (free)
# ─────────────────────────────────────────────
@router.get("/calorie-calculator", response_class=HTMLResponse)
async def calorie_calculator(request: Request, db: Session = Depends(get_db)):
    member = _require_member(request, db)
    if not member:
        return RedirectResponse("/login")
    return templates.TemplateResponse("member/calorie_calc.html", {
        "request": request, "user": member,
    })
