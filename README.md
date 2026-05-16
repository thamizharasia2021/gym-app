# tarvos.fit — Gym Management System

A full-featured gym management web application built with FastAPI, SQLAlchemy, and Jinja2. Black and red dark theme. Role-based access for owner, manager, trainer, and member.

---

## Features

### Owner
- Dashboard with KPIs: total members, retention rate, monthly revenue, in-gym count, expiring memberships
- Add / edit / delete members and trainers
- CSV bulk import for members and trainers
- Manual attendance check-in/out for any member
- Membership plans with offer packages (1m, 2m offer, 3m, 4m offer, 6m, 12m, PT)
- Payment tracking — paid, pending, overdue
- Manager account management
- Equipment inventory
- Trainer performance table with session sign-off counts
- Active plan distribution breakdown

### Manager
- Live attendance monitor
- Member list with risk levels and membership status
- Alert centre — absence, membership expiry, overdue payments
- Manager self check-in/out
- Manual member check-in/out

### Trainer
- Dashboard with client metrics and high-risk alerts
- **Live Floor view** — see all clients currently in gym in real time
- **Analytics** — 30-day attendance ranking, 4-week weekly progress per client, session sign-off chart
- Full client profile — weight progress, attendance history, recent sessions
- **Session sign-off** — record sets, reps, weight, trainer remarks; auto-calculates total volume
- **Diet log per client** — log macros (protein, carbs, fat, calories, water) by meal type; 14-day summary
- **Health/injury notes** per client
- Workout plan builder (day-by-day, exercise library with 100+ exercises)
- Workout template library — create reusable programs and apply to any client
- Trainer own attendance check-in/out with manual backdating

### Member / PT Client
- Dashboard with membership status, payment alerts, attendance streak, day-streak badge
- Self check-in/out
- Workout plan view (assigned by trainer)
- Weight logging with progress chart
- **Calorie calculator** — MET-based workout burn + TDEE (Mifflin-St Jeor) — free for all members
- **Diet log** — daily macro tracking with calorie trend chart *(Premium)*
- **Progress page** — weight chart, session history, volume trend, body stats *(Premium)*
- **Premium Analytics** — weekly consistency score, best day/time, month-over-month comparison, goal tracker *(₹200/month)*
- Payment history

### Automated Alerts
Generated live (no cron needed) for managers and owners:
- Member absent ≥ 14 days (warning) or ≥ 21 days (danger)
- Membership expiring within 7 days (warning) or 3 days (danger)
- No active membership (danger)
- Payment overdue (danger) or due within 5 days (warning)

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | FastAPI 0.111 |
| ORM | SQLAlchemy 2.0 (SQLite) |
| Templates | Jinja2 3.1 |
| Auth | JWT cookies (python-jose + bcrypt) |
| Charts | Chart.js 4.4 |
| UI | Bootstrap 5.3 + Bootstrap Icons |
| Server | Uvicorn |
| Container | Docker + Docker Compose |

---

## Project Structure

```
gym_app/
├── main.py                  # App entry point, startup migrations, seeding
├── models.py                # SQLAlchemy models
├── database.py              # Engine + session
├── auth.py                  # JWT helpers
├── analytics.py             # Dropout risk, trainer metrics, slot analytics
├── shared_templates.py      # Jinja2 instance with IST filters
├── utils.py                 # IST helpers, auto-close sessions
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── routers/
│   ├── auth_routes.py       # Login / logout
│   ├── owner_routes.py      # Owner CRUD, payments, equipment
│   ├── manager_routes.py    # Live attendance, alerts
│   ├── trainer_routes.py    # Clients, sessions, diet, floor
│   ├── member_routes.py     # Dashboard, diet, progress, calorie calc
│   └── equipment_routes.py  # Equipment inventory
├── templates/
│   ├── base.html            # Sidebar layout
│   ├── owner/
│   ├── manager/
│   ├── trainer/
│   └── member/
└── static/
    ├── css/style.css        # Dark theme (black/crimson)
    └── logo.png
```

---

## Quick Start

### Run with Docker (recommended)

```bash
git clone <your-repo-url>
cd gym_app
docker compose up --build -d
```

Open **http://localhost:8000**

To stop:
```bash
docker compose down
```

Data is stored in the `gym_data` Docker volume — persists across restarts.

### Run without Docker

Requires Python 3.11+

```bash
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

---

## Default Login

| Role | Phone | Password |
|---|---|---|
| Owner | `9999999999` | `owner@123` |

Create trainers, managers, and members from the owner dashboard after first login.

---

## Membership Plans

| Code | Duration | Default Fee | Type |
|---|---|---|---|
| 1m | 30 days | ₹1,500 | Regular |
| 2m | 60 days | ₹2,800 | Offer |
| 3m | 90 days | ₹4,000 | Regular |
| 4m | 120 days | ₹5,200 | Offer |
| 6m | 180 days | ₹7,500 | Regular |
| 12m | 365 days | ₹13,000 | Regular |
| pt | 30 days | ₹5,000 | Personal Training |

Fees are editable per member at registration time.

---

## Deployment

### Fly.io (free tier — recommended)

```bash
curl -L https://fly.io/install.sh | sh
fly auth signup
fly launch          # detects Dockerfile automatically
fly volumes create gym_data --size 1
fly deploy
```

Add to `fly.toml`:
```toml
[mounts]
  source = "gym_data"
  destination = "/data"
```

### Render.com (easiest setup)

1. Push to GitHub
2. New Web Service → connect repo
3. Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
4. Add a persistent disk at `/data` (paid tier) to keep database across deploys

### Oracle Cloud Always Free (permanent free VPS)

```bash
# On the Oracle VM after SSH
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker ubuntu && newgrp docker
git clone <your-repo-url> gym_app
cd gym_app
docker compose up --build -d
```

Open port 8000 in the Oracle Security List (Ingress Rules → TCP 8000).

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | `change-me` | JWT signing secret — **change before going live** |

Set in `docker-compose.yml`:
```yaml
environment:
  - SECRET_KEY=your-long-random-string
```

Generate a secure key:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

---

## Database

SQLite file at `/data/gym.db` (inside Docker volume).

Schema migrations run automatically on startup via `_migrate_schema()` in `main.py` — safe to restart without data loss.

To back up the database:
```bash
docker cp gymtrack_app:/data/gym.db ./gym_backup_$(date +%Y%m%d).db
```

---

## Premium Membership (for members)

Members can self-activate premium analytics for ₹200/month from their dashboard. Premium unlocks:

- Diet log with macro tracking and calorie trend chart
- Progress page with session history and volume chart
- Weekly consistency score, best day/time analysis
- Month-over-month attendance comparison
- Monthly goal tracker

---

## License

Private — tarvos.fit. All rights reserved.
