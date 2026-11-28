"""HTTP controller for department management."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..schemas.department import DepartmentCreate, DepartmentUpdate
from ..services.department_service import (list_departments, create_department,
    update_department, DepartmentServiceError)
from .dependencies import current_user, require_admin

router = APIRouter()

def _run(operation, *args):
    try:
        return operation(*args)
    except DepartmentServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

@router.get("/api/departments")
def list_departments_endpoint(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _run(list_departments, db)

@router.post("/api/departments", status_code=201)
def create_department_endpoint(data: DepartmentCreate, db: Session = Depends(get_db),
                               user: User = Depends(require_admin)):
    return _run(create_department, db, data, user)

@router.patch("/api/departments/{department_id}")
def update_department_endpoint(department_id: int, data: DepartmentUpdate,
        db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return _run(update_department, db, department_id, data, user)
