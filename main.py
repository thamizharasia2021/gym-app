from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from database import engine, Base, SessionLocal
from routers import auth_routes, owner_routes, trainer_routes, member_routes
from routers import equipment_routes, manager_routes
from shared_templates import templates  # shared instance with IST filters

app = FastAPI(title="GymTrack")

# Static files & templates
app.mount("/static", StaticFiles(directory="static"), name="static")

# Include routers
app.include_router(auth_routes.router)
app.include_router(owner_routes.router)
app.include_router(manager_routes.router)
app.include_router(trainer_routes.router)
app.include_router(member_routes.router)
app.include_router(equipment_routes.router)


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)
    _migrate_schema()
    _seed_owner()
    _seed_equipment()
    _seed_workout_templates()


def _migrate_schema():
    """Add columns that were introduced after the initial schema was created."""
    from sqlalchemy import text
    with engine.connect() as conn:
        # Discover existing columns in each table
        def _cols(table: str) -> set:
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            return {r[1] for r in rows}

        users_cols = _cols("users")
        new_user_cols = {
            "email":        "VARCHAR(150)",
            "gender":       "VARCHAR(10)",
            "joining_date": "DATE",
        }
        for col, typ in new_user_cols.items():
            if col not in users_cols:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN {col} {typ}"))
                print(f"✅ Migration: added users.{col}")

        # alerts table is created by create_all above (new table), no ALTER needed
        conn.commit()


def _seed_owner():
    from models import User
    from auth import hash_password
    db: Session = SessionLocal()
    try:
        if not db.query(User).filter(User.role == "owner").first():
            owner = User(
                name="Gym Owner",
                phone="9999999999",
                password_hash=hash_password("owner@123"),
                role="owner",
            )
            db.add(owner)
            db.commit()
            print("✅ Default owner created  →  phone: 9999999999  |  password: owner@123")
    finally:
        db.close()


