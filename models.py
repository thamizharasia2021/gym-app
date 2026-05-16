from sqlalchemy import Column, Integer, String, Float, Boolean, Date, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship
from datetime import datetime, date
from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    phone = Column(String(15), unique=True, nullable=False, index=True)
    email = Column(String(150), nullable=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False)  # owner | manager | trainer | member | pt_client
    age = Column(Integer, nullable=True)
    gender = Column(String(10), nullable=True)   # Male | Female | Other
    joining_date = Column(Date, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    trainer_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    trainer = relationship("User", remote_side=[id], foreign_keys=[trainer_id], back_populates="clients")
    clients = relationship("User", foreign_keys=[trainer_id], back_populates="trainer")
    memberships = relationship("Membership", back_populates="user", foreign_keys="Membership.user_id")
    payments = relationship("Payment", back_populates="user", foreign_keys="Payment.user_id")
    attendances = relationship("Attendance", back_populates="user", order_by="Attendance.check_in.desc()")
    weight_logs = relationship("WeightLog", back_populates="user", order_by="WeightLog.logged_at")
    exercise_plans  = relationship("ExercisePlan", foreign_keys="ExercisePlan.client_id", back_populates="client")
    trainer_profile = relationship("TrainerProfile", back_populates="user", uselist=False)
    premium_sub     = relationship("MemberPremium",  back_populates="user", uselist=False)
    diet_logs       = relationship("DietLog", back_populates="user", order_by="DietLog.date.desc()")
    sessions        = relationship("WorkoutSession", foreign_keys="WorkoutSession.member_id", back_populates="member", order_by="WorkoutSession.date.desc()")
    health_note     = relationship("MemberHealthNote", back_populates="user", uselist=False)

    @property
    def is_premium(self) -> bool:
        if not self.premium_sub:
            return False
        if self.premium_sub.valid_until is None:
            return True
        return self.premium_sub.valid_until >= date.today()

    @property
    def active_membership(self):
        for m in self.memberships:
            if m.status == "active" and m.end_date >= date.today():
                return m
        return None

    @property
    def is_checked_in(self):
        completed = [a for a in self.attendances if a.check_out is None]
        return len(completed) > 0

    @property
    def last_visit(self):
        done = [a for a in self.attendances if a.check_out is not None]
        return max(done, key=lambda a: a.check_in).check_in if done else None

    @property
    def current_weight(self):
        if self.weight_logs:
            return sorted(self.weight_logs, key=lambda w: w.logged_at, reverse=True)[0].weight
        return None

    @property
    def pending_payment(self):
        for p in self.payments:
            if p.status in ("pending", "overdue"):
                return p
        return None


class Membership(Base):
    __tablename__ = "memberships"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    plan = Column(String(20), nullable=False)  # monthly | quarterly | annual | pt
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    fee_amount = Column(Float, nullable=False)
    status = Column(String(20), default="active")  # active | expired | suspended

    user = relationship("User", foreign_keys=[user_id], back_populates="memberships")
    payments = relationship("Payment", back_populates="membership")

    @property
    def days_remaining(self):
        if self.end_date >= date.today():
            return (self.end_date - date.today()).days
        return 0

    @property
    def is_valid(self):
        return self.end_date >= date.today() and self.status == "active"


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    membership_id = Column(Integer, ForeignKey("memberships.id"), nullable=True)
    amount = Column(Float, nullable=False)
    due_date = Column(Date, nullable=False)
    paid_date = Column(Date, nullable=True)
    status = Column(String(20), default="pending")  # paid | pending | overdue
    notes = Column(String(255), nullable=True)

    user = relationship("User", foreign_keys=[user_id], back_populates="payments")
    membership = relationship("Membership", back_populates="payments")


class Attendance(Base):
    __tablename__ = "attendances"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    check_in = Column(DateTime, nullable=False, default=datetime.utcnow)
    check_out = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="attendances")

    @property
    def duration(self):
        if self.check_out:
            diff = self.check_out - self.check_in
            h, rem = divmod(int(diff.total_seconds()), 3600)
            return f"{h}h {rem // 60}m"
        return "In progress"


class WeightLog(Base):
    __tablename__ = "weight_logs"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    weight = Column(Float, nullable=False)
    logged_at = Column(DateTime, default=datetime.utcnow)
    notes = Column(String(255), nullable=True)

    user = relationship("User", back_populates="weight_logs")


class Equipment(Base):
    __tablename__ = "equipment"

    id         = Column(Integer, primary_key=True)
    name       = Column(String(150), nullable=False)
    category   = Column(String(50),  nullable=False)   # Machines | Cardio | Free Weights | Accessories
    brand      = Column(String(100), nullable=True)
    model_name = Column(String(100), nullable=True)
    spec       = Column(String(200), nullable=True)
    units      = Column(Integer, default=1)
    status     = Column(String(30),  default="Operational")  # Operational | Maintenance | Retired
    created_at = Column(DateTime, default=datetime.utcnow)


class TrainerProfile(Base):
    """Extra profile fields for trainer users (avoids altering the shared users table)."""
    __tablename__ = "trainer_profiles"

    id               = Column(Integer, primary_key=True)
    user_id          = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    specialisation   = Column(String(150), nullable=True)
    certification    = Column(String(100), nullable=True)
    experience_years = Column(Integer,     nullable=True)
    max_capacity     = Column(Integer,     default=100)

    user = relationship("User", back_populates="trainer_profile")


class MemberPremium(Base):
    """Premium subscription for members (₹200/month unlock)."""
    __tablename__ = "member_premium"

    id           = Column(Integer, primary_key=True)
    user_id      = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    valid_until  = Column(Date, nullable=True)   # None = indefinite
    activated_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="premium_sub")


