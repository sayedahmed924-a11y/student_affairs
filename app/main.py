from contextlib import asynccontextmanager
from datetime import datetime
import json
from typing import Literal

from fastapi import Depends, FastAPI, Form, HTTPException, Query, File, UploadFile
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .database import Base, engine, get_db, SessionLocal
from .models import User, Department, Student, AuditLog
from .security import hash_password, verify_password, create_access_token
from .controllers.dependencies import current_user, require_admin, require_registrar, audit, student_dict
from .controllers.students_controller import router as students_router

DEPARTMENTS = [
    ("مدني", "CIV"), ("طبية", "MED"), ("حاسبات", "CMP"),
    ("ميكانيكا قوى", "PWR"), ("ميكانيكا إنتاج", "PRD"),
    ("اتصالات", "COM"), ("عمارة", "ARC"), ("بترول", "PET"),
    ("فلزات", "MET"), ("مناجم", "MIN")
]
Stage = Literal["preparatory", "department"]
StudentStatus = Literal["active", "suspended", "withdrawn", "graduated", "dismissed"]

class StudentCreate(BaseModel):
    university_number: str = Field(min_length=1, max_length=50)
    full_name: str = Field(min_length=2, max_length=220)
    academic_stage: Stage = "preparatory"
    department_id: int | None = None
    academic_year: str = Field(default="", max_length=20)
    student_status: StudentStatus = "active"

class StudentUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=220)
    academic_stage: Stage | None = None
    department_id: int | None = None
    academic_year: str | None = Field(default=None, max_length=20)
    student_status: StudentStatus | None = None

class DepartmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=2, max_length=30)
    sort_order: int = 0

class DepartmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    sort_order: int | None = None
    is_active: bool | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if not db.scalar(select(User).where(User.username == settings.admin_username)):
            db.add(User(username=settings.admin_username,
                        password_hash=hash_password(settings.admin_password),
                        display_name="مدير النظام", role="super_admin"))
        for index, (name, code) in enumerate(DEPARTMENTS, 1):
            if not db.scalar(select(Department).where(Department.code == code)):
                db.add(Department(name=name, code=code, sort_order=index))
        db.commit()
    yield

app = FastAPI(title=settings.app_name, lifespan=lifespan)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/login")

@app.get("/health")
def health():
    return {"status": "ok", "application": settings.app_name}

@app.post("/api/login")
def login(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == username, User.is_active.is_(True)))
    if not user or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="اسم المستخدم أو كلمة المرور غير صحيحة")
    return {"access_token": create_access_token(user.username), "token_type": "bearer",
            "display_name": user.display_name, "role": user.role}

@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return {"username": user.username, "display_name": user.display_name, "role": user.role}

@app.get("/api/departments")
def departments(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(Department).order_by(Department.sort_order, Department.name)).all()
    return [{"id": d.id, "name": d.name, "code": d.code, "is_active": d.is_active,
             "sort_order": d.sort_order} for d in rows]

@app.post("/api/departments", status_code=201)
def create_department(data: DepartmentCreate, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    department = Department(name=data.name.strip(), code=data.code.strip().upper(), sort_order=data.sort_order)
    db.add(department)
    try:
        db.flush()
        audit(db, user, "create", "department", department.id, new_value={"name": department.name, "code": department.code})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="اسم القسم أو رمزه مستخدم بالفعل")
    return {"id": department.id, "name": department.name, "code": department.code}

@app.patch("/api/departments/{department_id}")
def update_department(department_id: int, data: DepartmentUpdate, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    department = db.get(Department, department_id)
    if not department:
        raise HTTPException(status_code=404, detail="القسم غير موجود")
    old = {"name": department.name, "sort_order": department.sort_order, "is_active": department.is_active}
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(department, key, value)
    audit(db, user, "update", "department", department.id, old, {"name": department.name, "sort_order": department.sort_order, "is_active": department.is_active})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="اسم القسم مستخدم بالفعل")
    return {"id": department.id, "name": department.name, "is_active": department.is_active}


@app.get("/api/audit")
def list_audit(limit: int = Query(default=50, ge=1, le=200),
               db: Session = Depends(get_db), user: User = Depends(require_admin)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    return [{"id": x.id, "user_id": x.user_id, "action": x.action,
             "entity_type": x.entity_type, "entity_id": x.entity_id,
             "old_value": x.old_value, "new_value": x.new_value,
             "reason": x.reason, "created_at": x.created_at} for x in rows]



class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10, max_length=128)
    role: Literal["super_admin", "registrar", "viewer"] = "viewer"

