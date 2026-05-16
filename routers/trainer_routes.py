from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from shared_templates import templates as _shared_tmpl
from sqlalchemy.orm import Session
from datetime import datetime, date, timedelta

from database import get_db
from models import (User, Attendance, WeightLog, ExercisePlan, WorkoutTemplate,
                    WorkoutTemplateExercise, DietLog, WorkoutSession, SessionSet, MemberHealthNote)
from auth import get_current_user
from utils import auto_close_sessions, today_ist, IST_OFFSET
import analytics

router = APIRouter(prefix="/trainer")
templates = _shared_tmpl

# ─────────────────────────────────────────────
# Exercise library – used for datalist autocomplete
# ─────────────────────────────────────────────
EXERCISE_LIBRARY = [
    # Chest
    "Barbell Bench Press", "Incline Barbell Bench Press", "Decline Barbell Bench Press",
    "Dumbbell Bench Press", "Incline Dumbbell Press", "Decline Dumbbell Press",
    "Dumbbell Flyes", "Incline Dumbbell Flyes", "Cable Crossover", "Pec Deck / Butterfly",
    "Chest Press Machine", "Incline Chest Press Machine", "Push-ups",
    "Wide Push-ups", "Diamond Push-ups", "Decline Push-ups", "Chest Dips",
    # Back
    "Deadlift", "Romanian Deadlift", "Sumo Deadlift", "Pull-up", "Chin-up",
    "Wide-grip Pull-up", "Assisted Pull-up", "Lat Pulldown", "Close-grip Lat Pulldown",
    "Seated Cable Row", "One-arm Dumbbell Row", "Barbell Bent-over Row", "T-bar Row",
    "Face Pull", "Straight-arm Pulldown", "Hyperextension / Back Extension",
    "Rack Pull", "Inverted Row",
    # Shoulders
    "Barbell Overhead Press", "Seated Dumbbell Shoulder Press", "Arnold Press",
    "Lateral Raise", "Front Raise", "Rear Delt Fly", "Cable Lateral Raise",
    "Cable Rear Delt Fly", "Upright Row", "Barbell Shrugs", "Dumbbell Shrugs",
    "Machine Shoulder Press", "Rear Delt Machine",
    # Biceps
    "Barbell Curl", "Dumbbell Curl", "Hammer Curl", "Preacher Curl",
    "Concentration Curl", "Cable Curl", "Reverse Curl", "Incline Dumbbell Curl",
    "Spider Curl", "Zottman Curl",
    # Triceps
    "Tricep Dips", "Cable Tricep Pushdown", "Rope Pushdown", "Skull Crushers",
    "Overhead Tricep Extension", "Close-grip Bench Press", "Tricep Kickback",
    "Single-arm Cable Pushdown",
    # Legs
    "Barbell Back Squat", "Front Squat", "Goblet Squat", "Box Squat",
    "Leg Press", "Hack Squat", "Walking Lunges", "Reverse Lunges",
    "Bulgarian Split Squat", "Step-ups", "Leg Extension", "Seated Leg Curl",
    "Lying Leg Curl", "Stiff-leg Deadlift", "Good Mornings",
    "Standing Calf Raise", "Seated Calf Raise", "Donkey Calf Raise",
    "Glute Bridge", "Barbell Hip Thrust", "Abductor Machine", "Adductor Machine",
    "Glute Kickback", "Sumo Squat",
    # Core / Abs
    "Plank", "Side Plank", "Crunches", "Bicycle Crunches", "V-Ups",
    "Leg Raises", "Hanging Leg Raises", "Russian Twists", "Mountain Climbers",
    "Ab Wheel Rollout", "Cable Crunch", "Dead Bug", "Bird Dog",
    "Hollow Body Hold", "Toe Touches", "Flutter Kicks",
    # Cardio / Conditioning
    "Treadmill Run", "Incline Walk", "Stationary Bike", "Rowing Machine",
    "Elliptical", "Jump Rope", "Battle Ropes", "Burpees", "Box Jumps",
    "Jump Squats", "High Knees", "Sprint Intervals", "Assault Bike",
    "Ski Erg", "Sled Push", "Sled Pull",
    # Functional / Compound
    "Barbell Clean", "Barbell Snatch", "Kettlebell Swing", "Kettlebell Clean & Press",
    "Thruster", "Wall Ball", "Power Clean", "Turkish Get-up", "Farmer's Walk",
    "Bear Crawl", "Sandbag Carry",
]


