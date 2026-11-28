"""HTTP endpoints for secured reports, search, and CSV export."""
import csv
import io
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..services.report_service import (report_summary, report_students,
    report_export_rows, ReportServiceError)
from .dependencies import current_user

router = APIRouter()

def _run(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except ReportServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

def _filters(q, university_number, stage, status, department_id, academic_year, created_from, created_to):
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="تاريخ البداية يجب ألا يتجاوز تاريخ النهاية")
    return dict(q=q, university_number=university_number, stage=stage, status=status,
                department_id=department_id, academic_year=academic_year,
                created_from=created_from, created_to=created_to)

@router.get("/api/reports/summary")
def summary_endpoint(q: str | None = Query(None, max_length=120),
        university_number: str | None = Query(None, max_length=50),
        stage: str | None = Query(None, pattern="^(preparatory|department)$"),
        status: str | None = Query(None, pattern="^(active|suspended|withdrawn|graduated|dismissed)$"),
        department_id: int | None = Query(None, ge=1),
        academic_year: str | None = Query(None, max_length=20),
        created_from: date | None = None, created_to: date | None = None,
        db: Session = Depends(get_db), user: User = Depends(current_user)):
    filters = _filters(q, university_number, stage, status, department_id, academic_year, created_from, created_to)
    return _run(report_summary, db, user, **filters)

@router.get("/api/reports/students")
def students_endpoint(q: str | None = Query(None, max_length=120),
        university_number: str | None = Query(None, max_length=50),
        stage: str | None = Query(None, pattern="^(preparatory|department)$"),
        status: str | None = Query(None, pattern="^(active|suspended|withdrawn|graduated|dismissed)$"),
        department_id: int | None = Query(None, ge=1),
        academic_year: str | None = Query(None, max_length=20),
        created_from: date | None = None, created_to: date | None = None,
        page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
        db: Session = Depends(get_db), user: User = Depends(current_user)):
    filters = _filters(q, university_number, stage, status, department_id, academic_year, created_from, created_to)
    return _run(report_students, db, user, page=page, page_size=page_size, **filters)

@router.get("/api/reports/export.csv")
def export_endpoint(q: str | None = Query(None, max_length=120),
        university_number: str | None = Query(None, max_length=50),
        stage: str | None = Query(None, pattern="^(preparatory|department)$"),
        status: str | None = Query(None, pattern="^(active|suspended|withdrawn|graduated|dismissed)$"),
        department_id: int | None = Query(None, ge=1),
        academic_year: str | None = Query(None, max_length=20),
        created_from: date | None = None, created_to: date | None = None,
        db: Session = Depends(get_db), user: User = Depends(current_user)):
    filters = _filters(q, university_number, stage, status, department_id, academic_year, created_from, created_to)
    rows = _run(report_export_rows, db, user, **filters)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["الرقم الجامعي", "اسم الطالب", "المرحلة", "القسم", "العام الدراسي", "الحالة", "تاريخ التسجيل"])
    labels = {"preparatory": "إعدادي", "department": "قسم", "active": "مقيد", "suspended": "موقوف", "withdrawn": "منسحب", "graduated": "خريج", "dismissed": "مفصول"}
    def safe(value):
        value = "" if value is None else str(value)
        return "'" + value if value.startswith(("=", "+", "-", "@")) else value
    for row in rows:
        writer.writerow([safe(row["university_number"]), safe(row["full_name"]), labels.get(row["academic_stage"], row["academic_stage"]),
                         safe(row["department_name"]), safe(row["academic_year"]), labels.get(row["student_status"], row["student_status"]),
                         row["created_at"].strftime("%Y-%m-%d %H:%M") if row["created_at"] else ""])
    content = "\\ufeff" + output.getvalue()
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="students_report.csv"'})
