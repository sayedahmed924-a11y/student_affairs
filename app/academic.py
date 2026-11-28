from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from .config import settings
from .database import Base, get_db
from .models import AuditLog, Department, Student, User
from .security import ALGORITHM

router = APIRouter(prefix="/api/academic", tags=["السجل الأكاديمي"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/login")


class StudentTransfer(Base):
    __tablename__ = "student_transfers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    from_stage: Mapped[str] = mapped_column(String(40))
    to_stage: Mapped[str] = mapped_column(String(40))
    from_department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    to_department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    transfer_date: Mapped[date] = mapped_column(Date, default=date.today)
    academic_year: Mapped[str] = mapped_column(String(20))
    decision_number: Mapped[str] = mapped_column(String(80))
    decision_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Course(Base):
    __tablename__ = "courses"
    __table_args__ = (UniqueConstraint("department_id", "academic_stage", "course_code", name="uq_course_scope_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_code: Mapped[str] = mapped_column(String(40), index=True)
    course_name: Mapped[str] = mapped_column(String(180))
    academic_stage: Mapped[str] = mapped_column(String(40), default="department")
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    credit_hours: Mapped[float] = mapped_column(Float, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class StudentResult(Base):
    __tablename__ = "student_results"
    __table_args__ = (UniqueConstraint("student_id", "course_id", "academic_year", "term", name="uq_student_course_year_term"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"))
    academic_year: Mapped[str] = mapped_column(String(20))
    term: Mapped[str] = mapped_column(String(40))
    score: Mapped[float] = mapped_column(Float)
    max_score: Mapped[float] = mapped_column(Float, default=100)
    grade: Mapped[str | None] = mapped_column(String(20), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StudentWarning(Base):
    __tablename__ = "student_warnings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    warning_type: Mapped[str] = mapped_column(String(80))
    warning_date: Mapped[date] = mapped_column(Date, default=date.today)
    academic_year: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)
    decision_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="active")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


def current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
        username = payload.get("sub")
    except JWTError:
        raise HTTPException(status_code=401, detail="جلسة غير صالحة")
    user = db.scalar(select(User).where(User.username == username, User.is_active.is_(True))) if username else None
    if not user:
        raise HTTPException(status_code=401, detail="المستخدم غير موجود أو موقوف")
    return user


def registrar(user: User = Depends(current_user)):
    if user.role not in ("super_admin", "registrar", "staff"):
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية تنفيذ هذه العملية")
    return user


def admin(user: User = Depends(current_user)):
    if user.role != "super_admin":
        raise HTTPException(status_code=403, detail="هذه العملية متاحة لمدير النظام فقط")
    return user


def audit(db: Session, user: User, action: str, entity: str, entity_id: int, old=None, new=None, reason=None):
    import json
    db.add(AuditLog(user_id=user.id, action=action, entity_type=entity, entity_id=str(entity_id),
        old_value=json.dumps(old, ensure_ascii=False, default=str) if old is not None else None,
        new_value=json.dumps(new, ensure_ascii=False, default=str) if new is not None else None,
        reason=reason))


class TransferCreate(BaseModel):
    to_department_id: int
    transfer_date: date
    academic_year: str = Field(min_length=4, max_length=20)
    decision_number: str = Field(min_length=1, max_length=80)
    decision_date: date | None = None
    reason: str | None = Field(default=None, max_length=2000)


class CourseCreate(BaseModel):
    course_code: str = Field(min_length=1, max_length=40)
    course_name: str = Field(min_length=2, max_length=180)
    academic_stage: Literal["preparatory", "department"] = "department"
    department_id: int | None = None
    credit_hours: float = Field(default=0, ge=0, le=100)


class ResultCreate(BaseModel):
    student_id: int
    course_id: int
    academic_year: str = Field(min_length=4, max_length=20)
    term: str = Field(min_length=1, max_length=40)
    score: float = Field(ge=0)
    max_score: float = Field(default=100, gt=0)
    grade: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=2000)


class WarningCreate(BaseModel):
    warning_type: str = Field(min_length=2, max_length=80)
    warning_date: date
    academic_year: str = Field(min_length=4, max_length=20)
    description: str = Field(min_length=3, max_length=4000)
    decision_number: str | None = Field(default=None, max_length=80)


@router.post("/students/{student_id}/transfers", status_code=201)
def transfer_student(student_id: int, data: TransferCreate, db: Session = Depends(get_db), user: User = Depends(registrar)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    department = db.get(Department, data.to_department_id)
    if not department or not department.is_active:
        raise HTTPException(status_code=422, detail="القسم غير موجود أو غير مفعل")
    if student.academic_stage == "department" and student.department_id == data.to_department_id:
        raise HTTPException(status_code=409, detail="الطالب مقيد بالفعل في هذا القسم")
    old = {"academic_stage": student.academic_stage, "department_id": student.department_id, "academic_year": student.academic_year}
    transfer = StudentTransfer(student_id=student.id, from_stage=student.academic_stage, to_stage="department",
        from_department_id=student.department_id, to_department_id=data.to_department_id,
        transfer_date=data.transfer_date, academic_year=data.academic_year.strip(),
        decision_number=data.decision_number.strip(), decision_date=data.decision_date,
        reason=data.reason.strip() if data.reason else None, created_by=user.id)
    student.academic_stage = "department"
    student.department_id = data.to_department_id
    student.academic_year = data.academic_year.strip()
    db.add(transfer)
    try:
        db.flush()
        new = {"academic_stage": student.academic_stage, "department_id": student.department_id,
               "academic_year": student.academic_year, "transfer_id": transfer.id,
               "decision_number": transfer.decision_number, "transfer_date": transfer.transfer_date}
        audit(db, user, "transfer", "student", student.id, old, new, data.reason)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="تعذر تسجيل قرار التوزيع")
    return {"id": transfer.id, "student_id": student.id, "from_stage": transfer.from_stage,
        "to_stage": transfer.to_stage, "from_department_id": transfer.from_department_id,
        "to_department_id": transfer.to_department_id, "transfer_date": transfer.transfer_date,
        "academic_year": transfer.academic_year, "decision_number": transfer.decision_number,
        "decision_date": transfer.decision_date, "reason": transfer.reason}


@router.get("/students/{student_id}/transfers")
def transfer_history(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not db.get(Student, student_id):
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    rows = db.scalars(select(StudentTransfer).where(StudentTransfer.student_id == student_id).order_by(StudentTransfer.transfer_date, StudentTransfer.id)).all()
    return [{"id": x.id, "from_stage": x.from_stage, "to_stage": x.to_stage,
        "from_department_id": x.from_department_id, "to_department_id": x.to_department_id,
        "transfer_date": x.transfer_date, "academic_year": x.academic_year,
        "decision_number": x.decision_number, "decision_date": x.decision_date,
        "reason": x.reason, "created_at": x.created_at} for x in rows]


@router.get("/students/{student_id}/profile")
def academic_profile(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    transfers = transfer_history(student_id, db, user)
    results = db.execute(select(StudentResult, Course).join(Course, Course.id == StudentResult.course_id)
        .where(StudentResult.student_id == student_id).order_by(StudentResult.academic_year, StudentResult.term, Course.course_name)).all()
    warnings = db.scalars(select(StudentWarning).where(StudentWarning.student_id == student_id)
        .order_by(StudentWarning.warning_date, StudentWarning.id)).all()
    department = db.get(Department, student.department_id) if student.department_id else None
    return {"student": {"id": student.id, "university_number": student.university_number,
        "full_name": student.full_name, "academic_stage": student.academic_stage,
        "department_id": student.department_id, "department_name": department.name if department else None,
        "academic_year": student.academic_year, "student_status": student.student_status},
        "transfers": transfers,
        "results": [{"id": r.id, "course_id": c.id, "course_code": c.course_code, "course_name": c.course_name,
            "academic_year": r.academic_year, "term": r.term, "score": r.score, "max_score": r.max_score,
            "grade": r.grade, "notes": r.notes} for r, c in results],
        "warnings": [{"id": w.id, "warning_type": w.warning_type, "warning_date": w.warning_date,
            "academic_year": w.academic_year, "description": w.description,
            "decision_number": w.decision_number, "status": w.status} for w in warnings]}


@router.get("/courses")
def list_courses(department_id: int | None = None, stage: Literal["preparatory", "department"] | None = None,
    db: Session = Depends(get_db), user: User = Depends(current_user)):
    stmt = select(Course).order_by(Course.academic_stage, Course.department_id, Course.course_name)
    if department_id is not None:
        stmt = stmt.where(Course.department_id == department_id)
    if stage:
        stmt = stmt.where(Course.academic_stage == stage)
    rows = db.scalars(stmt).all()
    return [{"id": x.id, "course_code": x.course_code, "course_name": x.course_name,
        "academic_stage": x.academic_stage, "department_id": x.department_id,
        "credit_hours": x.credit_hours, "is_active": x.is_active} for x in rows]


@router.post("/courses", status_code=201)
def create_course(data: CourseCreate, db: Session = Depends(get_db), user: User = Depends(admin)):
    if data.academic_stage == "preparatory" and data.department_id is not None:
        raise HTTPException(status_code=422, detail="مقررات الإعدادي لا ترتبط بقسم")
    if data.academic_stage == "department":
        dep = db.get(Department, data.department_id) if data.department_id else None
        if not dep or not dep.is_active:
            raise HTTPException(status_code=422, detail="اختر قسمًا مفعلًا")
    course_code = data.course_code.strip().upper()
    duplicate_stmt = select(Course).where(Course.course_code == course_code, Course.academic_stage == data.academic_stage)
    duplicate_stmt = duplicate_stmt.where(Course.department_id.is_(None)) if data.department_id is None else duplicate_stmt.where(Course.department_id == data.department_id)
    if db.scalar(duplicate_stmt):
        raise HTTPException(status_code=409, detail="كود المقرر مستخدم بالفعل في هذا النطاق")
    course = Course(course_code=course_code, course_name=data.course_name.strip(),
        academic_stage=data.academic_stage, department_id=data.department_id, credit_hours=data.credit_hours)
    db.add(course)
    try:
        db.flush()
        audit(db, user, "create", "course", course.id, new={"course_code": course.course_code, "course_name": course.course_name})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="كود المقرر مستخدم بالفعل في هذا النطاق")
    return {"id": course.id, "course_code": course.course_code, "course_name": course.course_name}


@router.post("/results", status_code=201)
def record_result(data: ResultCreate, db: Session = Depends(get_db), user: User = Depends(registrar)):
    student, course = db.get(Student, data.student_id), db.get(Course, data.course_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    if not course or not course.is_active:
        raise HTTPException(status_code=404, detail="المقرر غير موجود أو غير مفعل")
    if data.score > data.max_score:
        raise HTTPException(status_code=422, detail="الدرجة لا يمكن أن تتجاوز النهاية العظمى")
    if course.academic_stage != student.academic_stage:
        raise HTTPException(status_code=422, detail="مرحلة المقرر لا تطابق مرحلة الطالب")
    if course.department_id is not None and course.department_id != student.department_id:
        raise HTTPException(status_code=422, detail="المقرر لا يتبع قسم الطالب")
    result = StudentResult(student_id=student.id, course_id=course.id, academic_year=data.academic_year.strip(),
        term=data.term.strip(), score=data.score, max_score=data.max_score, grade=data.grade, notes=data.notes,
        recorded_by=user.id)
    db.add(result)
    try:
        db.flush()
        audit(db, user, "create", "result", result.id, new={"student_id": student.id, "course_id": course.id,
            "academic_year": result.academic_year, "term": result.term, "score": result.score})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="نتيجة هذا المقرر مسجلة بالفعل للطالب في هذا الفصل والعام")
    return {"id": result.id, "student_id": result.student_id, "course_id": result.course_id,
        "academic_year": result.academic_year, "term": result.term, "score": result.score,
        "max_score": result.max_score, "grade": result.grade}


@router.get("/students/{student_id}/results")
def student_results(student_id: int, academic_year: str | None = None, db: Session = Depends(get_db),
    user: User = Depends(current_user)):
    if not db.get(Student, student_id):
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    stmt = select(StudentResult, Course).join(Course, Course.id == StudentResult.course_id).where(StudentResult.student_id == student_id)
    if academic_year:
        stmt = stmt.where(StudentResult.academic_year == academic_year)
    rows = db.execute(stmt.order_by(StudentResult.academic_year, StudentResult.term)).all()
    return [{"id": r.id, "course_code": c.course_code, "course_name": c.course_name,
        "academic_year": r.academic_year, "term": r.term, "score": r.score,
        "max_score": r.max_score, "grade": r.grade, "notes": r.notes} for r, c in rows]


@router.post("/students/{student_id}/warnings", status_code=201)
def create_warning(student_id: int, data: WarningCreate, db: Session = Depends(get_db), user: User = Depends(registrar)):
    if not db.get(Student, student_id):
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    warning = StudentWarning(student_id=student_id, warning_type=data.warning_type.strip(),
        warning_date=data.warning_date, academic_year=data.academic_year.strip(),
        description=data.description.strip(), decision_number=data.decision_number, created_by=user.id)
    db.add(warning)
    db.flush()
    audit(db, user, "create", "warning", warning.id, new={"student_id": student_id,
        "warning_type": warning.warning_type, "academic_year": warning.academic_year})
    db.commit()
    return {"id": warning.id, "student_id": student_id, "warning_type": warning.warning_type,
        "warning_date": warning.warning_date, "academic_year": warning.academic_year,
        "description": warning.description, "decision_number": warning.decision_number, "status": warning.status}


@router.get("/students/{student_id}/warnings")
def student_warnings(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not db.get(Student, student_id):
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    rows = db.scalars(select(StudentWarning).where(StudentWarning.student_id == student_id)
        .order_by(StudentWarning.warning_date.desc())).all()
    return [{"id": w.id, "warning_type": w.warning_type, "warning_date": w.warning_date,
        "academic_year": w.academic_year, "description": w.description,
        "decision_number": w.decision_number, "status": w.status} for w in rows]


@router.get("/reports/summary")
def academic_summary(department_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    base = select(func.count(Student.id))
    if department_id is not None:
        base = base.where(Student.department_id == department_id)
    total = db.scalar(base) or 0
    prep_stmt = select(func.count(Student.id)).where(Student.academic_stage == "preparatory")
    if department_id is not None:
        prep_stmt = prep_stmt.where(Student.department_id == department_id)
    prep = db.scalar(prep_stmt) or 0
    grouped = db.execute(select(Department.id, Department.name, func.count(Student.id))
        .outerjoin(Student, Student.department_id == Department.id)
        .group_by(Department.id, Department.name).order_by(Department.name)).all()
    if department_id is not None:
        grouped = [row for row in grouped if row[0] == department_id]
    statuses = db.execute(select(Student.student_status, func.count(Student.id)).group_by(Student.student_status)).all()
    return {"total_students": total, "preparatory_students": prep,
        "department_students": sum(int(x[2]) for x in grouped),
        "departments": [{"department_id": x[0], "department_name": x[1], "students": x[2]} for x in grouped],
        "statuses": [{"status": x[0], "count": x[1]} for x in statuses],
        "generated_at": datetime.utcnow()}