class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=160)
    password: str | None = Field(default=None, min_length=10, max_length=128)
    role: Literal["super_admin", "registrar", "viewer"] | None = None
    is_active: bool | None = None

@app.get("/api/users")
def list_users(db: Session = Depends(get_db), user: User = Depends(require_admin)):
    rows = db.scalars(select(User).order_by(User.id)).all()
    return [{"id": x.id, "username": x.username, "display_name": x.display_name,
             "role": x.role, "is_active": x.is_active, "created_at": x.created_at} for x in rows]

@app.post("/api/users", status_code=201)
def create_user(data: UserCreate, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    username = data.username.strip()
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(status_code=409, detail="اسم المستخدم مستخدم بالفعل")
    account = User(username=username, display_name=data.display_name.strip(),
                   password_hash=hash_password(data.password), role=data.role, is_active=True)
    db.add(account)
    try:
        db.flush()
        audit(db, user, "create", "user", account.id,
              new_value={"username": account.username, "display_name": account.display_name, "role": account.role})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="اسم المستخدم مستخدم بالفعل")
    return {"id": account.id, "username": account.username, "display_name": account.display_name,
            "role": account.role, "is_active": account.is_active}

@app.patch("/api/users/{user_id}")
def update_user(user_id: int, data: UserUpdate, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    account = db.get(User, user_id)
    if not account:
        raise HTTPException(status_code=404, detail="الحساب غير موجود")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="لا توجد تغييرات")
    new_role = changes.get("role", account.role)
    new_active = changes.get("is_active", account.is_active)
    if account.id == user.id and new_active is False:
        raise HTTPException(status_code=400, detail="لا يمكنك إيقاف حسابك الحالي")
    if account.role == "super_admin" and (new_role != "super_admin" or new_active is False):
        active_admins = db.scalar(select(func.count(User.id)).where(User.role == "super_admin", User.is_active.is_(True))) or 0
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="لا يمكن إيقاف أو تخفيض صلاحية آخر مدير نظام")
    old = {"display_name": account.display_name, "role": account.role, "is_active": account.is_active}
    password = changes.pop("password", None)
    if password:
        account.password_hash = hash_password(password)
    for key, value in changes.items():
        setattr(account, key, value.strip() if isinstance(value, str) else value)
    new = {"display_name": account.display_name, "role": account.role, "is_active": account.is_active}
    audit(db, user, "update", "user", account.id, old, new,
          reason="تغيير كلمة المرور" if password else None)
    db.commit()
    return {"id": account.id, "username": account.username, **new}

class ImportStudent(BaseModel):
    university_number: str
    full_name: str
    academic_stage: Stage = "preparatory"
    department_code: str | None = None
    academic_year: str = ""
    student_status: StudentStatus = "active"

class ImportBatch(BaseModel):
    rows: list[ImportStudent] = Field(min_length=1, max_length=5000)

