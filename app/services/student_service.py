"""Student use cases and domain validation, independent of HTTP routing."""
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

def _ensure_department_scope(user: User, department_id: int | None):
    if user.role == "registrar" and department_id != user.department_id:
        raise StudentServiceError(403, "لا يمكنك الوصول إلا إلى سجلات قسمك")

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
    _ensure_department_scope(user, data.department_id)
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

def get_student(db: Session, student_id: int, user: User):
    student = repository.get(db, student_id)
    if not student:
        raise StudentServiceError(404, "الطالب غير موجود")
    _ensure_department_scope(user, student.department_id)
    return student_dict(student)

def update_student(db: Session, student_id: int, data, user: User):
    student = repository.get(db, student_id)
    if not student:
        raise StudentServiceError(404, "الطالب غير موجود")
    _ensure_department_scope(user, student.department_id)
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise StudentServiceError(400, "لا توجد بيانات للتعديل")
    target_department = changes.get("department_id", student.department_id)
    target_stage = changes.get("academic_stage", student.academic_stage)
    if target_department != student.department_id or target_stage != student.academic_stage:
        raise StudentServiceError(409, "تغيير المرحلة أو القسم يتم فقط من خلال إجراء توزيع الطلاب المعتمد")
    _ensure_department_scope(user, target_department)
    validate_department(db, target_stage, target_department)
    old = student_dict(student)
    for key, value in changes.items():
        setattr(student, key, value.strip() if isinstance(value, str) else value)
    audit(db, user, "update", "student", student.id, old, student_dict(student))
    db.commit()
    db.refresh(student)
    return student_dict(student)


def assign_preparatory_student(db: Session, student_id: int, department_id: int, academic_year: str, notes: str | None, user: User, decision_number: str | None = None, decision_date=None, decision_text: str | None = None):
    """Move a passed shared-preparatory student into one active scientific department."""
    from ..models import StudentDepartmentHistory
    student = repository.get(db, student_id)
    if not student:
        raise StudentServiceError(404, "الطالب غير موجود")
    if student.academic_stage != "preparatory" or student.department_id is not None:
        raise StudentServiceError(409, "يجب أن يكون الطالب في الفرقة الإعدادية العامة وغير مرتبط بقسم")
    if student.student_status != "active":
        raise StudentServiceError(422, "لا يمكن توزيع طالب حالته ليست مقيدًا")
    department = db.get(Department, department_id)
    if not department or not department.is_active:
        raise StudentServiceError(422, "القسم المختار غير موجود أو غير مفعل")
    old = student_dict(student)
    student.academic_stage = "department"
    student.department_id = department.id
    if academic_year and academic_year.strip():
        student.academic_year = academic_year.strip()
    audit(db, user, "assign_department", "student", student.id, old_value=old,
          new_value={**student_dict(student), "department_name": department.name},
          reason=(notes or "توزيع الطالب بعد اجتياز الفرقة الإعدادية"))
    db.add(StudentDepartmentHistory(student_id=student.id, department_id=department.id,
        assigned_by=user.id, academic_year=academic_year.strip() if academic_year else student.academic_year,
        assignment_type="initial_distribution", decision_number=decision_number.strip() if decision_number else None,
        decision_date=decision_date, decision_text=decision_text.strip() if decision_text else None,
        notes=notes.strip() if notes else None))
    db.commit()
    db.refresh(student)
    return {**student_dict(student), "department_name": department.name, "message": "تم توزيع الطالب ونقله إلى القسم العلمي بنجاح"}

def department_history(db: Session, student_id: int):
    from sqlalchemy import select
    from ..models import StudentDepartmentHistory
    rows = db.execute(select(StudentDepartmentHistory, Department.name)
        .join(Department, Department.id == StudentDepartmentHistory.department_id)
        .where(StudentDepartmentHistory.student_id == student_id)
        .order_by(StudentDepartmentHistory.assigned_at.desc())).all()
    return [{"id": h.id, "department_id": h.department_id, "department_name": name,
        "academic_year": h.academic_year, "assignment_type": h.assignment_type,
        "decision_number": h.decision_number, "decision_date": h.decision_date,
        "decision_text": h.decision_text, "notes": h.notes, "assigned_at": h.assigned_at, "assigned_by": h.assigned_by}
        for h, name in rows]
