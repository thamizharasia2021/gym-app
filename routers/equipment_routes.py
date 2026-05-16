import csv
import io

from fastapi import APIRouter, Request, Form, Depends, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from shared_templates import templates as _shared_tmpl
from sqlalchemy.orm import Session

from database import get_db
from models import Equipment
from auth import get_current_user

router = APIRouter(prefix="/owner/equipment")
templates = _shared_tmpl

CATEGORIES = ["Machines", "Cardio", "Free Weights", "Accessories"]
STATUS_OPTIONS = ["Operational", "Maintenance", "Retired"]


def _require_owner(request: Request, db: Session):
    user = get_current_user(request, db)
    if not user or user.role != "owner":
        return None
    return user


# ─────────────────────────────────────────────
# LIST
# ─────────────────────────────────────────────
@router.get("", response_class=HTMLResponse)
async def equipment_list(request: Request, category: str = "Machines", db: Session = Depends(get_db)):
    owner = _require_owner(request, db)
    if not owner:
        return RedirectResponse("/login")

    items = db.query(Equipment).filter(Equipment.category == category).order_by(Equipment.name).all()
    counts = {
        cat: db.query(Equipment).filter(Equipment.category == cat).count()
        for cat in CATEGORIES
    }
    total = db.query(Equipment).count()

    return templates.TemplateResponse("owner/equipment.html", {
        "request": request, "user": owner,
        "items": items, "current_category": category,
        "categories": CATEGORIES, "counts": counts, "total": total,
        "msg": request.query_params.get("msg"),
        "err": request.query_params.get("err"),
    })


# ─────────────────────────────────────────────
# ADD
# ─────────────────────────────────────────────
@router.get("/new", response_class=HTMLResponse)
async def new_equipment_form(request: Request, db: Session = Depends(get_db)):
    owner = _require_owner(request, db)
    if not owner:
        return RedirectResponse("/login")
    return templates.TemplateResponse("owner/equipment_form.html", {
        "request": request, "user": owner,
        "item": None, "categories": CATEGORIES, "status_options": STATUS_OPTIONS,
    })


@router.post("/new")
async def create_equipment(
    request: Request,
    name: str       = Form(...),
    category: str   = Form(...),
    brand: str      = Form(""),
    model_name: str = Form(""),
    spec: str       = Form(""),
    units: int      = Form(1),
    status: str     = Form("Operational"),
    db: Session     = Depends(get_db),
):
    owner = _require_owner(request, db)
    if not owner:
        return RedirectResponse("/login")

    db.add(Equipment(
        name=name, category=category,
        brand=brand or None, model_name=model_name or None,
        spec=spec or None, units=units, status=status,
    ))
    db.commit()
    return RedirectResponse(f"/owner/equipment?category={category}&msg={name}+added", status_code=302)


# ─────────────────────────────────────────────
# EDIT
# ─────────────────────────────────────────────
@router.get("/{item_id}/edit", response_class=HTMLResponse)
async def edit_equipment_form(item_id: int, request: Request, db: Session = Depends(get_db)):
    owner = _require_owner(request, db)
    if not owner:
        return RedirectResponse("/login")
    item = db.query(Equipment).filter(Equipment.id == item_id).first()
    if not item:
        return RedirectResponse("/owner/equipment?err=Not+found")
    return templates.TemplateResponse("owner/equipment_form.html", {
        "request": request, "user": owner,
        "item": item, "categories": CATEGORIES, "status_options": STATUS_OPTIONS,
    })


@router.post("/{item_id}/edit")
async def update_equipment(
    item_id: int,
    request: Request,
    name: str       = Form(...),
    category: str   = Form(...),
    brand: str      = Form(""),
    model_name: str = Form(""),
    spec: str       = Form(""),
    units: int      = Form(1),
    status: str     = Form("Operational"),
    db: Session     = Depends(get_db),
):
    owner = _require_owner(request, db)
    if not owner:
        return RedirectResponse("/login")
    item = db.query(Equipment).filter(Equipment.id == item_id).first()
    if item:
        item.name = name
        item.category = category
        item.brand = brand or None
        item.model_name = model_name or None
        item.spec = spec or None
        item.units = units
        item.status = status
        db.commit()
    return RedirectResponse(f"/owner/equipment?category={category}&msg={name}+updated", status_code=302)


# ─────────────────────────────────────────────
# DELETE
# ─────────────────────────────────────────────
@router.post("/{item_id}/delete")
async def delete_equipment(item_id: int, request: Request, db: Session = Depends(get_db)):
    owner = _require_owner(request, db)
    if not owner:
        return RedirectResponse("/login")
    item = db.query(Equipment).filter(Equipment.id == item_id).first()
    cat = item.category if item else "Machines"
    if item:
        db.delete(item)
        db.commit()
    return RedirectResponse(f"/owner/equipment?category={cat}&msg=Item+removed", status_code=302)
