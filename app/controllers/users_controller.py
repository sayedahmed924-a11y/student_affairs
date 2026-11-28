"""HTTP controller for login, current user, and user administration."""
from fastapi import APIRouter, Depends, Form, HTTPException
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..schemas.user import UserCreate, UserUpdate
from ..services.user_service import login, list_users, create_user, update_user, UserServiceError
from .dependencies import current_user, require_admin

router = APIRouter()

def _run(operation, *args):
    try:
        return operation(*args)
    except UserServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

@router.post("/api/login")
def login_endpoint(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    return _run(login, db, username, password)

@router.get("/api/me")
def me_endpoint(user: User = Depends(current_user)):
    return {"username": user.username, "display_name": user.display_name, "role": user.role}

@router.get("/api/users")
def list_users_endpoint(db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return _run(list_users, db)

@router.post("/api/users", status_code=201)
def create_user_endpoint(data: UserCreate, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return _run(create_user, db, data, user)

@router.patch("/api/users/{user_id}")
def update_user_endpoint(user_id: int, data: UserUpdate, db: Session = Depends(get_db),
                         user: User = Depends(require_admin)):
    return _run(update_user, db, user_id, data, user)