def _seed_equipment():
    from models import Equipment
    db: Session = SessionLocal()
    try:
        if db.query(Equipment).count() > 0:
            return  # Already seeded

        seed = [
            # ── MACHINES ──
            ("Chest Press Machine",            "Machines",     "Technogym",       "PS300",        "Stack 10–100kg",              1,  "Operational"),
            ("Incline Chest Press Machine",    "Machines",     "Life Fitness",    "IC200",        "Stack 10–80kg",               1,  "Operational"),
            ("Decline Chest Press Machine",    "Machines",     "Precor",          "DSP",          "Stack 10–80kg",               1,  "Operational"),
            ("Pec Deck / Butterfly Machine",   "Machines",     "Precor",          "DSL",          "Stack 10–80kg",               1,  "Maintenance"),
            ("Cable Crossover Machine",        "Machines",     "Body-Solid",      "GCCO",         "Dual stack 2×70kg",           1,  "Operational"),
            ("Functional Trainer (Dual Cable)","Machines",     "Technogym",       "UNITY",        "Dual stack 2×80kg",           1,  "Operational"),
            ("Shoulder Press Machine",         "Machines",     "Technogym",       "PS400",        "Stack 5–80kg",                1,  "Operational"),
            ("Lateral Raise Machine",          "Machines",     "Life Fitness",    "SL21",         "Stack 5–60kg",                1,  "Operational"),
            ("Rear Delt Fly Machine",          "Machines",     "Cybex",           "VR3",          "Stack 5–60kg",                1,  "Operational"),
            ("Lat Pulldown Machine",           "Machines",     "Life Fitness",    "SL30",         "Stack 10–90kg",               2,  "Operational"),
            ("Seated Row Machine",             "Machines",     "Technogym",       "SL40",         "Stack 10–90kg",               1,  "Operational"),
            ("T-Bar Row Machine",              "Machines",     "Body-Solid",      "GLPH1100",     "Plate loaded",                1,  "Operational"),
            ("Back Extension Machine",         "Machines",     "BodyCraft",       "F670",         "Bodyweight + plate",          1,  "Operational"),
            ("Leg Press Machine",              "Machines",     "Hammer Strength", "ISO",          "Plate loaded",                2,  "Operational"),
            ("Leg Extension Machine",          "Machines",     "Life Fitness",    "SL11",         "Stack 10–100kg",              1,  "Operational"),
            ("Seated Leg Curl Machine",        "Machines",     "Technogym",       "SL12",         "Stack 10–90kg",               1,  "Operational"),
            ("Lying Leg Curl Machine",         "Machines",     "Precor",          "DSL11",        "Stack 10–90kg",               1,  "Operational"),
            ("Hack Squat Machine",             "Machines",     "Hammer Strength", "HCK",          "Plate loaded",                1,  "Operational"),
            ("Smith Machine",                  "Machines",     "Body-Solid",      "SR200",        "7 ft Olympic bar",            1,  "Operational"),
            ("Seated Calf Raise Machine",      "Machines",     "Life Fitness",    "SL60",         "Stack 20–100kg",              1,  "Operational"),
            ("Standing Calf Raise Machine",    "Machines",     "Body-Solid",      "GSCR349",      "Stack 20–100kg",              1,  "Operational"),
            ("Hip Abductor Machine",           "Machines",     "Cybex",           "VR1 AB",       "Stack 5–70kg",                1,  "Operational"),
            ("Hip Adductor Machine",           "Machines",     "Cybex",           "VR1 AD",       "Stack 5–70kg",                1,  "Operational"),
            ("Glute Kickback Machine",         "Machines",     "Body-Solid",      "GKBR371",      "Stack 10–70kg",               1,  "Operational"),
            ("Bicep Curl Machine",             "Machines",     "Cybex",           "VR1 BC",       "Stack 5–70kg",                1,  "Operational"),
            ("Tricep Extension Machine",       "Machines",     "Cybex",           "VR1 TE",       "Stack 5–70kg",                1,  "Operational"),
            ("Abdominal Crunch Machine",       "Machines",     "Life Fitness",    "SL70",         "Stack 5–70kg",                1,  "Operational"),
            ("Torso Rotation Machine",         "Machines",     "Life Fitness",    "SL80",         "Stack 5–60kg",                1,  "Operational"),
            ("Assisted Pull-up / Dip Machine", "Machines",     "Technogym",       "FSAU",         "Stack 10–100kg assist",       1,  "Operational"),
            ("Multi-Station / Multi-Gym",      "Machines",     "Body-Solid",      "G10B",         "Dual stack 2×72kg",           1,  "Operational"),

            # ── CARDIO ──
            ("Treadmill",                      "Cardio",       "NordicTrack",     "T9.5",         "Max 20 km/h · Incline 15%",   3,  "Operational"),
            ("Elliptical / Cross Trainer",     "Cardio",       "Precor",          "EFX 833",      "20 resistance levels",        2,  "Operational"),
            ("Stationary Upright Cycle",       "Cardio",       "Schwinn",         "AC25",         "16 resistance levels",        2,  "Operational"),
            ("Recumbent Bike",                 "Cardio",       "Life Fitness",    "95R",          "20 resistance levels",        1,  "Operational"),
            ("Spinning / Indoor Cycle",        "Cardio",       "Keiser",          "M3i",          "Magnetic resistance",         5,  "Operational"),
            ("Rowing Machine",                 "Cardio",       "Concept2",        "Model D",      "PM5 monitor",                 2,  "Operational"),
            ("Stair Climber / StepMill",       "Cardio",       "StairMaster",     "SM5",          "26 speed levels",             1,  "Operational"),
            ("Air Bike / Assault Bike",        "Cardio",       "Assault Fitness", "AirBike",      "Unlimited resistance",        2,  "Operational"),
            ("Ski Erg",                        "Cardio",       "Concept2",        "SkiErg",       "PM5 monitor",                 1,  "Operational"),
            ("Vertical Climber",               "Cardio",       "MaxiClimber",     "XL-2000",      "Adjustable stride",           1,  "Operational"),

            # ── FREE WEIGHTS ──
            ("Dumbbells Set (Hex)",            "Free Weights", "Troy",            "Rubber Hex",   "1kg – 50kg (every 1kg)",     50,  "Operational"),
            ("Olympic Barbells (20kg)",        "Free Weights", "Eleiko",          "Powerlifting", "28mm shaft · 2.2m",           4,  "Operational"),
            ("Standard Barbells (10kg)",       "Free Weights", "CAP Barbell",     "OB-86B",       "1.2m length",                 4,  "Operational"),
            ("EZ Curl Bar",                    "Free Weights", "CAP Barbell",     "OB-EZ35",      "35 lbs",                      3,  "Operational"),
            ("Trap Bar / Hex Bar",             "Free Weights", "Rogue",           "TB-2",         "56 lbs hollow",               1,  "Operational"),
            ("Iron Weight Plates",             "Free Weights", "Troy",            "Machined",     "1.25kg – 25kg",               1,  "Operational"),
            ("Bumper Plates (Rubber)",         "Free Weights", "Rogue",           "HG 2.0",       "5kg – 25kg",                  1,  "Operational"),
            ("Kettlebells",                    "Free Weights", "Reebok",          "Rubber KBs",   "4kg – 48kg",                  1,  "Operational"),
            ("Medicine Balls",                 "Free Weights", "Power Systems",   "Mega Med",     "1kg – 10kg",                  8,  "Operational"),
            ("Wall Balls",                     "Free Weights", "Rogue",           "Training Ball","4kg – 20kg",                  6,  "Operational"),
            ("Sand Bags",                      "Free Weights", "Perform Better",  "First Place",  "5kg – 30kg",                  4,  "Operational"),
            ("Slam Balls",                     "Free Weights", "Rep Fitness",     "Slam Ball",    "5kg – 25kg",                  4,  "Operational"),

            # ── ACCESSORIES ──
            ("Flat Bench",                     "Accessories",  "Body-Solid",      "GFID71",       "500 lb capacity",             4,  "Operational"),
            ("Incline / Decline Bench",        "Accessories",  "Body-Solid",      "GFID225",      "6-position incline",          2,  "Operational"),
            ("Preacher Curl Bench",            "Accessories",  "Body-Solid",      "GPCB329",      "Adjustable seat",             1,  "Operational"),
            ("Squat Rack / Power Rack",        "Accessories",  "Rogue",           "R-3",          "1,000 lb rated",              2,  "Operational"),
            ("Olympic Bench Press Station",    "Accessories",  "Hammer Strength", "OBP",          "500 lb rated",                2,  "Operational"),
            ("Pull-up Bar (Wall Mount)",       "Accessories",  "Kipping",         "WM-01",        "Multi grip",                  3,  "Operational"),
            ("Dip Bars / Parallel Bars",       "Accessories",  "Body-Solid",      "GDP23",        "300 lb rated",                2,  "Operational"),
            ("Resistance Bands",               "Accessories",  "TheraBand",       "Pro Series",   "Light / Medium / Heavy / X-Heavy", 10, "Operational"),
            ("Loop Bands",                     "Accessories",  "WODFitters",      "5-Band Set",   "5 resistance levels",         5,  "Operational"),
            ("Foam Roller",                    "Accessories",  "TriggerPoint",    "GRID 1.0",     "33cm diameter",               6,  "Operational"),
            ("Yoga / Exercise Mat",            "Accessories",  "Strauss",         "Anti-slip",    "6mm thickness",              20,  "Operational"),
            ("Stability Ball / Swiss Ball",    "Accessories",  "Gymnic",          "Plus 65",      "55cm / 65cm / 75cm",          5,  "Operational"),
            ("BOSU Ball",                      "Accessories",  "BOSU",            "Balance Trainer","65cm diameter",             3,  "Operational"),
            ("Battle Ropes",                   "Accessories",  "Onnit",           "Battle Rope",  "15m × 38mm",                  2,  "Operational"),
            ("Jump Rope / Skipping Rope",      "Accessories",  "RX Smart Gear",   "Geo",          "Adjustable length",          10,  "Operational"),
            ("Ab Wheel / Ab Roller",           "Accessories",  "SKLZ",            "Core Wheels",  "Dual wheels",                 5,  "Operational"),
            ("TRX / Suspension Trainer",       "Accessories",  "TRX",             "All-In-One",   "Door / wall mount",           4,  "Operational"),
            ("Plyo Box / Jump Box",            "Accessories",  "Rep Fitness",     "Soft Plyo",    "30cm / 45cm / 60cm",          3,  "Operational"),
            ("Landmine Attachment",            "Accessories",  "Rogue",           "Post Mount",   "Universal fit",               2,  "Operational"),
            ("Agility Ladder",                 "Accessories",  "Speed Agility",   "Flat Rung",    "8m 12-rung",                  3,  "Operational"),
            ("Cones / Markers",                "Accessories",  "Champion Sports", "9in Half Ball","Set of 50",                   1,  "Operational"),
            ("Glute Ham Developer (GHD)",      "Accessories",  "Rogue",           "GHD 2.0",      "Adjustable foot plate",       1,  "Operational"),
            ("Ankle Weights",                  "Accessories",  "BodySport",       "Velcro",       "0.5kg – 5kg",                 6,  "Operational"),
            ("Wrist Weights",                  "Accessories",  "SPRI",            "Pro",          "0.5kg – 2kg",                 4,  "Operational"),
        ]

        for row in seed:
            db.add(Equipment(
                name=row[0], category=row[1], brand=row[2],
                model_name=row[3], spec=row[4], units=row[5], status=row[6],
            ))
        db.commit()
        print(f"✅ Seeded {len(seed)} equipment items")
    finally:
        db.close()


