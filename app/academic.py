from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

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


def filtered_student_report(db: Session, stage: str | None = None, department_id: int | None = None,
                           academic_year: str | None = None, status: str | None = None):
    stmt = select(Student, Department.name).outerjoin(Department, Department.id == Student.department_id)
    if stage:
        stmt = stmt.where(Student.academic_stage == stage)
    if department_id is not None:
        stmt = stmt.where(Student.department_id == department_id)
    if academic_year:
        stmt = stmt.where(Student.academic_year == academic_year)
    if status:
        stmt = stmt.where(Student.student_status == status)
    return db.execute(stmt.order_by(Student.full_name, Student.university_number)).all()


@router.get("/reports/students")
def student_report(stage: Literal["preparatory", "department"] | None = None,
    department_id: int | None = None, academic_year: str | None = Query(default=None, max_length=20),
    status: Literal["active", "suspended", "withdrawn", "graduated", "dismissed"] | None = None,
    db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = filtered_student_report(db, stage, department_id, academic_year, status)
    return {"count": len(rows), "filters": {"stage": stage, "department_id": department_id,
        "academic_year": academic_year, "status": status}, "generated_at": datetime.utcnow(),
        "items": [{"id": s.id, "university_number": s.university_number, "full_name": s.full_name,
            "academic_stage": s.academic_stage, "department_name": dep_name,
            "academic_year": s.academic_year, "student_status": s.student_status} for s, dep_name in rows]}


@router.get("/reports/students.xlsx")
def export_student_report(stage: Literal["preparatory", "department"] | None = None,
    department_id: int | None = None, academic_year: str | None = Query(default=None, max_length=20),
    status: Literal["active", "suspended", "withdrawn", "graduated", "dismissed"] | None = None,
    db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = filtered_student_report(db, stage, department_id, academic_year, status)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "تقرير الطلاب"
    sheet.sheet_view.rightToLeft = True
    sheet.append(["الرقم الجامعي", "اسم الطالب", "المرحلة", "القسم", "العام الدراسي", "الحالة"])
    for student, department_name in rows:
        sheet.append([student.university_number, student.full_name,
            "إعدادي" if student.academic_stage == "preparatory" else "قسم",
            department_name or "—", student.academic_year or "—", student.student_status])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="123B5D")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="right", vertical="center")
    widths = [20, 38, 16, 24, 18, 18]
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    filename = "student-affairs-report.xlsx"
    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{filename}'})