def _require_trainer(request: Request, db: Session):
    user = get_current_user(request, db)
    if not user or user.role != "trainer":
        return None
    return user


# ─────────────────────────────────────────────
# DASHBOARD
# ─────────────────────────────────────────────
@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")

    metrics = analytics.trainer_metrics(trainer, db)
    today_start = datetime.combine(date.today(), datetime.min.time())

    clients_data = []
    for c in trainer.clients:
        risk = analytics.dropout_risk(c, db)
        today_visits = db.query(Attendance).filter(
            Attendance.user_id == c.id, Attendance.check_in >= today_start
        ).count()
        clients_data.append({"client": c, "risk": risk, "today": today_visits})

    at_risk = [cd for cd in clients_data if cd["risk"]["level"] == "High"]

    return templates.TemplateResponse("trainer/dashboard.html", {
        "request": request, "user": trainer,
        "metrics": metrics, "clients_data": clients_data, "at_risk": at_risk,
    })


# ─────────────────────────────────────────────
# CLIENTS LIST
# ─────────────────────────────────────────────
@router.get("/clients", response_class=HTMLResponse)
async def clients(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")

    clients_data = [
        {"client": c, "risk": analytics.dropout_risk(c, db)}
        for c in trainer.clients
    ]
    return templates.TemplateResponse("trainer/clients.html", {
        "request": request, "user": trainer, "clients_data": clients_data,
        "msg": request.query_params.get("msg"),
    })


# ─────────────────────────────────────────────
# CLIENT DETAIL
# ─────────────────────────────────────────────
@router.get("/clients/{client_id}", response_class=HTMLResponse)
async def client_detail(client_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if not client:
        return RedirectResponse("/trainer/clients")

    risk = analytics.dropout_risk(client, db)
    weight_data = analytics.weight_chart(client)
    recent_attendance = sorted(client.attendances, key=lambda a: a.check_in, reverse=True)[:10]

    return templates.TemplateResponse("trainer/client_detail.html", {
        "request": request, "user": trainer, "client": client,
        "risk": risk, "weight_data": weight_data,
        "recent_attendance": recent_attendance,
        "msg": request.query_params.get("msg"),
    })


@router.post("/clients/{client_id}/checkin")
async def checkin(client_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if client and not client.is_checked_in:
        db.add(Attendance(user_id=client_id, check_in=datetime.utcnow()))
        db.commit()
    return RedirectResponse(f"/trainer/clients/{client_id}?msg=Checked+in", status_code=302)


@router.post("/clients/{client_id}/checkout")
async def checkout(client_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    open_att = db.query(Attendance).filter(
        Attendance.user_id == client_id, Attendance.check_out == None
    ).first()
    if open_att:
        open_att.check_out = datetime.utcnow()
        db.commit()
    return RedirectResponse(f"/trainer/clients/{client_id}?msg=Checked+out", status_code=302)


@router.post("/clients/{client_id}/log-weight")
async def log_weight(
    client_id: int, request: Request,
    weight: float = Form(...),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if client:
        db.add(WeightLog(user_id=client_id, weight=weight, notes=notes or None))
        db.commit()
    return RedirectResponse(f"/trainer/clients/{client_id}?msg=Weight+logged", status_code=302)


# ─────────────────────────────────────────────
# WORKOUT PLAN
# ─────────────────────────────────────────────
@router.get("/clients/{client_id}/workout", response_class=HTMLResponse)
async def workout_plan(client_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if not client:
        return RedirectResponse("/trainer/clients")

    exercises = db.query(ExercisePlan).filter(
        ExercisePlan.client_id == client_id
    ).order_by(ExercisePlan.day_label, ExercisePlan.order_index).all()

    days = {}
    for ex in exercises:
        if ex.day_label not in days:
            days[ex.day_label] = {"focus": ex.day_focus, "exercises": []}
        days[ex.day_label]["exercises"].append(ex)

    tmpl_list = db.query(WorkoutTemplate).order_by(WorkoutTemplate.name).all()

    return templates.TemplateResponse("trainer/workout_plan.html", {
        "request": request, "user": trainer, "client": client,
        "days": days,
        "exercise_library": EXERCISE_LIBRARY,
        "tmpl_list": tmpl_list,
        "msg": request.query_params.get("msg"),
    })


@router.post("/clients/{client_id}/workout/add")
async def add_exercise(
    client_id: int, request: Request,
    day_label: str = Form(...),
    day_focus: str = Form(""),
    exercise_name: str = Form(...),
    sets: int = Form(None),
    reps: str = Form(""),
    weight_prescribed: str = Form(""),
    rest_seconds: int = Form(None),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    existing = db.query(ExercisePlan).filter(
        ExercisePlan.client_id == client_id,
        ExercisePlan.day_label == day_label
    ).count()
    ex = ExercisePlan(
        client_id=client_id, trainer_id=trainer.id,
        day_label=day_label, day_focus=day_focus or None,
        exercise_name=exercise_name, sets=sets,
        reps=reps or None, weight_prescribed=weight_prescribed or None,
        rest_seconds=rest_seconds, notes=notes or None,
        order_index=existing,
    )
    db.add(ex)
    db.commit()
    return RedirectResponse(f"/trainer/clients/{client_id}/workout?msg=Exercise+added", status_code=302)


@router.post("/clients/{client_id}/workout/load-template")
async def load_template(
    client_id: int, request: Request,
    template_id: int = Form(...),
    db: Session = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if not client:
        return RedirectResponse("/trainer/clients")

    tmpl = db.query(WorkoutTemplate).filter(WorkoutTemplate.id == template_id).first()
    if not tmpl:
        return RedirectResponse(f"/trainer/clients/{client_id}/workout?msg=Template+not+found", status_code=302)

    for tex in tmpl.exercises:
        existing_count = db.query(ExercisePlan).filter(
            ExercisePlan.client_id == client_id,
            ExercisePlan.day_label == tex.day_label
        ).count()
        db.add(ExercisePlan(
            client_id=client_id, trainer_id=trainer.id,
            day_label=tex.day_label, day_focus=tex.day_focus,
            exercise_name=tex.exercise_name, sets=tex.sets,
            reps=tex.reps, weight_prescribed=tex.weight_prescribed,
            rest_seconds=tex.rest_seconds, notes=tex.notes,
            order_index=existing_count,
        ))
    db.commit()
    return RedirectResponse(
        f"/trainer/clients/{client_id}/workout?msg=Template+'{tmpl.name}'+loaded",
        status_code=302,
    )


@router.post("/clients/{client_id}/workout/clear")
async def clear_workout(client_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    db.query(ExercisePlan).filter(ExercisePlan.client_id == client_id).delete()
    db.commit()
    return RedirectResponse(f"/trainer/clients/{client_id}/workout?msg=Plan+cleared", status_code=302)


# ─────────────────────────────────────────────
# EXERCISE EDIT (client plan)
# ─────────────────────────────────────────────
@router.get("/workout/exercise/{exercise_id}/edit", response_class=HTMLResponse)
async def edit_exercise_form(exercise_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    ex = db.query(ExercisePlan).filter(
        ExercisePlan.id == exercise_id, ExercisePlan.trainer_id == trainer.id
    ).first()
    if not ex:
        return RedirectResponse("/trainer/clients")
    return templates.TemplateResponse("trainer/exercise_edit.html", {
        "request": request, "user": trainer, "ex": ex,
        "exercise_library": EXERCISE_LIBRARY,
    })


@router.post("/workout/exercise/{exercise_id}/edit")
async def edit_exercise(
    exercise_id: int, request: Request,
    day_label: str = Form(...),
    day_focus: str = Form(""),
    exercise_name: str = Form(...),
    sets: int = Form(None),
    reps: str = Form(""),
    weight_prescribed: str = Form(""),
    rest_seconds: int = Form(None),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    ex = db.query(ExercisePlan).filter(
        ExercisePlan.id == exercise_id, ExercisePlan.trainer_id == trainer.id
    ).first()
    if not ex:
        return RedirectResponse("/trainer/clients")
    ex.day_label         = day_label
    ex.day_focus         = day_focus or None
    ex.exercise_name     = exercise_name
    ex.sets              = sets
    ex.reps              = reps or None
    ex.weight_prescribed = weight_prescribed or None
    ex.rest_seconds      = rest_seconds
    ex.notes             = notes or None
    db.commit()
    return RedirectResponse(
        f"/trainer/clients/{ex.client_id}/workout?msg=Exercise+updated", status_code=302
    )


@router.post("/workout/exercise/{exercise_id}/delete")
async def delete_exercise(exercise_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    ex = db.query(ExercisePlan).filter(
        ExercisePlan.id == exercise_id, ExercisePlan.trainer_id == trainer.id
    ).first()
    if ex:
        client_id = ex.client_id
        db.delete(ex)
        db.commit()
        return RedirectResponse(
            f"/trainer/clients/{client_id}/workout?msg=Exercise+removed", status_code=302
        )
    return RedirectResponse("/trainer/clients")


# ─────────────────────────────────────────────
# WORKOUT TEMPLATES
# ─────────────────────────────────────────────
@router.get("/templates", response_class=HTMLResponse)
async def template_list(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    tmpl_list = db.query(WorkoutTemplate).order_by(WorkoutTemplate.category, WorkoutTemplate.name).all()
    return templates.TemplateResponse("trainer/templates.html", {
        "request": request, "user": trainer, "tmpl_list": tmpl_list,
        "msg": request.query_params.get("msg"),
    })


@router.get("/templates/new", response_class=HTMLResponse)
async def new_template_form(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    return templates.TemplateResponse("trainer/template_form.html", {
        "request": request, "user": trainer, "tmpl": None,
    })


@router.post("/templates/new")
async def create_template(
    request: Request,
    name: str        = Form(...),
    description: str = Form(""),
    category: str    = Form("General"),
    db: Session      = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    tmpl = WorkoutTemplate(
        name=name,
        description=description or None,
        category=category,
        created_by=trainer.id,
    )
    db.add(tmpl)
    db.commit()
    return RedirectResponse(f"/trainer/templates/{tmpl.id}?msg=Template+created", status_code=302)


@router.get("/templates/{template_id}", response_class=HTMLResponse)
async def template_detail(template_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    tmpl = db.query(WorkoutTemplate).filter(WorkoutTemplate.id == template_id).first()
    if not tmpl:
        return RedirectResponse("/trainer/templates")

    days = {}
    for ex in tmpl.exercises:
        if ex.day_label not in days:
            days[ex.day_label] = {"focus": ex.day_focus, "exercises": []}
        days[ex.day_label]["exercises"].append(ex)

    return templates.TemplateResponse("trainer/template_detail.html", {
        "request": request, "user": trainer, "tmpl": tmpl, "days": days,
        "exercise_library": EXERCISE_LIBRARY,
        "msg": request.query_params.get("msg"),
    })


@router.post("/templates/{template_id}/delete")
async def delete_template(template_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    tmpl = db.query(WorkoutTemplate).filter(WorkoutTemplate.id == template_id).first()
    if tmpl:
        db.delete(tmpl)
        db.commit()
    return RedirectResponse("/trainer/templates?msg=Template+deleted", status_code=302)


@router.post("/templates/{template_id}/add-exercise")
async def add_template_exercise(
    template_id: int, request: Request,
    day_label: str        = Form(...),
    day_focus: str        = Form(""),
    exercise_name: str    = Form(...),
    sets: int             = Form(None),
    reps: str             = Form(""),
    weight_prescribed: str = Form(""),
    rest_seconds: int     = Form(None),
    notes: str            = Form(""),
    db: Session           = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    existing = db.query(WorkoutTemplateExercise).filter(
        WorkoutTemplateExercise.template_id == template_id,
        WorkoutTemplateExercise.day_label == day_label,
    ).count()
    db.add(WorkoutTemplateExercise(
        template_id=template_id,
        day_label=day_label, day_focus=day_focus or None,
        exercise_name=exercise_name, sets=sets,
        reps=reps or None, weight_prescribed=weight_prescribed or None,
        rest_seconds=rest_seconds, notes=notes or None,
        order_index=existing,
    ))
    db.commit()
    return RedirectResponse(
        f"/trainer/templates/{template_id}?msg=Exercise+added", status_code=302
    )


@router.post("/templates/{template_id}/exercises/{ex_id}/delete")
async def delete_template_exercise(
    template_id: int, ex_id: int, request: Request, db: Session = Depends(get_db)
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    ex = db.query(WorkoutTemplateExercise).filter(
        WorkoutTemplateExercise.id == ex_id,
        WorkoutTemplateExercise.template_id == template_id,
    ).first()
    if ex:
        db.delete(ex)
        db.commit()
    return RedirectResponse(
        f"/trainer/templates/{template_id}?msg=Exercise+removed", status_code=302
    )


# ─────────────────────────────────────────────
# TRAINER OWN ATTENDANCE (check-in / check-out)
# ─────────────────────────────────────────────
@router.get("/attendance", response_class=HTMLResponse)
async def trainer_attendance_page(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")

    auto_close_sessions(db)

    # Trainer's own sessions today
    today_start_utc = datetime.combine(today_ist(), datetime.min.time()) - IST_OFFSET
    today_end_utc   = today_start_utc + timedelta(hours=24)
    my_sessions = db.query(Attendance).filter(
        Attendance.user_id == trainer.id,
        Attendance.check_in >= today_start_utc,
        Attendance.check_in < today_end_utc,
    ).order_by(Attendance.check_in.desc()).all()

    open_session = db.query(Attendance).filter(
        Attendance.user_id == trainer.id,
        Attendance.check_out.is_(None),
    ).first()

    # Clients in gym right now (no check_out)
    clients_in = db.query(Attendance).filter(
        Attendance.check_out.is_(None),
        Attendance.user_id.in_([c.id for c in trainer.clients]),
    ).all()

    return templates.TemplateResponse("trainer/trainer_attendance.html", {
        "request": request, "user": trainer,
        "my_sessions": my_sessions,
        "open_session": open_session,
        "clients_in": clients_in,
        "msg": request.query_params.get("msg"),
    })


@router.post("/checkin")
async def trainer_checkin(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    open_att = db.query(Attendance).filter(
        Attendance.user_id == trainer.id, Attendance.check_out.is_(None)
    ).first()
    if not open_att:
        db.add(Attendance(user_id=trainer.id, check_in=datetime.utcnow()))
        db.commit()
    return RedirectResponse("/trainer/attendance?msg=Checked+in", status_code=302)


@router.post("/checkout")
async def trainer_checkout(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    open_att = db.query(Attendance).filter(
        Attendance.user_id == trainer.id, Attendance.check_out.is_(None)
    ).first()
    if open_att:
        open_att.check_out = datetime.utcnow()
        db.commit()
    return RedirectResponse("/trainer/attendance?msg=Checked+out", status_code=302)


# ─────────────────────────────────────────────
# MANUAL MEMBER CHECK-IN (backdated, for forgotten check-ins)
# ─────────────────────────────────────────────
@router.post("/clients/{client_id}/manual-checkin")
async def manual_member_checkin(
    client_id: int, request: Request,
    checkin_time: str = Form(""),   # "HH:MM" IST
    db: Session = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")

    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if not client:
        return RedirectResponse("/trainer/clients")

    if checkin_time:
        try:
            h, m = map(int, checkin_time.split(":"))
            ist_dt = datetime.combine(today_ist(), datetime.min.time().replace(hour=h, minute=m))
            utc_dt = ist_dt - IST_OFFSET
        except Exception:
            utc_dt = datetime.utcnow() - timedelta(hours=1)
    else:
        # Default: 1 hour ago
        utc_dt = datetime.utcnow() - timedelta(hours=1)

    # Close any dangling open session for this client
    open_att = db.query(Attendance).filter(
        Attendance.user_id == client_id, Attendance.check_out.is_(None)
    ).first()
    if open_att:
        open_att.check_out = utc_dt

    db.add(Attendance(user_id=client_id, check_in=utc_dt))
    db.commit()
    return RedirectResponse(
        f"/trainer/clients/{client_id}?msg=Manual+check-in+recorded", status_code=302
    )


@router.post("/clients/{client_id}/manual-checkout")
async def manual_member_checkout(
    client_id: int, request: Request,
    checkout_time: str = Form(""),
    db: Session = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")

    open_att = db.query(Attendance).filter(
        Attendance.user_id == client_id, Attendance.check_out.is_(None)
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
    return RedirectResponse(
        f"/trainer/clients/{client_id}?msg=Manual+check-out+recorded", status_code=302
    )


# ─────────────────────────────────────────────
# HEALTH NOTES
# ─────────────────────────────────────────────
@router.post("/clients/{client_id}/health-note")
async def save_health_note(
    client_id: int, request: Request,
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if client:
        note = db.query(MemberHealthNote).filter(MemberHealthNote.user_id == client_id).first()
        if note:
            note.notes = notes or None
            note.updated_at = datetime.utcnow()
        else:
            db.add(MemberHealthNote(user_id=client_id, notes=notes or None))
        db.commit()
    return RedirectResponse(f"/trainer/clients/{client_id}?msg=Health+note+saved", status_code=302)


# ─────────────────────────────────────────────
# DIET LOG (per client)
# ─────────────────────────────────────────────
@router.get("/clients/{client_id}/diet", response_class=HTMLResponse)
async def client_diet(client_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if not client:
        return RedirectResponse("/trainer/clients")

    logs = db.query(DietLog).filter(DietLog.user_id == client_id).order_by(
        DietLog.date.desc(), DietLog.logged_at.desc()
    ).limit(60).all()

    # Daily summaries: group logs by date, sum macros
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

    return templates.TemplateResponse("trainer/diet_log.html", {
        "request": request, "user": trainer, "client": client,
        "logs": logs[:20], "daily_list": daily_list,
        "today": date.today().isoformat(),
        "msg": request.query_params.get("msg"),
    })


@router.post("/clients/{client_id}/diet/log")
async def log_client_diet(
    client_id: int, request: Request,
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
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if client:
        from datetime import date as dclass
        try:
            log_date = dclass.fromisoformat(diet_date)
        except Exception:
            log_date = dclass.today()
        db.add(DietLog(
            user_id=client_id, date=log_date, meal_type=meal_type,
            protein_g=protein_g or None, carbs_g=carbs_g or None,
            fat_g=fat_g or None, calories=calories or None,
            water_ml=water_ml or None, notes=notes or None,
        ))
        db.commit()
    return RedirectResponse(f"/trainer/clients/{client_id}/diet?msg=Diet+entry+logged", status_code=302)


@router.post("/clients/{client_id}/diet/{log_id}/delete")
async def delete_diet_log(
    client_id: int, log_id: int, request: Request, db: Session = Depends(get_db)
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    lg = db.query(DietLog).filter(DietLog.id == log_id, DietLog.user_id == client_id).first()
    if lg:
        db.delete(lg)
        db.commit()
    return RedirectResponse(f"/trainer/clients/{client_id}/diet?msg=Entry+deleted", status_code=302)


# ─────────────────────────────────────────────
# WORKOUT SESSION SIGN-OFF
# ─────────────────────────────────────────────
@router.get("/clients/{client_id}/session/new", response_class=HTMLResponse)
async def new_session_form(client_id: int, request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if not client:
        return RedirectResponse("/trainer/clients")

    plan_exercises = db.query(ExercisePlan).filter(
        ExercisePlan.client_id == client_id
    ).order_by(ExercisePlan.day_label, ExercisePlan.order_index).all()

    recent_sessions = db.query(WorkoutSession).filter(
        WorkoutSession.member_id == client_id
    ).order_by(WorkoutSession.date.desc()).limit(5).all()

    return templates.TemplateResponse("trainer/session_form.html", {
        "request": request, "user": trainer, "client": client,
        "plan_exercises": plan_exercises, "recent_sessions": recent_sessions,
        "today": date.today().isoformat(),
        "msg": request.query_params.get("msg"),
    })


@router.post("/clients/{client_id}/session/create")
async def create_session(
    client_id: int, request: Request,
    session_date: str     = Form(...),
    duration_min: int     = Form(None),
    calories_burned: float = Form(None),
    trainer_remarks: str  = Form(""),
    db: Session           = Depends(get_db),
):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")
    client = db.query(User).filter(User.id == client_id, User.trainer_id == trainer.id).first()
    if not client:
        return RedirectResponse("/trainer/clients")

    from datetime import date as dclass
    try:
        sdate = dclass.fromisoformat(session_date)
    except Exception:
        sdate = dclass.today()

    sess = WorkoutSession(
        member_id=client_id,
        trainer_id=trainer.id,
        date=sdate,
        duration_min=duration_min or None,
        calories_burned=calories_burned or None,
        trainer_remarks=trainer_remarks or None,
        is_signed_off=True,
        signed_off_at=datetime.utcnow(),
    )
    db.add(sess)

    # Parse set data from form (exercise_name_N, actual_reps_N, actual_weight_N)
    form_data = await request.form()
    idx = 1
    total_volume = 0.0
    while f"exercise_name_{idx}" in form_data:
        ex_name = form_data.get(f"exercise_name_{idx}", "").strip()
        p_reps   = form_data.get(f"planned_reps_{idx}", "")
        a_reps   = form_data.get(f"actual_reps_{idx}", "")
        p_wt     = form_data.get(f"planned_weight_{idx}", "")
        a_wt     = form_data.get(f"actual_weight_{idx}", "")
        status   = form_data.get(f"set_status_{idx}", "done")
        if ex_name:
            ar = int(a_reps) if a_reps else None
            aw = float(a_wt) if a_wt else None
            if ar and aw:
                total_volume += ar * aw
            db.flush()
            s = SessionSet(
                session_id=sess.id,
                exercise_name=ex_name,
                set_number=idx,
                planned_reps=int(p_reps) if p_reps else None,
                actual_reps=ar,
                planned_weight_kg=float(p_wt) if p_wt else None,
                actual_weight_kg=aw,
                status=status,
            )
            db.add(s)
        idx += 1

    sess.total_volume_kg = round(total_volume, 1) if total_volume else None
    db.commit()
    return RedirectResponse(
        f"/trainer/clients/{client_id}?msg=Session+signed+off", status_code=302
    )


# ─────────────────────────────────────────────
# FLOOR VIEW — all clients currently in gym
# ─────────────────────────────────────────────
@router.get("/floor", response_class=HTMLResponse)
async def floor_view(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")

    auto_close_sessions(db)

    # Open attendance records for this trainer's clients
    client_ids = [c.id for c in trainer.clients]
    in_gym_atts = db.query(Attendance).filter(
        Attendance.user_id.in_(client_ids),
        Attendance.check_out.is_(None),
    ).all()
    in_gym_ids = {a.user_id for a in in_gym_atts}

    floor_data = []
    for c in trainer.clients:
        if c.id not in in_gym_ids:
            continue
        att = next((a for a in in_gym_atts if a.user_id == c.id), None)
        # Duration so far
        dur_min = int((datetime.utcnow() - att.check_in).total_seconds() / 60) if att else 0
        # Last session sign-off
        last_sess = db.query(WorkoutSession).filter(
            WorkoutSession.member_id == c.id
        ).order_by(WorkoutSession.date.desc()).first()
        floor_data.append({
            "client": c,
            "att": att,
            "dur_min": dur_min,
            "last_session": last_sess,
        })

    # Also show not-yet-arrived clients
    not_arrived = [c for c in trainer.clients if c.id not in in_gym_ids and c.is_active]

    return templates.TemplateResponse("trainer/floor.html", {
        "request": request, "user": trainer,
        "floor_data": floor_data,
        "not_arrived": not_arrived,
        "today_date": date.today(),
        "msg": request.query_params.get("msg"),
    })


# ─────────────────────────────────────────────
# TRAINER ANALYTICS
# ─────────────────────────────────────────────
@router.get("/analytics", response_class=HTMLResponse)
async def trainer_analytics(request: Request, db: Session = Depends(get_db)):
    trainer = _require_trainer(request, db)
    if not trainer:
        return RedirectResponse("/login")

    from collections import defaultdict

    today = date.today()
    since_30 = datetime.combine(today - timedelta(days=30), datetime.min.time())

    # Per-client attendance last 30 days + weekly breakdown
    client_rows = []
    for c in trainer.clients:
        month_visits = db.query(Attendance).filter(
            Attendance.user_id == c.id,
            Attendance.check_in >= since_30,
        ).count()
        # Weekly visits for last 4 weeks
        weekly = []
        for i in range(3, -1, -1):
            ws = today - timedelta(days=(i + 1) * 7)
            we = ws + timedelta(days=6)
            wc = db.query(Attendance).filter(
                Attendance.user_id == c.id,
                Attendance.check_in >= datetime.combine(ws, datetime.min.time()),
                Attendance.check_in <= datetime.combine(we, datetime.max.time()),
            ).count()
            weekly.append(wc)

        sessions_done = db.query(WorkoutSession).filter(
            WorkoutSession.member_id == c.id,
            WorkoutSession.is_signed_off == True,
        ).count()

        risk = analytics.dropout_risk(c, db)
        client_rows.append({
            "client": c,
            "month_visits": month_visits,
            "weekly": weekly,
            "sessions_done": sessions_done,
            "risk": risk,
        })

    # Sort by month visits descending (top attendance first)
    client_rows.sort(key=lambda x: x["month_visits"], reverse=True)

    # Aggregate weekly totals (all clients combined)
    agg_weekly = [0, 0, 0, 0]
    for row in client_rows:
        for i, v in enumerate(row["weekly"]):
            agg_weekly[i] += v
    week_labels = []
    for i in range(3, -1, -1):
        ws = today - timedelta(days=(i + 1) * 7)
        week_labels.append(f"W of {ws.strftime('%d %b')}")

    # Session sign-off totals per month (last 3 months)
    signoff_labels, signoff_data = [], []
    for i in range(2, -1, -1):
        d = today.replace(day=1) - timedelta(days=i * 30)
        ms = d.replace(day=1)
        me = ms.replace(month=ms.month % 12 + 1, day=1) - timedelta(days=1) if ms.month < 12 else ms.replace(year=ms.year + 1, month=1, day=1) - timedelta(days=1)
        cnt = db.query(WorkoutSession).filter(
            WorkoutSession.trainer_id == trainer.id,
            WorkoutSession.is_signed_off == True,
            WorkoutSession.date >= ms,
            WorkoutSession.date <= me,
        ).count()
        signoff_labels.append(ms.strftime("%b %Y"))
        signoff_data.append(cnt)

    return templates.TemplateResponse("trainer/analytics.html", {
        "request": request, "user": trainer,
        "client_rows": client_rows,
        "week_labels": week_labels,
        "agg_weekly": agg_weekly,
        "signoff_labels": signoff_labels,
        "signoff_data": signoff_data,
        "total_sessions": sum(r["sessions_done"] for r in client_rows),
    })