@app.post("/api/students/import/preview")
async def preview_student_import(file: UploadFile = File(...), user: User = Depends(require_admin)):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=415, detail="ارفع ملف Excel بصيغة .xlsx")
    try:
        from openpyxl import load_workbook
        raw = await file.read()
        if len(raw) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="الحد الأقصى لحجم الملف 10 ميجابايت")
        from io import BytesIO
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
        sheet = workbook.active
        values = list(sheet.iter_rows(values_only=True))
        workbook.close()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="تعذر قراءة ملف Excel؛ تأكد من سلامة الملف")
    if not values:
        raise HTTPException(status_code=400, detail="الملف فارغ")
    aliases = {
        "university_number": {"university_number", "student_number", "الرقم الجامعي", "رقم الطالب", "الكود"},
        "full_name": {"full_name", "name", "اسم الطالب", "الاسم"},
        "academic_stage": {"academic_stage", "stage", "المرحلة", "الفرقة"},
        "department_code": {"department_code", "department", "القسم", "رمز القسم"},
        "academic_year": {"academic_year", "year", "العام الدراسي", "العام"},
        "student_status": {"student_status", "status", "الحالة"},
    }
    headers = [str(v).strip().lower() if v is not None else "" for v in values[0]]
    mapping = {}
    for index, header in enumerate(headers):
        for key, names in aliases.items():
            if header in names:
                mapping[key] = index
    if "university_number" not in mapping or "full_name" not in mapping:
        raise HTTPException(status_code=422, detail="يجب أن يحتوي الصف الأول على عمود الرقم الجامعي وعمود اسم الطالب")
    rows, errors = [], []
    seen = set()
    for line_no, row in enumerate(values[1:], start=2):
        if not any(v is not None and str(v).strip() for v in row):
            continue
        def cell(key, default=""):
            idx = mapping.get(key)
            value = row[idx] if idx is not None and idx < len(row) else default
            return str(value).strip() if value is not None else default
        item = {
            "university_number": cell("university_number"),
            "full_name": cell("full_name"),
            "academic_stage": cell("academic_stage", "preparatory") or "preparatory",
            "department_code": cell("department_code") or None,
            "academic_year": cell("academic_year"),
            "student_status": cell("student_status", "active") or "active",
        }
        row_errors = []
        if not item["university_number"]: row_errors.append("الرقم الجامعي فارغ")
        if not item["full_name"]: row_errors.append("اسم الطالب فارغ")
        if item["university_number"] in seen: row_errors.append("الرقم الجامعي مكرر داخل الملف")
        seen.add(item["university_number"])
        if item["academic_stage"] not in ("preparatory", "department"):
            row_errors.append("المرحلة يجب أن تكون preparatory أو department")
        if item["student_status"] not in ("active", "suspended", "withdrawn", "graduated", "dismissed"):
            row_errors.append("حالة الطالب غير معروفة")
        if item["academic_stage"] == "preparatory" and item["department_code"]:
            row_errors.append("طالب الإعدادي لا يرتبط بقسم")
        if item["academic_stage"] == "department" and not item["department_code"]:
            row_errors.append("يجب تحديد رمز القسم لطالب مرحلة القسم")
        rows.append({"row_number": line_no, **item, "errors": row_errors})
        if row_errors: errors.append({"row_number": line_no, "errors": row_errors})
    return {"total_rows": len(rows), "valid_rows": len(rows)-len(errors),
            "error_rows": len(errors), "rows": rows, "errors": errors,
            "note": "هذه معاينة فقط؛ لم يتم حفظ أي بيانات"}

@app.post("/api/students/import/commit")
def commit_student_import(batch: ImportBatch, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    numbers = [r.university_number.strip() for r in batch.rows]
    if any(not n for n in numbers):
        raise HTTPException(status_code=422, detail="يوجد رقم جامعي فارغ")
    if len(numbers) != len(set(numbers)):
        raise HTTPException(status_code=409, detail="يوجد رقم جامعي مكرر داخل ملف الاستيراد")
    existing = set(db.scalars(select(Student.university_number).where(Student.university_number.in_(numbers))).all())
    if existing:
        raise HTTPException(status_code=409, detail={"message": "بعض الأرقام الجامعية مسجلة مسبقًا", "numbers": sorted(existing)[:50]})
    departments = {d.code: d for d in db.scalars(select(Department).where(Department.is_active.is_(True))).all()}
    prepared = []
    for index, row in enumerate(batch.rows, start=1):
        number, name = row.university_number.strip(), row.full_name.strip()
        if not name:
            raise HTTPException(status_code=422, detail=f"اسم الطالب فارغ في السطر {index}")
        code = row.department_code.strip().upper() if row.department_code else None
        if row.academic_stage == "preparatory" and code:
            raise HTTPException(status_code=422, detail=f"طالب الإعدادي لا يرتبط بقسم في السطر {index}")
        if row.academic_stage == "department" and (not code or code not in departments):
            raise HTTPException(status_code=422, detail=f"رمز القسم غير صحيح في السطر {index}: {code or ''}")
        prepared.append(Student(university_number=number, full_name=name,
            academic_stage=row.academic_stage,
            department_id=departments[code].id if code else None,
            academic_year=row.academic_year.strip(), student_status=row.student_status))
    try:
        db.add_all(prepared)
        db.flush()
        for student in prepared:
            audit(db, user, "import", "student", student.id,
                  new_value=student_dict(student), reason="استيراد جماعي من Excel")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="فشل الاستيراد بالكامل بسبب تعارض في البيانات؛ لم يتم حفظ أي صف")
    return {"inserted": len(prepared), "message": "تم اعتماد الاستيراد بالكامل"}

from .controllers.pages import router as pages_router

app.include_router(pages_router)
app.include_router(students_router)
