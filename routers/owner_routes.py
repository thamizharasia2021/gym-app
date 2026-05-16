import csv
import io

from fastapi import APIRouter, Request, Form, Depends, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from shared_templates import templates as _shared_tmpl
from sqlalchemy.orm import Session
from datetime import datetime, date, timedelta
from typing import Optional

from database import get_db
from models import User, Membership, Payment, Attendance, TrainerProfile, MemberPremium, Alert, WorkoutSession
from auth import get_current_user, hash_password
from utils import auto_close_sessions, today_ist, IST_OFFSET
import analytics

router = APIRouter(prefix="/owner")
templates = _shared_tmpl

# Regular plans and offer packages (2m, 4m are offer durations)
PLANS = {
    "1m":  {"days": 30,  "label": "1 Month",    "default_fee": 1500,  "offer": False},
    "2m":  {"days": 60,  "label": "2 Months",   "default_fee": 2800,  "offer": True},
    "3m":  {"days": 90,  "label": "3 Months",   "default_fee": 4000,  "offer": False},
    "4m":  {"days": 120, "label": "4 Months",   "default_fee": 5200,  "offer": True},
    "6m":  {"days": 180, "label": "6 Months",   "default_fee": 7500,  "offer": False},
    "12m": {"days": 365, "label": "12 Months",  "default_fee": 13000, "offer": False},
    "pt":  {"days": 30,  "label": "PT (1 Month)","default_fee": 5000,  "offer": False},
}

# Backward-compat aliases for old plan codes in existing DB rows
_PLAN_COMPAT = {
    "monthly": "1m", "quarterly": "3m", "annual": "12m",
}

def _resolve_plan(plan_code: str) -> str:
    return _PLAN_COMPAT.get(plan_code, plan_code)