def _seed_workout_templates():
    from models import WorkoutTemplate, WorkoutTemplateExercise
    db: Session = SessionLocal()
    try:
        if db.query(WorkoutTemplate).count() > 0:
            return

        templates_data = [
            # ── PPL – Push Pull Legs (6-day) ──
            {
                "name": "PPL – Push Pull Legs (6-Day)",
                "description": "Classic 6-day Push/Pull/Legs split for hypertrophy",
                "category": "Hypertrophy",
                "exercises": [
                    # Day 1 – Push (Chest, Shoulders, Triceps)
                    ("Day 1", "Push – Chest, Shoulders, Triceps", "Barbell Bench Press",       4, "6-8",  "60 kg",  120, None),
                    ("Day 1", "Push – Chest, Shoulders, Triceps", "Incline Dumbbell Press",    3, "10-12","30 kg",   90, None),
                    ("Day 1", "Push – Chest, Shoulders, Triceps", "Cable Crossover",           3, "12-15","15 kg",   60, "Squeeze at peak"),
                    ("Day 1", "Push – Chest, Shoulders, Triceps", "Barbell Overhead Press",    3, "8-10", "40 kg",   90, None),
                    ("Day 1", "Push – Chest, Shoulders, Triceps", "Lateral Raise",             3, "15-20","8 kg",    60, None),
                    ("Day 1", "Push – Chest, Shoulders, Triceps", "Rope Pushdown",             3, "12-15","20 kg",   60, None),
                    ("Day 1", "Push – Chest, Shoulders, Triceps", "Skull Crushers",            3, "10-12","25 kg",   75, None),
                    # Day 2 – Pull (Back, Biceps)
                    ("Day 2", "Pull – Back, Biceps",              "Deadlift",                  4, "5",    "100 kg", 180, "Brace core"),
                    ("Day 2", "Pull – Back, Biceps",              "Pull-up",                   3, "8-10", "BW",      90, None),
                    ("Day 2", "Pull – Back, Biceps",              "Seated Cable Row",           3, "10-12","60 kg",   90, "Retract scapulae"),
                    ("Day 2", "Pull – Back, Biceps",              "Lat Pulldown",              3, "12",   "55 kg",   75, None),
                    ("Day 2", "Pull – Back, Biceps",              "Face Pull",                 3, "15-20","15 kg",   60, None),
                    ("Day 2", "Pull – Back, Biceps",              "Barbell Curl",              3, "10-12","25 kg",   60, None),
                    ("Day 2", "Pull – Back, Biceps",              "Hammer Curl",               3, "12-15","14 kg",   60, None),
                    # Day 3 – Legs
                    ("Day 3", "Legs – Quads, Hamstrings, Calves", "Barbell Back Squat",        4, "6-8",  "80 kg",  180, "Break parallel"),
                    ("Day 3", "Legs – Quads, Hamstrings, Calves", "Leg Press",                 3, "10-12","120 kg",  90, None),
                    ("Day 3", "Legs – Quads, Hamstrings, Calves", "Romanian Deadlift",         3, "10-12","60 kg",   90, "Hinge at hips"),
                    ("Day 3", "Legs – Quads, Hamstrings, Calves", "Leg Extension",             3, "15",   "40 kg",   60, None),
                    ("Day 3", "Legs – Quads, Hamstrings, Calves", "Seated Leg Curl",           3, "12-15","35 kg",   60, None),
                    ("Day 3", "Legs – Quads, Hamstrings, Calves", "Standing Calf Raise",       4, "20",   "60 kg",   45, None),
                    # Day 4/5/6 repeat structure
                    ("Day 4", "Push – Chest, Shoulders, Triceps", "Incline Barbell Bench Press",3,"8-10", "50 kg",  120, None),
                    ("Day 4", "Push – Chest, Shoulders, Triceps", "Dumbbell Bench Press",      3, "12",   "28 kg",   90, None),
                    ("Day 4", "Push – Chest, Shoulders, Triceps", "Pec Deck / Butterfly",      3, "15",   "40 kg",   60, None),
                    ("Day 4", "Push – Chest, Shoulders, Triceps", "Arnold Press",              3, "10-12","20 kg",   90, None),
                    ("Day 4", "Push – Chest, Shoulders, Triceps", "Lateral Raise",             4, "15",   "8 kg",    60, "Drop set last"),
                    ("Day 4", "Push – Chest, Shoulders, Triceps", "Close-grip Bench Press",    3, "10-12","45 kg",   90, None),
                    ("Day 5", "Pull – Back, Biceps",              "Barbell Bent-over Row",     4, "6-8",  "60 kg",  120, None),
                    ("Day 5", "Pull – Back, Biceps",              "One-arm Dumbbell Row",      3, "10",   "30 kg",   90, None),
                    ("Day 5", "Pull – Back, Biceps",              "Close-grip Lat Pulldown",   3, "12",   "50 kg",   75, None),
                    ("Day 5", "Pull – Back, Biceps",              "Straight-arm Pulldown",     3, "15",   "20 kg",   60, None),
                    ("Day 5", "Pull – Back, Biceps",              "Preacher Curl",             3, "10-12","20 kg",   75, None),
                    ("Day 5", "Pull – Back, Biceps",              "Concentration Curl",        3, "12-15","12 kg",   60, None),
                    ("Day 6", "Legs – Glutes, Hamstrings, Calves","Bulgarian Split Squat",     3, "10",   "20 kg",  120, "Each leg"),
                    ("Day 6", "Legs – Glutes, Hamstrings, Calves","Hack Squat",               3, "10-12","60 kg",   90, None),
                    ("Day 6", "Legs – Glutes, Hamstrings, Calves","Barbell Hip Thrust",        4, "12",   "80 kg",   90, "Squeeze glutes"),
                    ("Day 6", "Legs – Glutes, Hamstrings, Calves","Walking Lunges",            3, "12",   "15 kg",   90, "Each leg"),
                    ("Day 6", "Legs – Glutes, Hamstrings, Calves","Seated Calf Raise",         4, "20",   "40 kg",   45, None),
                ],
            },
            # ── Upper / Lower (4-day) ──
            {
                "name": "Upper / Lower Split (4-Day)",
                "description": "4-day upper/lower split balancing strength and volume",
                "category": "Strength",
                "exercises": [
                    ("Day 1", "Upper – Strength",     "Barbell Bench Press",       4, "5",    "70 kg",  180, None),
                    ("Day 1", "Upper – Strength",     "Barbell Bent-over Row",     4, "5",    "60 kg",  180, None),
                    ("Day 1", "Upper – Strength",     "Barbell Overhead Press",    3, "6-8",  "45 kg",  120, None),
                    ("Day 1", "Upper – Strength",     "Pull-up",                   3, "6-8",  "BW",     120, None),
                    ("Day 1", "Upper – Strength",     "Barbell Curl",              2, "10",   "25 kg",   60, None),
                    ("Day 1", "Upper – Strength",     "Skull Crushers",            2, "10",   "25 kg",   60, None),
                    ("Day 2", "Lower – Strength",     "Barbell Back Squat",        4, "5",    "90 kg",  180, None),
                    ("Day 2", "Lower – Strength",     "Romanian Deadlift",         3, "8",    "70 kg",  120, None),
                    ("Day 2", "Lower – Strength",     "Leg Press",                 3, "10",   "130 kg", 120, None),
                    ("Day 2", "Lower – Strength",     "Seated Leg Curl",           3, "10",   "40 kg",   90, None),
                    ("Day 2", "Lower – Strength",     "Standing Calf Raise",       3, "15",   "70 kg",   60, None),
                    ("Day 3", "Upper – Hypertrophy",  "Incline Dumbbell Press",    4, "10-12","28 kg",   90, None),
                    ("Day 3", "Upper – Hypertrophy",  "Seated Cable Row",           4, "10-12","60 kg",   90, None),
                    ("Day 3", "Upper – Hypertrophy",  "Dumbbell Shoulder Press",   3, "12",   "20 kg",   90, None),
                    ("Day 3", "Upper – Hypertrophy",  "Lat Pulldown",              3, "12",   "55 kg",   75, None),
                    ("Day 3", "Upper – Hypertrophy",  "Lateral Raise",             3, "15",   "8 kg",    60, None),
                    ("Day 3", "Upper – Hypertrophy",  "Cable Curl",                3, "12-15","15 kg",   60, None),
                    ("Day 3", "Upper – Hypertrophy",  "Rope Pushdown",             3, "12-15","20 kg",   60, None),
                    ("Day 4", "Lower – Hypertrophy",  "Bulgarian Split Squat",     3, "10-12","18 kg",  120, "Each leg"),
                    ("Day 4", "Lower – Hypertrophy",  "Leg Press",                 4, "12-15","110 kg",  90, None),
                    ("Day 4", "Lower – Hypertrophy",  "Leg Extension",             3, "15",   "40 kg",   60, None),
                    ("Day 4", "Lower – Hypertrophy",  "Lying Leg Curl",            3, "12-15","35 kg",   60, None),
                    ("Day 4", "Lower – Hypertrophy",  "Barbell Hip Thrust",        3, "15",   "70 kg",   75, None),
                    ("Day 4", "Lower – Hypertrophy",  "Seated Calf Raise",         4, "20",   "40 kg",   45, None),
                ],
            },
            # ── Full Body 3-Day ──
            {
                "name": "Full Body 3-Day (Beginner)",
                "description": "3-day full body routine ideal for beginners",
                "category": "General",
                "exercises": [
                    ("Day 1", "Full Body A", "Barbell Back Squat",    3, "8-10", "50 kg",  120, None),
                    ("Day 1", "Full Body A", "Barbell Bench Press",   3, "8-10", "40 kg",  120, None),
                    ("Day 1", "Full Body A", "Lat Pulldown",          3, "10",   "45 kg",   90, None),
                    ("Day 1", "Full Body A", "Barbell Overhead Press",2, "10",   "30 kg",   90, None),
                    ("Day 1", "Full Body A", "Romanian Deadlift",     2, "10",   "40 kg",  120, None),
                    ("Day 1", "Full Body A", "Plank",                 3, "45s",  "BW",      60, None),
                    ("Day 2", "Full Body B", "Deadlift",              3, "6",    "70 kg",  180, None),
                    ("Day 2", "Full Body B", "Incline Dumbbell Press",3, "10-12","22 kg",   90, None),
                    ("Day 2", "Full Body B", "Seated Cable Row",       3, "10",   "50 kg",   90, None),
                    ("Day 2", "Full Body B", "Goblet Squat",          3, "12",   "20 kg",   90, None),
                    ("Day 2", "Full Body B", "Dumbbell Shoulder Press",2,"12",   "16 kg",   90, None),
                    ("Day 2", "Full Body B", "Hanging Leg Raises",    3, "12",   "BW",      60, None),
                    ("Day 3", "Full Body C", "Barbell Back Squat",    3, "10",   "52 kg",  120, "Progressive overload"),
                    ("Day 3", "Full Body C", "Pull-up",               3, "6-8",  "BW",     120, "Assisted if needed"),
                    ("Day 3", "Full Body C", "Dumbbell Bench Press",  3, "10-12","22 kg",   90, None),
                    ("Day 3", "Full Body C", "Barbell Hip Thrust",    3, "12",   "50 kg",   90, None),
                    ("Day 3", "Full Body C", "Lateral Raise",         3, "15",   "6 kg",    60, None),
                    ("Day 3", "Full Body C", "Russian Twists",        3, "20",   "8 kg",    60, None),
                ],
            },
            # ── 5-Day Bro Split ──
            {
                "name": "5-Day Bro Split (Intermediate)",
                "description": "Classic 5-day muscle-group split for intermediate lifters",
                "category": "Hypertrophy",
                "exercises": [
                    ("Day 1", "Chest Day",          "Barbell Bench Press",     4, "8-10", "65 kg",  120, None),
                    ("Day 1", "Chest Day",          "Incline Dumbbell Press",  4, "10-12","28 kg",   90, None),
                    ("Day 1", "Chest Day",          "Decline Barbell Bench Press",3,"10", "55 kg",   90, None),
                    ("Day 1", "Chest Day",          "Dumbbell Flyes",          3, "12-15","16 kg",   75, "Slight bend in elbows"),
                    ("Day 1", "Chest Day",          "Cable Crossover",         3, "15",   "12 kg",   60, None),
                    ("Day 1", "Chest Day",          "Push-ups",                3, "failure","BW",    60, "Finisher"),
                    ("Day 2", "Back Day",           "Deadlift",                4, "6",    "100 kg", 180, None),
                    ("Day 2", "Back Day",           "Barbell Bent-over Row",   4, "8-10", "65 kg",  120, None),
                    ("Day 2", "Back Day",           "Pull-up",                 3, "8-10", "BW",     120, None),
                    ("Day 2", "Back Day",           "Lat Pulldown",            3, "12",   "55 kg",   90, None),
                    ("Day 2", "Back Day",           "One-arm Dumbbell Row",    3, "10-12","32 kg",   90, None),
                    ("Day 2", "Back Day",           "Hyperextension / Back Extension",3,"15","BW",  60, None),
                    ("Day 3", "Shoulder Day",       "Barbell Overhead Press",  4, "8",    "50 kg",  120, None),
                    ("Day 3", "Shoulder Day",       "Dumbbell Lateral Raise",  4, "15",   "9 kg",    60, None),
                    ("Day 3", "Shoulder Day",       "Rear Delt Fly",           3, "15",   "10 kg",   60, None),
                    ("Day 3", "Shoulder Day",       "Arnold Press",            3, "10-12","20 kg",   90, None),
                    ("Day 3", "Shoulder Day",       "Upright Row",             3, "12",   "35 kg",   75, None),
                    ("Day 3", "Shoulder Day",       "Barbell Shrugs",          4, "15",   "70 kg",   60, None),
                    ("Day 4", "Arm Day",            "Barbell Curl",            4, "10",   "30 kg",   75, None),
                    ("Day 4", "Arm Day",            "Hammer Curl",             3, "12",   "16 kg",   60, None),
                    ("Day 4", "Arm Day",            "Preacher Curl",           3, "10-12","20 kg",   75, None),
                    ("Day 4", "Arm Day",            "Skull Crushers",          4, "10",   "30 kg",   75, None),
                    ("Day 4", "Arm Day",            "Rope Pushdown",           3, "12-15","22 kg",   60, None),
                    ("Day 4", "Arm Day",            "Overhead Tricep Extension",3,"12",   "22 kg",   75, None),
                    ("Day 5", "Leg Day",            "Barbell Back Squat",      5, "8",    "85 kg",  180, None),
                    ("Day 5", "Leg Day",            "Leg Press",               4, "10-12","130 kg",  90, None),
                    ("Day 5", "Leg Day",            "Romanian Deadlift",       3, "10",   "65 kg",  120, None),
                    ("Day 5", "Leg Day",            "Leg Extension",           3, "15",   "45 kg",   60, None),
                    ("Day 5", "Leg Day",            "Seated Leg Curl",         3, "12-15","40 kg",   60, None),
                    ("Day 5", "Leg Day",            "Standing Calf Raise",     5, "20",   "65 kg",   45, None),
                ],
            },
            # ── Fat Loss HIIT Circuit ──
            {
                "name": "Fat Loss – HIIT Circuit (3-Day)",
                "description": "High intensity circuit training for fat loss and conditioning",
                "category": "Fat Loss",
                "exercises": [
                    ("Day 1", "HIIT Circuit A",  "Burpees",        4, "15",    "BW",  30, "30s work / 15s rest"),
                    ("Day 1", "HIIT Circuit A",  "Jump Squats",    4, "20",    "BW",  30, None),
                    ("Day 1", "HIIT Circuit A",  "Mountain Climbers",4,"30",   "BW",  30, None),
                    ("Day 1", "HIIT Circuit A",  "Battle Ropes",   4, "30s",   "BW",  30, None),
                    ("Day 1", "HIIT Circuit A",  "Box Jumps",      4, "12",    "BW",  45, None),
                    ("Day 1", "HIIT Circuit A",  "Jump Rope",      4, "60s",   "BW",  30, None),
                    ("Day 2", "Strength + Cardio","Barbell Back Squat",3,"12", "50 kg",90, None),
                    ("Day 2", "Strength + Cardio","Dumbbell Bench Press",3,"12","22 kg",90,None),
                    ("Day 2", "Strength + Cardio","Seated Cable Row",3,"12",   "50 kg",90, None),
                    ("Day 2", "Strength + Cardio","Treadmill Run",  1, "20 min","Level 8",0,"Moderate pace"),
                    ("Day 2", "Strength + Cardio","Plank",          3, "60s",   "BW",  60, None),
                    ("Day 3", "HIIT Circuit B",   "High Knees",     4, "40",    "BW",  30, None),
                    ("Day 3", "HIIT Circuit B",   "Kettlebell Swing",4,"20",   "16 kg",45, None),
                    ("Day 3", "HIIT Circuit B",   "Bicycle Crunches",4,"30",   "BW",  30, None),
                    ("Day 3", "HIIT Circuit B",   "Sprint Intervals",6,"30s",  "BW",  90, "All-out effort"),
                    ("Day 3", "HIIT Circuit B",   "Rowing Machine",  1,"15 min","Level 6",0,"Steady state"),
                ],
            },
        ]

        idx = 0
        for td in templates_data:
            tmpl = WorkoutTemplate(
                name=td["name"], description=td["description"],
                category=td["category"], created_by=None,
            )
            db.add(tmpl)
            db.flush()
            for i, ex in enumerate(td["exercises"]):
                db.add(WorkoutTemplateExercise(
                    template_id=tmpl.id,
                    day_label=ex[0], day_focus=ex[1], exercise_name=ex[2],
                    sets=ex[3], reps=ex[4], weight_prescribed=ex[5],
                    rest_seconds=ex[6], notes=ex[7], order_index=i,
                ))
        db.commit()
        print(f"✅ Seeded {len(templates_data)} workout templates")
    finally:
        db.close()


@app.get("/")
async def root():
    return RedirectResponse("/login")