@router.get("/reports/summary")
def academic_summary(department_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    grouped_stmt = select(Department.id, Department.name, func.count(Student.id)).outerjoin(
        Student, (Student.department_id == Department.id) & (Student.academic_stage == "department"))
    if department_id is not None:
        grouped_stmt = grouped_stmt.where(Department.id == department_id)
    grouped = db.execute(grouped_stmt.group_by(Department.id, Department.name).order_by(Department.name)).all()
    department_total = sum(int(row[2]) for row in grouped)
    prep = db.scalar(select(func.count(Student.id)).where(Student.academic_stage == "preparatory")) or 0
    total = prep + department_total if department_id is None else department_total
    status_stmt = select(Student.student_status, func.count(Student.id))
    if department_id is not None:
        status_stmt = status_stmt.where(Student.department_id == department_id)
    statuses = db.execute(status_stmt.group_by(Student.student_status)).all()
    return {"total_students": total, "preparatory_students": prep if department_id is None else 0,
        "department_students": department_total,
        "departments": [{"department_id": x[0], "department_name": x[1], "students": x[2]} for x in grouped],
        "statuses": [{"status": x[0], "count": x[1]} for x in statuses],
        "generated_at": datetime.utcnow()}



# -------------------- توزيع طلاب الفرقة الإعدادية --------------------
class PreparatoryDistributionCycle(Base):
    __tablename__ = "preparatory_distribution_cycles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(180))
    academic_year: Mapped[str] = mapped_column(String(20), index=True)
    decision_number: Mapped[str] = mapped_column(String(80))
    decision_date: Mapped[date] = mapped_column(Date)
    approving_authority: Mapped[str] = mapped_column(String(180))
    decision_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PreparatoryDistributionEntry(Base):
    __tablename__ = "preparatory_distribution_entries"
    __table_args__ = (UniqueConstraint("cycle_id", "student_id", name="uq_distribution_cycle_student"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey("preparatory_distribution_cycles.id"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    total_score: Mapped[float] = mapped_column(Float)
    max_score: Mapped[float] = mapped_column(Float, default=100)
    result_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    preferences_json: Mapped[str] = mapped_column(Text)
    assigned_department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    assignment_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PreparatoryDistributionQuota(Base):
    __tablename__ = "preparatory_distribution_quotas"
    __table_args__ = (UniqueConstraint("cycle_id", "department_id", name="uq_distribution_cycle_department_quota"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey("preparatory_distribution_cycles.id"), index=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    capacity: Mapped[int] = mapped_column(Integer, default=0)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DistributionDepartmentCapacity(BaseModel):
    department_id: int
    capacity: int = Field(ge=0, le=100000)


class DistributionSimulationRequest(BaseModel):
    capacities: list[DistributionDepartmentCapacity] = Field(min_length=1, max_length=50)
    score_basis: Literal["percentage", "total_score"] = "percentage"
    preserve_existing_assignments: bool = True


class DistributionScoreLine(BaseModel):
    subject: str = Field(min_length=1, max_length=120)
    score: float = Field(ge=0)
    max_score: float = Field(gt=0)


class DistributionCycleCreate(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    academic_year: str = Field(min_length=4, max_length=20)
    decision_number: str = Field(min_length=1, max_length=80)
    decision_date: date
    approving_authority: str = Field(min_length=3, max_length=180)
    decision_notes: str | None = Field(default=None, max_length=4000)


class DistributionEntryCreate(BaseModel):
    student_id: int
    total_score: float = Field(ge=0)
    max_score: float = Field(gt=0)
    result_details: list[DistributionScoreLine] = Field(default_factory=list, max_length=30)
    preferences: list[int] = Field(min_length=1, max_length=10)
    assigned_department_id: int | None = None
    assignment_notes: str | None = Field(default=None, max_length=2000)


def distribution_cycle_dict(cycle: PreparatoryDistributionCycle):
    return {"id": cycle.id, "title": cycle.title, "academic_year": cycle.academic_year,
        "decision_number": cycle.decision_number, "decision_date": cycle.decision_date,
        "approving_authority": cycle.approving_authority, "decision_notes": cycle.decision_notes,
        "status": cycle.status, "approved_at": cycle.approved_at, "approved_by": cycle.approved_by, "created_at": cycle.created_at}


def distribution_entry_dict(entry: PreparatoryDistributionEntry, student: Student,
                            departments: dict[int, Department]):
    import json
    prefs = json.loads(entry.preferences_json or "[]")
    return {"id": entry.id, "student_id": student.id, "university_number": student.university_number,
        "full_name": student.full_name, "total_score": entry.total_score, "max_score": entry.max_score,
        "percentage": round(entry.total_score / entry.max_score * 100, 2) if entry.max_score else 0,
        "result_details": json.loads(entry.result_details or "[]"),
        "preferences": [{"rank": i + 1, "department_id": dep_id,
            "department_name": departments[dep_id].name if dep_id in departments else "قسم غير متاح"}
            for i, dep_id in enumerate(prefs)],
        "assigned_department_id": entry.assigned_department_id,
        "assigned_department_name": departments[entry.assigned_department_id].name
            if entry.assigned_department_id in departments else None,
        "assignment_notes": entry.assignment_notes}


@router.post("/preparatory-distribution/cycles", status_code=201)
def create_distribution_cycle(data: DistributionCycleCreate, db: Session = Depends(get_db),
                              user: User = Depends(registrar)):
    cycle = PreparatoryDistributionCycle(title=data.title.strip(), academic_year=data.academic_year.strip(),
        decision_number=data.decision_number.strip(), decision_date=data.decision_date,
        approving_authority=data.approving_authority.strip(),
        decision_notes=data.decision_notes.strip() if data.decision_notes else None,
        created_by=user.id)
    db.add(cycle)
    db.flush()
    audit(db, user, "create", "preparatory_distribution_cycle", cycle.id,
        new=distribution_cycle_dict(cycle), reason=data.decision_notes)
    db.commit()
    return distribution_cycle_dict(cycle)


@router.get("/preparatory-distribution/cycles")
def list_distribution_cycles(db: Session = Depends(get_db), user: User = Depends(current_user)):
    cycles = db.scalars(select(PreparatoryDistributionCycle).order_by(
        PreparatoryDistributionCycle.created_at.desc(), PreparatoryDistributionCycle.id.desc())).all()
    return [distribution_cycle_dict(x) for x in cycles]


@router.post("/preparatory-distribution/cycles/{cycle_id}/entries", status_code=201)
def save_distribution_entry(cycle_id: int, data: DistributionEntryCreate,
                            db: Session = Depends(get_db), user: User = Depends(registrar)):
    import json
    cycle = db.get(PreparatoryDistributionCycle, cycle_id)
    if not cycle:
        raise HTTPException(status_code=404, detail="عملية التوزيع غير موجودة")
    if cycle.status != "draft":
        raise HTTPException(status_code=409, detail="تم اعتماد التوزيع ولا يمكن تعديل سجلاته")
    student = db.get(Student, data.student_id)
    if not student or student.academic_stage != "preparatory":
        raise HTTPException(status_code=422, detail="يجب اختيار طالب مقيد بالفرقة الإعدادية")
    if student.student_status != "active":
        raise HTTPException(status_code=422, detail="لا يمكن توزيع طالب حالته غير مقيد")
    if data.total_score > data.max_score:
        raise HTTPException(status_code=422, detail="المجموع لا يمكن أن يتجاوز النهاية العظمى")
    if len(set(data.preferences)) != len(data.preferences):
        raise HTTPException(status_code=422, detail="لا يمكن تكرار القسم في الرغبات")
    departments = db.scalars(select(Department).where(
        Department.id.in_(set(data.preferences + ([data.assigned_department_id] if data.assigned_department_id else []))),
        Department.is_active.is_(True))).all()
    department_map = {x.id: x for x in departments}
    if any(dep_id not in department_map for dep_id in data.preferences):
        raise HTTPException(status_code=422, detail="توجد رغبة لقسم غير مفعل أو غير موجود")
    if data.assigned_department_id is not None and data.assigned_department_id not in department_map:
        raise HTTPException(status_code=422, detail="القسم الموزع إليه غير مفعل أو غير موجود")
    for line in data.result_details:
        if line.score > line.max_score:
            raise HTTPException(status_code=422, detail=f"درجة مادة {line.subject} تتجاوز النهاية العظمى")
    existing = db.scalar(select(PreparatoryDistributionEntry).where(
        PreparatoryDistributionEntry.cycle_id == cycle_id,
        PreparatoryDistributionEntry.student_id == student.id))
    old = None
    if existing:
        old = {"total_score": existing.total_score, "preferences": json.loads(existing.preferences_json),
               "assigned_department_id": existing.assigned_department_id}
        existing.total_score = data.total_score
        existing.max_score = data.max_score
        existing.result_details = json.dumps([x.model_dump() for x in data.result_details], ensure_ascii=False)
        existing.preferences_json = json.dumps(data.preferences)
        existing.assigned_department_id = data.assigned_department_id
        existing.assignment_notes = data.assignment_notes.strip() if data.assignment_notes else None
        entry = existing
        action = "update"
    else:
        entry = PreparatoryDistributionEntry(cycle_id=cycle_id, student_id=student.id,
            total_score=data.total_score, max_score=data.max_score,
            result_details=json.dumps([x.model_dump() for x in data.result_details], ensure_ascii=False),
            preferences_json=json.dumps(data.preferences),
            assigned_department_id=data.assigned_department_id,
            assignment_notes=data.assignment_notes.strip() if data.assignment_notes else None)
        db.add(entry)
        action = "create"
    try:
        db.flush()
        audit(db, user, action, "preparatory_distribution_entry", entry.id, old,
            {"cycle_id": cycle_id, "student_id": student.id, "total_score": data.total_score,
             "preferences": data.preferences, "assigned_department_id": data.assigned_department_id})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="يوجد سجل توزيع مكرر لهذا الطالب")
    return {"id": entry.id, "student_id": student.id, "total_score": entry.total_score,
        "preferences": data.preferences, "assigned_department_id": entry.assigned_department_id}


@router.get("/preparatory-distribution/cycles/{cycle_id}/entries")
def list_distribution_entries(cycle_id: int, department_id: int | None = None,
                              db: Session = Depends(get_db), user: User = Depends(current_user)):
    import json
    cycle = db.get(PreparatoryDistributionCycle, cycle_id)
    if not cycle:
        raise HTTPException(status_code=404, detail="عملية التوزيع غير موجودة")
    stmt = select(PreparatoryDistributionEntry, Student).join(
        Student, Student.id == PreparatoryDistributionEntry.student_id).where(
        PreparatoryDistributionEntry.cycle_id == cycle_id)
    if department_id is not None:
        stmt = stmt.where(PreparatoryDistributionEntry.assigned_department_id == department_id)
    rows = db.execute(stmt.order_by(PreparatoryDistributionEntry.total_score.desc(),
        Student.university_number)).all()
    dep_ids = set()
    for entry, _student in rows:
        dep_ids.update(json.loads(entry.preferences_json or "[]"))
        if entry.assigned_department_id:
            dep_ids.add(entry.assigned_department_id)
    dep_map = {d.id: d for d in db.scalars(select(Department).where(Department.id.in_(dep_ids))).all()} if dep_ids else {}
    return {"cycle": distribution_cycle_dict(cycle),
        "count": len(rows), "items": [distribution_entry_dict(e, s, dep_map) for e, s in rows]}


@router.get("/preparatory-distribution/cycles/{cycle_id}/rosters")
def distribution_department_rosters(cycle_id: int, db: Session = Depends(get_db),
                                    user: User = Depends(current_user)):
    cycle = db.get(PreparatoryDistributionCycle, cycle_id)
    if not cycle:
        raise HTTPException(status_code=404, detail="عملية التوزيع غير موجودة")
    if cycle.status != "approved":
        raise HTTPException(status_code=409, detail="اعتمد قرار التوزيع أولاً لاستخراج الكشوف النهائية")
    rows = db.execute(select(PreparatoryDistributionEntry, Student, Department).join(
        Student, Student.id == PreparatoryDistributionEntry.student_id).join(
        Department, Department.id == PreparatoryDistributionEntry.assigned_department_id).where(
        PreparatoryDistributionEntry.cycle_id == cycle_id).order_by(
        Department.sort_order, Department.name, Student.full_name, Student.university_number)).all()
    department_stmt = select(Department).where(Department.is_active.is_(True)).order_by(Department.sort_order, Department.name)
    departments = db.scalars(department_stmt).all()
    rosters = {str(d.id): {"department_id": d.id, "department_name": d.name,
        "count": 0, "students": []} for d in departments}
    for entry, student, department in rows:
        item = {"student_id": student.id, "university_number": student.university_number,
            "full_name": student.full_name, "total_score": entry.total_score,
            "max_score": entry.max_score, "percentage": round(entry.total_score / entry.max_score * 100, 2),
            "assignment_notes": entry.assignment_notes}
        rosters[str(department.id)]["students"].append(item)
        rosters[str(department.id)]["count"] += 1
    return {"cycle": distribution_cycle_dict(cycle), "departments": list(rosters.values()),
        "total_assigned": len(rows)}


@router.get("/preparatory-distribution/cycles/{cycle_id}/rosters.xlsx")
def export_distribution_rosters(cycle_id: int, department_id: int | None = None,
                                db: Session = Depends(get_db), user: User = Depends(current_user)):
    cycle = db.get(PreparatoryDistributionCycle, cycle_id)
    if not cycle:
        raise HTTPException(status_code=404, detail="عملية التوزيع غير موجودة")
    if cycle.status != "approved":
        raise HTTPException(status_code=409, detail="اعتمد قرار التوزيع أولاً لتصدير الكشوف النهائية")
    stmt = select(PreparatoryDistributionEntry, Student, Department).join(
        Student, Student.id == PreparatoryDistributionEntry.student_id).join(
        Department, Department.id == PreparatoryDistributionEntry.assigned_department_id).where(
        PreparatoryDistributionEntry.cycle_id == cycle_id)
    if department_id is not None:
        stmt = stmt.where(Department.id == department_id)
    rows = db.execute(stmt.order_by(Department.sort_order, Department.name,
        Student.full_name, Student.university_number)).all()
    workbook = Workbook()
    workbook.remove(workbook.active)
    department_stmt = select(Department).where(Department.is_active.is_(True))
    if department_id is not None:
        department_stmt = department_stmt.where(Department.id == department_id)
    active_departments = db.scalars(department_stmt.order_by(Department.sort_order, Department.name)).all()
    grouped = {d.id: {"department": d, "rows": []} for d in active_departments}
    for entry, student, department in rows:
        grouped[department.id]["rows"].append((entry, student))
    for group in grouped.values():
        department = group["department"]
        sheet = workbook.create_sheet(department.name[:31])
        sheet.sheet_view.rightToLeft = True
        sheet.append(["كشوف توزيع طلاب الفرقة الإعدادية"])
        sheet.append(["العام الدراسي", cycle.academic_year, "رقم القرار", cycle.decision_number])
        sheet.append(["تاريخ القرار", str(cycle.decision_date), "جهة الاعتماد", cycle.approving_authority])
        sheet.append(["تاريخ الاعتماد", str(cycle.approved_at or ""), "القسم", department.name])
        sheet.append([])
        sheet.append(["م", "الرقم الجامعي", "اسم الطالب", "المجموع", "النهاية العظمى", "النسبة"])
        for index, (entry, student) in enumerate(group["rows"], 1):
            sheet.append([index, student.university_number, student.full_name,
                entry.total_score, entry.max_score, round(entry.total_score / entry.max_score * 100, 2)])
        for cell in sheet[6]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="123B5D")
            cell.alignment = Alignment(horizontal="center")
        for row in sheet.iter_rows(min_row=1, max_row=5):
            for cell in row:
                cell.alignment = Alignment(horizontal="right")
        for row in sheet.iter_rows(min_row=7):
            for cell in row:
                cell.alignment = Alignment(horizontal="right")
        for i, width in enumerate([8, 20, 38, 16, 18, 14], 1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        sheet.freeze_panes = "A7"
        sheet.auto_filter.ref = f"A6:F{sheet.max_row}"
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    filename = f"distribution-{cycle.academic_year}.xlsx"
    return StreamingResponse(output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})



def _calculate_distribution(db: Session, cycle_id: int, data: DistributionSimulationRequest):
    import json
    cycle = db.get(PreparatoryDistributionCycle, cycle_id)
    if not cycle:
        raise HTTPException(status_code=404, detail="عملية التوزيع غير موجودة")
    if cycle.status != "draft":
        raise HTTPException(status_code=409, detail="لا يمكن محاكاة أو تطبيق مقترح لعملية معتمدة")
    active_departments = db.scalars(select(Department).where(
        Department.is_active.is_(True)).order_by(Department.sort_order, Department.name)).all()
    department_map = {d.id: d for d in active_departments}
    supplied = {x.department_id: x.capacity for x in data.capacities}
    if len(supplied) != len(data.capacities):
        raise HTTPException(status_code=422, detail="لا يمكن تكرار القسم في الطاقة الاستيعابية")
    if set(supplied) != set(department_map):
        raise HTTPException(status_code=422, detail="يجب تحديد الطاقة الاستيعابية لكل الأقسام النشطة دون استثناء")
    rows = db.execute(select(PreparatoryDistributionEntry, Student).join(
        Student, Student.id == PreparatoryDistributionEntry.student_id).where(
        PreparatoryDistributionEntry.cycle_id == cycle_id)).all()
    if not rows:
        raise HTTPException(status_code=422, detail="أدخل بيانات الطلاب ورغباتهم أولاً")
    included_ids = {student.id for _entry, student in rows}
    eligible_students = db.scalars(select(Student).where(
        Student.academic_stage == "preparatory", Student.student_status == "active")).all()
    missing_students = [s for s in eligible_students if s.id not in included_ids]
    ordered = sorted(rows, key=lambda pair: (
        -((pair[0].total_score / pair[0].max_score) if data.score_basis == "percentage" else pair[0].total_score),
        -pair[0].total_score, pair[1].university_number))
    remaining = dict(supplied)
    pinned = {}
    if data.preserve_existing_assignments:
        for entry, student in ordered:
            if entry.assigned_department_id is not None:
                if entry.assigned_department_id not in remaining:
                    raise HTTPException(status_code=422, detail=f"القسم الحالي للطالب {student.university_number} غير نشط")
                pinned[entry.id] = entry.assigned_department_id
                remaining[entry.assigned_department_id] -= 1
        if any(value < 0 for value in remaining.values()):
            raise HTTPException(status_code=422, detail="التوزيعات اليدوية الحالية تتجاوز الطاقة الاستيعابية لقسم واحد أو أكثر؛ ألغِ التثبيت أو عدّل السعات")
    proposed = []
    unassigned = []
    for entry, student in ordered:
        preferences = json.loads(entry.preferences_json or "[]")
        chosen_id = pinned.get(entry.id)
        chosen_rank = (preferences.index(chosen_id) + 1) if chosen_id in preferences else None
        fixed = chosen_id is not None
        if not fixed:
            for rank, department_id in enumerate(preferences, 1):
                if department_id in remaining and remaining[department_id] > 0:
                    chosen_id = department_id
                    chosen_rank = rank
                    remaining[department_id] -= 1
                    break
        item = {"entry_id": entry.id, "student_id": student.id,
            "university_number": student.university_number, "full_name": student.full_name,
            "total_score": entry.total_score, "max_score": entry.max_score,
            "percentage": round(entry.total_score / entry.max_score * 100, 2),
            "preferences": preferences, "assigned_department_id": chosen_id,
            "assigned_department_name": department_map[chosen_id].name if chosen_id else None,
            "preference_rank": chosen_rank,
            "reason": (("تم الإبقاء على التخصيص اليدوي الحالي" if fixed else f"تم إسناده للرغبة رقم {chosen_rank}") if chosen_id else
                "لم تتوفر مقاعد في جميع الرغبات المسجلة"), "preserved_manual_assignment": fixed}
        proposed.append(item)
        if chosen_id is None:
            unassigned.append(item)
    summary = []
    for department in active_departments:
        members = [x for x in proposed if x["assigned_department_id"] == department.id]
        summary.append({"department_id": department.id, "department_name": department.name,
            "capacity": supplied[department.id], "assigned": len(members),
            "remaining": remaining[department.id], "students": members})
    return {"cycle": distribution_cycle_dict(cycle), "score_basis": data.score_basis,
        "score_basis_label": "النسبة المئوية" if data.score_basis == "percentage" else "المجموع الخام",
        "total_students": len(proposed), "assigned_students": len(proposed) - len(unassigned),
        "unassigned_students": len(unassigned), "missing_students": len(missing_students),
        "missing_student_numbers": [s.university_number for s in missing_students[:100]],
        "departments": summary, "unassigned": unassigned, "items": proposed}


@router.post("/preparatory-distribution/cycles/{cycle_id}/simulate")
def simulate_preparatory_distribution(cycle_id: int, data: DistributionSimulationRequest,
                                      db: Session = Depends(get_db), user: User = Depends(registrar)):
    result = _calculate_distribution(db, cycle_id, data)
    result["simulation_only"] = True
    result["notice"] = "هذه نتيجة مقترحة فقط؛ لم يتم تعديل سجلات الطلاب أو اعتماد القرار."
    return result


@router.post("/preparatory-distribution/cycles/{cycle_id}/apply-simulation")
def apply_preparatory_distribution(cycle_id: int, data: DistributionSimulationRequest,
                                   db: Session = Depends(get_db), user: User = Depends(registrar)):
    result = _calculate_distribution(db, cycle_id, data)
    if result["unassigned_students"]:
        raise HTTPException(status_code=422,
            detail=f"لا يمكن تطبيق المقترح: يوجد {result['unassigned_students']} طالب دون مقعد في الرغبات المتاحة")
    if result["missing_students"]:
        raise HTTPException(status_code=422,
            detail=f"لا يمكن تطبيق المقترح قبل إدراج جميع الطلاب النشطين في الإعدادي؛ يوجد {result['missing_students']} طالب غير مدرج")
    import json
    quotas = {q.department_id: q for q in db.scalars(select(PreparatoryDistributionQuota).where(
        PreparatoryDistributionQuota.cycle_id == cycle_id)).all()}
    for item in data.capacities:
        quota = quotas.get(item.department_id)
        if quota:
            quota.capacity = item.capacity
            quota.updated_by = user.id
        else:
            db.add(PreparatoryDistributionQuota(cycle_id=cycle_id,
                department_id=item.department_id, capacity=item.capacity, updated_by=user.id))
    entries = {e.id: e for e in db.scalars(select(PreparatoryDistributionEntry).where(
        PreparatoryDistributionEntry.cycle_id == cycle_id)).all()}
    for item in result["items"]:
        entry = entries[item["entry_id"]]
        old = {"assigned_department_id": entry.assigned_department_id}
        entry.assigned_department_id = item["assigned_department_id"]
        note = f"مقترح توزيع آلي تمت مراجعته وتطبيقه؛ معيار الترتيب: {result['score_basis_label']}؛ الرغبة رقم {item['preference_rank']}"
        entry.assignment_notes = (entry.assignment_notes + "\\n" + note) if entry.assignment_notes else note
        audit(db, user, "apply_distribution_simulation", "preparatory_distribution_entry",
            entry.id, old, {"assigned_department_id": item["assigned_department_id"],
            "score_basis": data.score_basis, "preference_rank": item["preference_rank"]},
            "تطبيق مقترح آلي قابل للمراجعة قبل الاعتماد النهائي")
    audit(db, user, "apply_distribution_simulation", "preparatory_distribution_cycle",
        cycle_id, new={"score_basis": data.score_basis,
        "capacities": {str(x.department_id): x.capacity for x in data.capacities},
        "assigned_students": result["assigned_students"]},
        reason="تطبيق مقترح التوزيع؛ لم يتم اعتماد القرار النهائي")
    db.commit()
    return {"message": "تم تطبيق المقترح على سجلات المسودة فقط. راجع النتائج ويمكنك تعديل أي طالب قبل الاعتماد.",
        "cycle_id": cycle_id, "assigned_students": result["assigned_students"],
        "capacities_saved": len(data.capacities), "final_approval_required": True}


@router.get("/preparatory-distribution/cycles/{cycle_id}/capacities")
def get_preparatory_distribution_capacities(cycle_id: int, db: Session = Depends(get_db),
                                             user: User = Depends(current_user)):
    cycle = db.get(PreparatoryDistributionCycle, cycle_id)
    if not cycle:
        raise HTTPException(status_code=404, detail="عملية التوزيع غير موجودة")
    saved = {q.department_id: q.capacity for q in db.scalars(select(
        PreparatoryDistributionQuota).where(PreparatoryDistributionQuota.cycle_id == cycle_id)).all()}
    departments = db.scalars(select(Department).where(Department.is_active.is_(True)).order_by(
        Department.sort_order, Department.name)).all()
    return [{"department_id": d.id, "department_name": d.name,
        "capacity": saved.get(d.id, 0)} for d in departments]


@router.post("/preparatory-distribution/cycles/{cycle_id}/approve")
def approve_distribution_cycle(cycle_id: int, db: Session = Depends(get_db),
                               user: User = Depends(registrar)):
    cycle = db.scalar(select(PreparatoryDistributionCycle).where(
        PreparatoryDistributionCycle.id == cycle_id).with_for_update())
    if not cycle:
        raise HTTPException(status_code=404, detail="عملية التوزيع غير موجودة")
    if cycle.status != "draft":
        raise HTTPException(status_code=409, detail="قرار التوزيع معتمد بالفعل أو مغلق")
    rows = db.execute(select(PreparatoryDistributionEntry, Student).join(
        Student, Student.id == PreparatoryDistributionEntry.student_id).where(
        PreparatoryDistributionEntry.cycle_id == cycle_id).with_for_update()).all()
    if not rows:
        raise HTTPException(status_code=422, detail="لا توجد سجلات طلاب لاعتمادها")
    included_ids = {student.id for _entry, student in rows}
    eligible_ids = set(db.scalars(select(Student.id).where(
        Student.academic_stage == "preparatory", Student.student_status == "active")).all())
    missing_count = len(eligible_ids - included_ids)
    if missing_count:
        raise HTTPException(status_code=422, detail=f"لم يتم إدراج {missing_count} طالب مقيد بالفرقة الإعدادية في عملية التوزيع")
    unassigned = [s.university_number for e, s in rows if e.assigned_department_id is None]
    if unassigned:
        raise HTTPException(status_code=422, detail=f"يوجد {len(unassigned)} طالب دون قسم موزع إليه")
    saved_quotas = db.scalars(select(PreparatoryDistributionQuota).where(
        PreparatoryDistributionQuota.cycle_id == cycle_id)).all()
    if saved_quotas:
        quota_by_department = {q.department_id: q.capacity for q in saved_quotas}
        active_department_ids = set(db.scalars(select(Department.id).where(Department.is_active.is_(True))).all())
        if set(quota_by_department) != active_department_ids:
            raise HTTPException(status_code=422,
                detail="تغيرت قائمة الأقسام النشطة بعد تحديد السعات؛ حدّث الطاقة الاستيعابية وأعد مراجعة التوزيع")
        actual_counts = {}
        for entry, _student in rows:
            actual_counts[entry.assigned_department_id] = actual_counts.get(entry.assigned_department_id, 0) + 1
        for department_id, count in actual_counts.items():
            if department_id in quota_by_department and count > quota_by_department[department_id]:
                department = db.get(Department, department_id)
                raise HTTPException(status_code=422,
                    detail=f"تجاوزت أعداد الطلاب الطاقة الاستيعابية لقسم {department.name if department else department_id}")
    for entry, student in rows:
        if student.academic_stage != "preparatory":
            raise HTTPException(status_code=409, detail=f"الطالب {student.university_number} لم يعد بالمرحلة الإعدادية")
        department = db.get(Department, entry.assigned_department_id)
        if not department or not department.is_active:
            raise HTTPException(status_code=422, detail=f"القسم المخصص للطالب {student.university_number} غير مفعل")
    for entry, student in rows:
        old = {"academic_stage": student.academic_stage, "department_id": student.department_id,
               "academic_year": student.academic_year}
        transfer = StudentTransfer(student_id=student.id, from_stage="preparatory", to_stage="department",
            from_department_id=None, to_department_id=entry.assigned_department_id,
            transfer_date=cycle.decision_date, academic_year=cycle.academic_year,
            decision_number=cycle.decision_number, decision_date=cycle.decision_date,
            reason=f"توزيع الفرقة الإعدادية - {cycle.title}", created_by=user.id)
        db.add(transfer)
        student.academic_stage = "department"
        student.department_id = entry.assigned_department_id
        student.academic_year = cycle.academic_year
        audit(db, user, "distribution_approved", "student", student.id, old,
            {"academic_stage": "department", "department_id": entry.assigned_department_id,
             "cycle_id": cycle.id, "decision_number": cycle.decision_number},
            f"اعتماد قرار توزيع الفرقة الإعدادية: {cycle.title}")
    cycle.status = "approved"
    cycle.approved_at = datetime.utcnow()
    cycle.approved_by = user.id
    audit(db, user, "approve", "preparatory_distribution_cycle", cycle.id,
        old={"status": "draft"}, new=distribution_cycle_dict(cycle),
        reason=f"الجهة المعتمدة: {cycle.approving_authority}، القرار: {cycle.decision_number}")
    db.commit()
    return {"message": "تم اعتماد التوزيع وتحديث ملفات الطلاب مع حفظ تاريخ القرار",
        "cycle": distribution_cycle_dict(cycle), "assigned_students": len(rows)}