def _require_owner(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user or user.role != "owner":
        raise Exception("Unauthorized")
    return user


# ─────────────────────────────────────────────
# DASHBOARD
# ─────────────────────────────────────────────
@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    members = db.query(User).filter(User.role.in_(["member", "pt_client"])).all()
    trainers = db.query(User).filter(User.role == "trainer").all()

    today_start = datetime.combine(date.today(), datetime.min.time())
    today_visits = db.query(Attendance).filter(Attendance.check_in >= today_start).count()
    currently_in = db.query(Attendance).filter(
        Attendance.check_in >= today_start, Attendance.check_out == None
    ).count()

    pending_payments = db.query(Payment).filter(Payment.status.in_(["pending", "overdue"])).count()

    # Revenue this month
    month_start = date.today().replace(day=1)
    month_revenue = sum(
        p.amount for p in db.query(Payment).filter(
            Payment.paid_date >= month_start, Payment.status == "paid"
        ).all()
    )

    # At-risk members
    at_risk = [
        {"user": m, "risk": analytics.dropout_risk(m, db)}
        for m in members
        if analytics.dropout_risk(m, db)["level"] == "High"
    ]

    active_members = sum(1 for m in members if m.active_membership)
    total_members  = len(members)
    retention_pct  = round(active_members / total_members * 100) if total_members else 0

    # Membership expiring within 7 days
    expiring_soon = sum(
        1 for m in members
        if m.active_membership and m.active_membership.days_remaining <= 7
    )

    # Plan distribution
    from collections import Counter
    plan_counts = Counter(
        m.active_membership.plan for m in members if m.active_membership
    )
    plan_dist = [
        {"plan": PLANS.get(p, {}).get("label", p), "count": c}
        for p, c in sorted(plan_counts.items(), key=lambda x: -x[1])
    ]

    # Trainer performance (add session count)
    trainer_stats = []
    for t in trainers:
        metrics = analytics.trainer_metrics(t, db)
        sessions = db.query(WorkoutSession).filter(
            WorkoutSession.trainer_id == t.id,
            WorkoutSession.is_signed_off == True,
        ).count()
        trainer_stats.append({"trainer": t, "metrics": metrics, "sessions": sessions})

    revenue_chart = analytics.monthly_revenue(db)
    growth_chart  = analytics.member_growth(db)

    return templates.TemplateResponse("owner/dashboard.html", {
        "request": request, "user": owner,
        "total_members": total_members,
        "active_members": active_members,
        "retention_pct": retention_pct,
        "expiring_soon": expiring_soon,
        "total_trainers": len(trainers),
        "today_visits": today_visits,
        "currently_in": currently_in,
        "pending_payments": pending_payments,
        "month_revenue": month_revenue,
        "at_risk": at_risk,
        "trainer_stats": trainer_stats,
        "plan_dist": plan_dist,
        "revenue_chart": revenue_chart,
        "growth_chart": growth_chart,
    })


# ─────────────────────────────────────────────
# MEMBERS
# ─────────────────────────────────────────────
@router.get("/members", response_class=HTMLResponse)
async def members(request: Request, search: str = "", db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    query = db.query(User).filter(User.role.in_(["member", "pt_client"]))
    if search:
        query = query.filter(User.name.ilike(f"%{search}%") | User.phone.ilike(f"%{search}%"))
    members = query.order_by(User.name).all()

    members_data = [{"user": m, "risk": analytics.dropout_risk(m, db)} for m in members]
    trainers = db.query(User).filter(User.role == "trainer").all()

    return templates.TemplateResponse("owner/members.html", {
        "request": request, "user": owner,
        "members_data": members_data, "search": search, "trainers": trainers,
        "msg": request.query_params.get("msg"), "err": request.query_params.get("err"),
    })


@router.get("/members/new", response_class=HTMLResponse)
async def new_member_form(request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    trainers = db.query(User).filter(User.role == "trainer").all()
    return templates.TemplateResponse("owner/member_form.html", {
        "request": request, "user": owner,
        "trainers": trainers, "plans": PLANS, "today": date.today(),
        "client": None,
    })


@router.post("/members/new")
async def create_member(
    request: Request,
    name: str = Form(...),
    phone: str = Form(...),
    email: str = Form(""),
    password: str = Form(...),
    age: int = Form(None),
    gender: str = Form(""),
    role: str = Form(...),
    trainer_id: int = Form(None),
    plan: str = Form(...),
    fee_amount: float = Form(...),
    joining_date: str = Form(...),
    db: Session = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    if db.query(User).filter(User.phone == phone).first():
        return RedirectResponse(f"/owner/members?err=Phone+{phone}+already+registered", status_code=302)

    plan_code = _resolve_plan(plan)
    if plan_code not in PLANS:
        return RedirectResponse("/owner/members?err=Invalid+plan+selected", status_code=302)

    start = datetime.strptime(joining_date, "%Y-%m-%d").date()
    end = start + timedelta(days=PLANS[plan_code]["days"])

    user = User(
        name=name, phone=phone, email=email or None,
        password_hash=hash_password(password),
        role=role, age=age, gender=gender or None,
        joining_date=start, trainer_id=trainer_id or None,
    )
    db.add(user)
    db.flush()

    membership = Membership(user_id=user.id, plan=plan_code, start_date=start, end_date=end,
                            fee_amount=fee_amount, status="active")
    db.add(membership)
    db.flush()

    payment = Payment(user_id=user.id, membership_id=membership.id,
                      amount=fee_amount, due_date=start, status="pending")
    db.add(payment)
    db.commit()
    return RedirectResponse(f"/owner/members?msg={name}+registered+successfully", status_code=302)


# ─────────────────────────────────────────────
# MEMBERS CSV IMPORT  (must be BEFORE /{member_id})
# ─────────────────────────────────────────────
@router.get("/members/import-csv", response_class=HTMLResponse)
async def member_csv_form(request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    trainers = db.query(User).filter(User.role == "trainer").all()
    return templates.TemplateResponse("owner/member_csv_import.html", {
        "request": request, "user": owner, "trainers": trainers,
    })


@router.post("/members/import-csv")
async def member_csv_import(
    request: Request,
    file: UploadFile = File(...),
    db: Session      = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    content = await file.read()
    text    = content.decode("utf-8-sig")
    reader  = csv.DictReader(io.StringIO(text))

    imported = 0
    errors   = []

    for row_num, row in enumerate(reader, start=2):
        try:
            name  = row.get("name", "").strip()
            phone = row.get("phone", "").strip()
            if not name or not phone:
                errors.append(f"Row {row_num}: name/phone missing")
                continue
            if db.query(User).filter(User.phone == phone).first():
                errors.append(f"Row {row_num}: phone {phone} already exists — skipped")
                continue

            password   = row.get("password", "Welcome@123").strip() or "Welcome@123"
            age        = int(row["age"]) if row.get("age", "").strip().isdigit() else None
            role       = row.get("role", "member").strip() or "member"
            raw_plan   = row.get("plan", "1m").strip() or "1m"
            plan_code  = _resolve_plan(raw_plan)
            plan_info  = PLANS.get(plan_code, PLANS["1m"])

            try:
                fee = float(row.get("fee_amount", str(plan_info["default_fee"])).strip())
            except ValueError:
                fee = float(plan_info["default_fee"])

            join_str = row.get("joining_date", row.get("start_date", "")).strip()
            try:
                start = datetime.strptime(join_str, "%Y-%m-%d").date()
            except ValueError:
                start = date.today()
            end = start + timedelta(days=plan_info["days"])

            trainer_id = None
            trainer_ref = row.get("trainer_phone", row.get("trainer", "")).strip()
            if trainer_ref:
                t = (db.query(User)
                     .filter(User.role == "trainer")
                     .filter((User.phone == trainer_ref) | (User.name == trainer_ref))
                     .first())
                if t:
                    trainer_id = t.id

            user = User(
                name=name, phone=phone,
                password_hash=hash_password(password),
                role=role, age=age,
                joining_date=start,
                trainer_id=trainer_id,
            )
            db.add(user)
            db.flush()

            membership = Membership(
                user_id=user.id, plan=plan_code,
                start_date=start, end_date=end,
                fee_amount=fee, status="active",
            )
            db.add(membership)
            db.flush()

            db.add(Payment(
                user_id=user.id, membership_id=membership.id,
                amount=fee, due_date=start, status="pending",
            ))
            imported += 1

        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    db.commit()
    msg = f"{imported}+member(s)+imported"
    if errors:
        msg += f".+Errors:+" + "+|+".join(errors[:3])
    return RedirectResponse(f"/owner/members?msg={msg}", status_code=302)


@router.get("/members/{member_id}", response_class=HTMLResponse)
async def member_detail(member_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    member = db.query(User).filter(User.id == member_id).first()
    if not member:
        return RedirectResponse("/owner/members")
    risk = analytics.dropout_risk(member, db)
    weight_data = analytics.weight_chart(member)
    recent_attendance = sorted(member.attendances, key=lambda a: a.check_in, reverse=True)[:15]
    return templates.TemplateResponse("owner/member_detail.html", {
        "request": request, "user": owner, "member": member,
        "risk": risk, "weight_data": weight_data,
        "recent_attendance": recent_attendance,
        "msg": request.query_params.get("msg"),
    })


@router.post("/members/{member_id}/checkin")
async def owner_checkin(member_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    member = db.query(User).filter(User.id == member_id).first()
    if member and not member.is_checked_in:
        db.add(Attendance(user_id=member_id, check_in=datetime.utcnow()))
        db.commit()
    return RedirectResponse(f"/owner/members/{member_id}?msg=Checked+in", status_code=302)


@router.post("/members/{member_id}/checkout")
async def owner_checkout(member_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    open_att = db.query(Attendance).filter(
        Attendance.user_id == member_id, Attendance.check_out == None
    ).first()
    if open_att:
        open_att.check_out = datetime.utcnow()
        db.commit()
    return RedirectResponse(f"/owner/members/{member_id}?msg=Checked+out", status_code=302)


@router.post("/members/{member_id}/delete")
async def delete_member(member_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    member = db.query(User).filter(User.id == member_id).first()
    if member:
        member.is_active = False
        db.commit()
    return RedirectResponse("/owner/members?msg=Member+deactivated", status_code=302)


@router.get("/members/{member_id}/edit", response_class=HTMLResponse)
async def edit_member_form(member_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    member = db.query(User).filter(User.id == member_id).first()
    if not member:
        return RedirectResponse("/owner/members")
    trainers = db.query(User).filter(User.role == "trainer").all()
    return templates.TemplateResponse("owner/member_edit_form.html", {
        "request": request, "user": owner,
        "member": member, "trainers": trainers,
    })


@router.post("/members/{member_id}/edit")
async def update_member(
    member_id: int,
    request: Request,
    name: str        = Form(...),
    phone: str       = Form(...),
    age: int         = Form(None),
    role: str        = Form(...),
    trainer_id: int  = Form(None),
    db: Session      = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    member = db.query(User).filter(User.id == member_id).first()
    if member:
        # Check phone uniqueness (excluding self)
        existing = db.query(User).filter(User.phone == phone, User.id != member_id).first()
        if existing:
            return RedirectResponse(
                f"/owner/members/{member_id}/edit?err=Phone+already+in+use", status_code=302
            )
        member.name       = name
        member.phone      = phone
        member.age        = age
        member.role       = role
        member.trainer_id = trainer_id or None
        db.commit()
    return RedirectResponse(f"/owner/members/{member_id}?msg=Profile+updated", status_code=302)


# ─────────────────────────────────────────────
# TRAINERS
# ─────────────────────────────────────────────
@router.get("/trainers", response_class=HTMLResponse)
async def trainers(request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    all_trainers = db.query(User).filter(User.role == "trainer").all()
    stats = [{"trainer": t, "metrics": analytics.trainer_metrics(t, db)} for t in all_trainers]
    return templates.TemplateResponse("owner/trainers.html", {
        "request": request, "user": owner, "stats": stats,
        "msg": request.query_params.get("msg"),
    })


@router.get("/trainers/new", response_class=HTMLResponse)
async def new_trainer_form(request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    return templates.TemplateResponse("owner/trainer_form.html", {
        "request": request, "user": owner, "trainer": None,
    })


@router.post("/trainers/new")
async def create_trainer(
    request: Request,
    name: str             = Form(...),
    phone: str            = Form(...),
    password: str         = Form(...),
    age: int              = Form(None),
    specialisation: str   = Form(""),
    certification: str    = Form(""),
    experience_years: int = Form(None),
    max_capacity: int     = Form(100),
    db: Session           = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    if db.query(User).filter(User.phone == phone).first():
        return RedirectResponse(f"/owner/trainers?err=Phone+already+exists", status_code=302)
    trainer = User(name=name, phone=phone, password_hash=hash_password(password),
                   role="trainer", age=age)
    db.add(trainer)
    db.flush()
    profile = TrainerProfile(
        user_id=trainer.id,
        specialisation=specialisation or None,
        certification=certification or None,
        experience_years=experience_years,
        max_capacity=max_capacity or 100,
    )
    db.add(profile)
    db.commit()
    return RedirectResponse(f"/owner/trainers?msg={name}+added+as+trainer", status_code=302)


@router.post("/trainers/{trainer_id}/delete")
async def delete_trainer(trainer_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    trainer = db.query(User).filter(User.id == trainer_id).first()
    if trainer:
        trainer.is_active = False
        db.commit()
    return RedirectResponse("/owner/trainers?msg=Trainer+deactivated", status_code=302)


@router.get("/trainers/{trainer_id}/edit", response_class=HTMLResponse)
async def edit_trainer_form(trainer_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    trainer = db.query(User).filter(User.id == trainer_id, User.role == "trainer").first()
    if not trainer:
        return RedirectResponse("/owner/trainers")
    return templates.TemplateResponse("owner/trainer_form.html", {
        "request": request, "user": owner, "trainer": trainer,
    })


@router.post("/trainers/{trainer_id}/edit")
async def update_trainer(
    trainer_id: int,
    request: Request,
    name: str            = Form(...),
    phone: str           = Form(...),
    age: int             = Form(None),
    specialisation: str  = Form(""),
    certification: str   = Form(""),
    experience_years: int = Form(None),
    max_capacity: int    = Form(100),
    db: Session          = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    trainer = db.query(User).filter(User.id == trainer_id, User.role == "trainer").first()
    if not trainer:
        return RedirectResponse("/owner/trainers")

    existing = db.query(User).filter(User.phone == phone, User.id != trainer_id).first()
    if existing:
        return RedirectResponse(
            f"/owner/trainers/{trainer_id}/edit?err=Phone+already+in+use", status_code=302
        )

    trainer.name  = name
    trainer.phone = phone
    trainer.age   = age

    profile = trainer.trainer_profile
    if not profile:
        profile = TrainerProfile(user_id=trainer_id)
        db.add(profile)
    profile.specialisation   = specialisation or None
    profile.certification    = certification or None
    profile.experience_years = experience_years
    profile.max_capacity     = max_capacity or 100
    db.commit()
    return RedirectResponse("/owner/trainers?msg=Trainer+updated", status_code=302)


# ─────────────────────────────────────────────
# TRAINERS CSV IMPORT
# ─────────────────────────────────────────────
@router.get("/trainers/import-csv", response_class=HTMLResponse)
async def trainer_csv_form(request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    return templates.TemplateResponse("owner/trainer_csv_import.html", {
        "request": request, "user": owner,
    })


@router.post("/trainers/import-csv")
async def trainer_csv_import(
    request: Request,
    file: UploadFile = File(...),
    db: Session      = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    content = await file.read()
    text    = content.decode("utf-8-sig")
    reader  = csv.DictReader(io.StringIO(text))

    imported = 0
    errors   = []

    for row_num, row in enumerate(reader, start=2):
        try:
            name  = row.get("name", "").strip()
            phone = row.get("phone", "").strip()
            if not name or not phone:
                errors.append(f"Row {row_num}: name/phone missing")
                continue
            if db.query(User).filter(User.phone == phone).first():
                errors.append(f"Row {row_num}: phone {phone} already exists — skipped")
                continue

            password = row.get("password", "Trainer@123").strip() or "Trainer@123"
            age_raw  = row.get("age", "").strip()
            age      = int(age_raw) if age_raw.isdigit() else None

            trainer = User(
                name=name, phone=phone,
                password_hash=hash_password(password),
                role="trainer", age=age,
            )
            db.add(trainer)
            db.flush()

            exp_raw = row.get("experience_years", row.get("experience", "")).strip()
            cap_raw = row.get("max_capacity", row.get("capacity", "100")).strip()

            profile = TrainerProfile(
                user_id          = trainer.id,
                specialisation   = row.get("specialisation", "").strip() or None,
                certification    = row.get("certification", "").strip() or None,
                experience_years = int(exp_raw) if exp_raw.isdigit() else None,
                max_capacity     = int(cap_raw) if cap_raw.isdigit() else 100,
            )
            db.add(profile)
            imported += 1

        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    db.commit()
    msg = f"{imported}+trainer(s)+imported"
    if errors:
        msg += ".+Errors:+" + "+|+".join(errors[:3])
    return RedirectResponse(f"/owner/trainers?msg={msg}", status_code=302)


# ─────────────────────────────────────────────
# PAYMENTS
# ─────────────────────────────────────────────
@router.get("/payments", response_class=HTMLResponse)
async def payments(request: Request, status_filter: str = "all", db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    query = db.query(Payment)
    if status_filter != "all":
        query = query.filter(Payment.status == status_filter)
    all_payments = query.order_by(Payment.due_date.desc()).all()

    # Auto-mark overdue
    today = date.today()
    for p in db.query(Payment).filter(Payment.status == "pending", Payment.due_date < today).all():
        p.status = "overdue"
    db.commit()

    total_revenue = sum(p.amount for p in db.query(Payment).filter(Payment.status == "paid").all())
    pending_total = sum(p.amount for p in db.query(Payment).filter(Payment.status.in_(["pending", "overdue"])).all())

    return templates.TemplateResponse("owner/payments.html", {
        "request": request, "user": owner,
        "payments": all_payments,
        "status_filter": status_filter,
        "total_revenue": total_revenue,
        "pending_total": pending_total,
        "msg": request.query_params.get("msg"),
    })


@router.post("/payments/{payment_id}/mark-paid")
async def mark_paid(payment_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    payment = db.query(Payment).filter(Payment.id == payment_id).first()
    if payment:
        payment.status = "paid"
        payment.paid_date = date.today()
        # Create next month's payment for active memberships
        if payment.membership and payment.membership.plan != "annual":
            next_due = date.today() + timedelta(days=30)
            db.add(Payment(
                user_id=payment.user_id,
                membership_id=payment.membership_id,
                amount=payment.amount,
                due_date=next_due,
                status="pending",
            ))
        db.commit()
    return RedirectResponse("/owner/payments?msg=Payment+marked+as+paid", status_code=302)


@router.post("/payments/upload")
async def upload_payments(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Accept a CSV upload with columns: phone, plan (optional), last_paid_date (YYYY-MM-DD optional), amount (optional).
    For each row, find the user by phone and create/update a Payment entry computing the next due date based on plan or membership.
    """
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    content = await file.read()
    try:
        text = content.decode('utf-8')
    except Exception:
        text = content.decode('latin-1')

    reader = csv.DictReader(io.StringIO(text))
    imported = 0
    errors = []
    for i, row in enumerate(reader, start=1):
        phone = (row.get('phone') or row.get('Phone') or '').strip()
        if not phone:
            errors.append(f"Row {i}: missing phone")
            continue
        user = db.query(User).filter(User.phone == phone).first()
        if not user:
            errors.append(f"Row {i}: user with phone {phone} not found")
            continue

        plan = (row.get('plan') or row.get('Plan') or '').strip().lower()
        amount_raw = (row.get('amount') or row.get('Amount') or '').strip()
        last_paid_raw = (row.get('last_paid_date') or row.get('last_paid') or '').strip()

        # Resolve plan and amount
        if plan and plan in PLANS:
            days = PLANS[plan]['days']
            default_fee = PLANS[plan]['default_fee']
        else:
            # fallback to user's active membership
            m = user.active_membership
            if m:
                plan = m.plan
                days = PLANS.get(plan, {'days':30})['days']
                default_fee = m.fee_amount
            else:
                days = 30
                default_fee = 0

        try:
            amount = float(amount_raw) if amount_raw else float(default_fee or 0)
        except Exception:
            amount = float(default_fee or 0)

        # compute next due date
        try:
            if last_paid_raw:
                last_paid = datetime.strptime(last_paid_raw, "%Y-%m-%d").date()
                due = last_paid + timedelta(days=days)
            else:
                # if user already has a pending payment, use its due date; else set to today + days
                pend = db.query(Payment).filter(Payment.user_id == user.id, Payment.status.in_( ["pending","overdue"])).order_by(Payment.due_date.desc()).first()
                if pend:
                    due = pend.due_date
                else:
                    due = date.today() + timedelta(days=days)
        except Exception:
            due = date.today() + timedelta(days=days)

        try:
            # Create payment
            p = Payment(user_id=user.id, membership_id=user.active_membership.id if user.active_membership else None,
                        amount=amount, due_date=due, status='pending')
            db.add(p)
            imported += 1
        except Exception as e:
            errors.append(f"Row {i}: {str(e)}")

    db.commit()
    msg = f"{imported}+payments+imported"
    if errors:
        msg += ".+Errors:+" + "+|+".join(errors[:5])
    return RedirectResponse(f"/owner/payments?msg={msg}", status_code=302)


@router.post("/payments/{payment_id}/edit")
async def edit_payment(payment_id: int, request: Request, amount: float = Form(None), due_date: str = Form(None), status: str = Form(None), notes: str = Form(None), db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    payment = db.query(Payment).filter(Payment.id == payment_id).first()
    if not payment:
        return RedirectResponse("/owner/payments?err=Payment+not+found", status_code=302)

    changed = False
    if amount is not None:
        payment.amount = float(amount)
        changed = True
    if due_date:
        try:
            payment.due_date = datetime.strptime(due_date, "%Y-%m-%d").date()
            changed = True
        except Exception:
            pass
    if notes is not None:
        payment.notes = notes
        changed = True
    if status in ("paid", "pending", "overdue") and status != payment.status:
        # If changing from paid -> pending, require that the owner intentionally requested it — the frontend will confirm
        payment.status = status
        if status == 'paid':
            payment.paid_date = date.today()
        else:
            payment.paid_date = None
        changed = True

    if changed:
        db.commit()
        return RedirectResponse("/owner/payments?msg=Payment+updated", status_code=302)
    return RedirectResponse("/owner/payments?msg=No+changes+made", status_code=302)


# ─────────────────────────────────────────────
# ATTENDANCE REPORT
# ─────────────────────────────────────────────
@router.get("/attendance", response_class=HTMLResponse)
async def attendance_report(
    request: Request,
    view: str  = "day",
    date_str: str = "",
    db: Session = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    auto_close_sessions(db)

    # Resolve target date (IST)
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

    return templates.TemplateResponse("owner/attendance_report.html", {
        "request": request, "user": owner,
        "view": view, "target": target,
        "currently_in": currently_in,
        "avail": avail,
        "day_stats": day_stats,
        "week_stats": week_stats,
        "month_stats": month_stats,
        "msg": request.query_params.get("msg"),
    })


# ─────────────────────────────────────────────
# MANUAL CHECK-IN / CHECK-OUT (for owner)
# ─────────────────────────────────────────────
@router.post("/members/{member_id}/manual-checkin")
async def manual_checkin(
    member_id: int, request: Request,
    checkin_time: str = Form(""),   # "HH:MM" in IST
    db: Session = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    member = db.query(User).filter(User.id == member_id).first()
    if not member:
        return RedirectResponse("/owner/members")

    # Parse IST time → UTC
    if checkin_time:
        try:
            h, m = map(int, checkin_time.split(":"))
            ist_dt = datetime.combine(today_ist(), datetime.min.time().replace(hour=h, minute=m))
            utc_dt = ist_dt - IST_OFFSET
        except Exception:
            utc_dt = datetime.utcnow() - timedelta(hours=1)
    else:
        utc_dt = datetime.utcnow() - timedelta(hours=1)

    # Close any open session first
    open_att = db.query(Attendance).filter(
        Attendance.user_id == member_id, Attendance.check_out.is_(None)
    ).first()
    if open_att:
        open_att.check_out = utc_dt
    db.add(Attendance(user_id=member_id, check_in=utc_dt))
    db.commit()
    return RedirectResponse(f"/owner/members/{member_id}?msg=Manual+check-in+recorded", status_code=302)


@router.post("/members/{member_id}/manual-checkout")
async def manual_checkout(
    member_id: int, request: Request,
    checkout_time: str = Form(""),
    db: Session = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    open_att = db.query(Attendance).filter(
        Attendance.user_id == member_id, Attendance.check_out.is_(None)
    ).first()
    if open_att:
        if checkout_time:
            try:
                h, m = map(int, checkout_time.split(":"))
                ist_dt = datetime.combine(today_ist(), datetime.min.time().replace(hour=h, minute=m))
                open_att.check_out = ist_dt - IST_OFFSET
            except Exception:
                open_att.check_out = datetime.utcnow()
        else:
            open_att.check_out = datetime.utcnow()
        db.commit()
    return RedirectResponse(f"/owner/members/{member_id}?msg=Manual+check-out+recorded", status_code=302)


# ─────────────────────────────────────────────
# PREMIUM SUBSCRIPTION TOGGLE (owner)
# ─────────────────────────────────────────────
@router.post("/members/{member_id}/toggle-premium")
async def toggle_premium(
    member_id: int, request: Request,
    action: str = Form("activate"),   # "activate" | "deactivate"
    db: Session = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")

    member = db.query(User).filter(User.id == member_id).first()
    if not member:
        return RedirectResponse("/owner/members")

    if action == "activate":
        sub = member.premium_sub
        if not sub:
            sub = MemberPremium(user_id=member_id)
            db.add(sub)
        from datetime import date as dt_date
        sub.valid_until = dt_date.today().replace(
            month=(dt_date.today().month % 12) + 1,
            year=dt_date.today().year + (1 if dt_date.today().month == 12 else 0),
        )
        msg = "Premium+activated+for+30+days"
    else:
        if member.premium_sub:
            db.delete(member.premium_sub)
        msg = "Premium+deactivated"
    db.commit()
    return RedirectResponse(f"/owner/members/{member_id}?msg={msg}", status_code=302)


# ─────────────────────────────────────────────
# MANAGER MANAGEMENT (owner only)
# ─────────────────────────────────────────────
@router.get("/managers", response_class=HTMLResponse)
async def managers_list(request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    managers = db.query(User).filter(User.role == "manager").all()
    return templates.TemplateResponse("owner/managers.html", {
        "request": request, "user": owner, "managers": managers,
        "msg": request.query_params.get("msg"),
    })


@router.get("/managers/new", response_class=HTMLResponse)
async def new_manager_form(request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    return templates.TemplateResponse("owner/manager_form.html", {
        "request": request, "user": owner,
    })


@router.post("/managers/new")
async def create_manager(
    request: Request,
    name: str     = Form(...),
    phone: str    = Form(...),
    password: str = Form(...),
    db: Session   = Depends(get_db),
):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    if db.query(User).filter(User.phone == phone).first():
        return RedirectResponse("/owner/managers?err=Phone+already+registered", status_code=302)
    mgr = User(name=name, phone=phone, password_hash=hash_password(password), role="manager")
    db.add(mgr)
    db.commit()
    return RedirectResponse(f"/owner/managers?msg={name}+added+as+manager", status_code=302)


@router.post("/managers/{mgr_id}/delete")
async def delete_manager(mgr_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    mgr = db.query(User).filter(User.id == mgr_id, User.role == "manager").first()
    if mgr:
        mgr.is_active = False
        db.commit()
    return RedirectResponse("/owner/managers?msg=Manager+deactivated", status_code=302)


# ─────────────────────────────────────────────
# ALERTS — dismiss (owner)
# ─────────────────────────────────────────────
@router.post("/alerts/{alert_id}/dismiss")
async def dismiss_alert(alert_id: int, request: Request, db: Session = Depends(get_db)):
    owner = get_current_user(request, db)
    if not owner or owner.role != "owner":
        return RedirectResponse("/login")
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if alert:
        alert.is_dismissed = True
        db.commit()
    return RedirectResponse(request.headers.get("referer", "/owner/dashboard"), status_code=302)
