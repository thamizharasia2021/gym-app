from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from shared_templates import templates as _shared_tmpl
from sqlalchemy.orm import Session

from database import get_db
from models import User
from auth import verify_password, create_token, get_current_user, COOKIE_NAME

router = APIRouter()
templates = _shared_tmpl


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    user = get_current_user(request, next(get_db()))
    if user:
        return _role_redirect(user.role)
    return templates.TemplateResponse("login.html", {"request": request})


@router.post("/login")
async def login(
    request: Request,
    phone: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.phone == phone).first()
    if not user or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(
            "login.html", {"request": request, "error": "Invalid phone number or password."}
        )
    if not user.is_active:
        return templates.TemplateResponse(
            "login.html", {"request": request, "error": "Account is deactivated. Contact the gym."}
        )
    token = create_token(user.id, user.role)
    response = _role_redirect(user.role)
    response.set_cookie(
        key=COOKIE_NAME, value=token,
        httponly=True, samesite="lax", max_age=86400
    )
    return response


@router.get("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=302)
    response.delete_cookie(COOKIE_NAME)
    return response


def _role_redirect(role: str) -> RedirectResponse:
    destinations = {
        "owner":    "/owner/dashboard",
        "manager":  "/manager/dashboard",
        "trainer":  "/trainer/dashboard",
        "member":   "/member/dashboard",
        "pt_client":"/member/dashboard",
    }
    return RedirectResponse(destinations.get(role, "/login"), status_code=302)