class WorkoutTemplate(Base):
    """Pre-built workout programs a trainer can apply to any client."""
    __tablename__ = "workout_templates"

    id          = Column(Integer, primary_key=True)
    name        = Column(String(150), nullable=False)
    description = Column(String(300), nullable=True)
    category    = Column(String(50),  nullable=True)  # Strength | Hypertrophy | Fat Loss | General | Cardio
    created_by  = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at  = Column(DateTime, default=datetime.utcnow)

    exercises = relationship(
        "WorkoutTemplateExercise", back_populates="template",
        cascade="all, delete-orphan",
        order_by="WorkoutTemplateExercise.order_index",
    )


class WorkoutTemplateExercise(Base):
    __tablename__ = "workout_template_exercises"

    id                = Column(Integer, primary_key=True)
    template_id       = Column(Integer, ForeignKey("workout_templates.id"), nullable=False)
    day_label         = Column(String(20),  nullable=False)
    day_focus         = Column(String(100), nullable=True)
    exercise_name     = Column(String(100), nullable=False)
    sets              = Column(Integer,     nullable=True)
    reps              = Column(String(30),  nullable=True)
    weight_prescribed = Column(String(30),  nullable=True)
    rest_seconds      = Column(Integer,     nullable=True)
    notes             = Column(Text,        nullable=True)
    order_index       = Column(Integer,     default=0)

    template = relationship("WorkoutTemplate", back_populates="exercises")


class ExercisePlan(Base):
    """One row per exercise. day_label groups them (e.g. 'Day 1', 'Day 2')."""
    __tablename__ = "exercise_plans"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    trainer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    day_label = Column(String(20), nullable=False)   # "Day 1", "Day 2" …
    day_focus = Column(String(100), nullable=True)   # "Chest & Triceps"
    exercise_name = Column(String(100), nullable=False)
    sets = Column(Integer, nullable=True)
    reps = Column(String(30), nullable=True)         # "12-15"
    weight_prescribed = Column(String(30), nullable=True)  # "20 kg"
    rest_seconds = Column(Integer, nullable=True)
    notes = Column(Text, nullable=True)
    order_index = Column(Integer, default=0)

    client = relationship("User", foreign_keys=[client_id], back_populates="exercise_plans")
    trainer = relationship("User", foreign_keys=[trainer_id])


class Alert(Base):
    """Automated system alerts for attendance, payments, and membership events."""
    __tablename__ = "alerts"

    id            = Column(Integer, primary_key=True)
    alert_type    = Column(String(50), nullable=False)   # absence | membership_expiry | payment_overdue | payment_due | general
    severity      = Column(String(20), default="info")   # info | warning | danger
    message       = Column(String(500), nullable=False)
    target_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # member affected
    created_at    = Column(DateTime, default=datetime.utcnow)
    is_dismissed  = Column(Boolean, default=False)

    target_user = relationship("User", foreign_keys=[target_user_id])


class DietLog(Base):
    """Daily nutrition log per member (1 row = 1 meal/entry)."""
    __tablename__ = "diet_logs"

    id         = Column(Integer, primary_key=True)
    user_id    = Column(Integer, ForeignKey("users.id"), nullable=False)
    date       = Column(Date, nullable=False)
    meal_type  = Column(String(20), default="general")   # breakfast | lunch | dinner | snack | general
    protein_g  = Column(Float, nullable=True)
    carbs_g    = Column(Float, nullable=True)
    fat_g      = Column(Float, nullable=True)
    calories   = Column(Float, nullable=True)
    water_ml   = Column(Float, nullable=True)
    notes      = Column(String(300), nullable=True)
    logged_at  = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="diet_logs")


class WorkoutSession(Base):
    """One completed (or in-progress) workout session per member."""
    __tablename__ = "workout_sessions"

    id              = Column(Integer, primary_key=True)
    member_id       = Column(Integer, ForeignKey("users.id"), nullable=False)
    trainer_id      = Column(Integer, ForeignKey("users.id"), nullable=True)
    date            = Column(Date, default=date.today, nullable=False)
    duration_min    = Column(Integer, nullable=True)
    total_volume_kg = Column(Float, nullable=True)   # sum(actual_weight × actual_reps)
    calories_burned = Column(Float, nullable=True)
    trainer_remarks = Column(Text, nullable=True)
    is_signed_off   = Column(Boolean, default=False)
    signed_off_at   = Column(DateTime, nullable=True)
    created_at      = Column(DateTime, default=datetime.utcnow)

    member  = relationship("User", foreign_keys=[member_id], back_populates="sessions")
    trainer = relationship("User", foreign_keys=[trainer_id])
    sets    = relationship("SessionSet", back_populates="session",
                           cascade="all, delete-orphan",
                           order_by="SessionSet.set_number")


class SessionSet(Base):
    """Individual set record within a WorkoutSession."""
    __tablename__ = "session_sets"

    id                = Column(Integer, primary_key=True)
    session_id        = Column(Integer, ForeignKey("workout_sessions.id"), nullable=False)
    exercise_name     = Column(String(100), nullable=False)
    set_number        = Column(Integer, default=1)
    planned_reps      = Column(Integer, nullable=True)
    actual_reps       = Column(Integer, nullable=True)
    planned_weight_kg = Column(Float, nullable=True)
    actual_weight_kg  = Column(Float, nullable=True)
    status            = Column(String(20), default="pending")  # pending | done | failed | skipped
    notes             = Column(String(200), nullable=True)

    session = relationship("WorkoutSession", back_populates="sets")


class MemberHealthNote(Base):
    """Per-member health/injury notes visible to trainer."""
    __tablename__ = "member_health_notes"

    id         = Column(Integer, primary_key=True)
    user_id    = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    notes      = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="health_note")
