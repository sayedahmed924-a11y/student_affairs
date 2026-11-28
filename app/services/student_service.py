"""Student use cases and domain validation, independent of HTTP routing."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from ..models import Student, Department, User
from ..repositories.student_repository import repository
from .audit_writer import audit
from .student_mapper import student_dict

class StudentServiceError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)

def validate_department(db: Session, stage: str, department_id: int | None):
    if stage == "preparatory" and department_id is not None:
        raise StudentServiceError(422, "الفرقة الإعدادية مرحلة عامة ولا ترتبط بقسم")
    if stage == "department":
        if department_id is None:
            raise StudentServiceError(422, "يجب اختيار القسم للطالب بعد الإعدادي")
        department = db.get(Department, department_id)
        if not department or not department.is_active:
            raise StudentServiceError(422, "القسم غير موجود أو غير مفعل")

def list_students(db: Session, **filters):
    rows, total = repository.list(db, **filters)
    return {"items": [student_dict(s) for s in rows], "total": total,
            "page": filters.get("page", 1), "page_size": filters.get("page_size", 25)}

def create_student(db: Session, data, user: User):
    number, name = data.university_number.strip(), data.full_name.strip()
    if not number or not name:
        raise StudentServiceError(422, "الرقم الجامعي والاسم مطلوبان")
    validate_department(db, data.academic_stage, data.department_id)
    if repository.get_by_number(db, number):
        raise StudentServiceError(409, "الرقم الجامعي مسجل لطالب آخر")
    student = Student(university_number=number, full_name=name, academic_stage=data.academic_stage,
        department_id=data.department_id, academic_year=data.academic_year.strip(), student_status=data.student_status)
    try:
        repository.add(db, student)
        audit(db, user, "create", "student", student.id, new_value=student_dict(student))
        db.commit()
        db.refresh(student)
    except IntegrityError:
        db.rollback()
        raise StudentServiceError(409, "تعذر الحفظ: الرقم الجامعي مكرر")
    return student_dict(student)

def get_student(db: Session, student_id: int):
    student = repository.get(db, student_id)
    if not student:
        raise StudentServiceError(404, "الطالب غير موجود")
    return student_dict(student)

def update_student(db: Session, student_id: int, data, user: User):
    student = repository.get(db, student_id)
    if not student:
        raise StudentServiceError(404, "الطالب غير موجود")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise StudentServiceError(400, "لا توجد بيانات للتعديل")
    validate_department(db, changes.get("academic_stage", student.academic_stage),
                        changes.get("department_id", student.department_id))
    old = student_dict(student)
    for key, value in changes.items():
        setattr(student, key, value.strip() if isinstance(value, str) else value)
    audit(db, user, "update", "student", student.id, old, student_dict(student))
    db.commit()
    db.refresh(student)
    return student_dict(student)
