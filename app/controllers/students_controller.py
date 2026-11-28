"""HTTP controller for student management endpoints."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..schemas.student import StudentCreate, StudentUpdate, Stage, StudentStatus
from ..services.student_service import (list_students, create_student, get_student,
    update_student, StudentServiceError)
from .dependencies import current_user, require_registrar

router = APIRouter()

def _run(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except StudentServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

@router.get("/api/students")
def list_students_endpoint(q: str | None = Query(default=None, max_length=120),
        stage: Stage | None = None, status: StudentStatus | None = None,
        department_id: int | None = None, page: int = Query(default=1, ge=1),
        page_size: int = Query(default=25, ge=1, le=100), db: Session = Depends(get_db),
        user: User = Depends(current_user)):
    if user.role == "registrar":
        department_id = user.department_id
    return _run(list_students, db, q=q, stage=stage, status=status,
                department_id=department_id, page=page, page_size=page_size)

@router.post("/api/students", status_code=201)
def create_student_endpoint(data: StudentCreate, db: Session = Depends(get_db),
                            user: User = Depends(require_registrar)):
    return _run(create_student, db, data, user)

@router.get("/api/students/{student_id}")
def get_student_endpoint(student_id: int, db: Session = Depends(get_db),
                         user: User = Depends(current_user)):
    return _run(get_student, db, student_id, user)

@router.put("/api/students/{student_id}")
def update_student_endpoint(student_id: int, data: StudentUpdate,
        db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    return _run(update_student, db, student_id, data, user)
