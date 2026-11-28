"""Report use cases: summary cards, department breakdowns, and export rows."""
from datetime import date
from sqlalchemy.orm import Session
from ..models import User
from ..repositories.report_repository import repository
from .student_mapper import student_dict

class ReportServiceError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code, self.detail = status_code, detail
        super().__init__(detail)

def _scope(user: User, filters: dict):
    filters = dict(filters)
    if user.role == "registrar":
        if user.department_id is None:
            raise ReportServiceError(403, "حساب الموظف غير مرتبط بقسم")
        if filters.get("department_id") not in (None, user.department_id):
            raise ReportServiceError(403, "لا يمكنك استخراج تقارير قسم آخر")
        filters["department_id"] = user.department_id
    return filters

def _row(student, department_name):
    result = student_dict(student)
    result["department_name"] = department_name or "—"
    return result

def report_summary(db: Session, user: User, **filters):
    return repository.summary(db, **_scope(user, filters))

def report_students(db: Session, user: User, *, page=1, page_size=50, **filters):
    filters = _scope(user, filters)
    rows, total = repository.page(db, page=page, page_size=page_size, **filters)
    return {"items": [_row(student, department) for student, department in rows],
            "total": total, "page": page, "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size}

def report_export_rows(db: Session, user: User, **filters):
    rows = repository.all_for_export(db, limit=50000, **_scope(user, filters))
    if len(rows) > 50000:
        raise ReportServiceError(413, "نتائج التقرير تتجاوز 50000 سجل؛ استخدم فلاتر أكثر تحديدًا")
    return [_row(student, department) for student, department in rows]
