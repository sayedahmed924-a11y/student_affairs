from contextlib import asynccontextmanager
from datetime import datetime, date, time, timedelta, timezone
from zoneinfo import ZoneInfo
from io import BytesIO
import json
from typing import Literal

from fastapi import Depends, FastAPI, Form, HTTPException, Query, File, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, or_, func, text, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .config import settings
from .database import Base, engine, get_db, SessionLocal
from .models import User, Department, Student, AuditLog, AcademicEvent, DocumentRequest, DocumentApproval, DocumentSequence, IssuedDocument, StudentProfile, StudentFinancialRecord, StudentArchive, StudentDocument, ExcelImportBatch, ExcelImportRow, FeeCatalogItem
from .security import hash_password, verify_password, create_access_token, ALGORITHM

DEPARTMENTS = [
    ("مدني", "CIV"), ("طبية", "MED"), ("حاسبات", "CMP"),
    ("ميكانيكا قوى", "PWR"), ("ميكانيكا إنتاج", "PRD"),
    ("اتصالات", "COM"), ("عمارة", "ARC"), ("بترول", "PET"),
    ("فلزات", "MET"), ("غازات", "GAS"), ("مناجم", "MIN")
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
    # Lightweight forward-compatible migration for existing installations.
    with engine.begin() as connection:
        existing_columns = {column["name"] for column in inspect(engine).get_columns("users")}
        if "department_id" not in existing_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN department_id INTEGER REFERENCES departments(id)"))
        if "department_group" not in existing_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN department_group VARCHAR(40)"))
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
app.mount("/static", StaticFiles(directory=Path(__file__).resolve().parent / "static"), name="static")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/login")

def current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
        username = payload.get("sub")
    except JWTError:
        raise HTTPException(status_code=401, detail="جلسة غير صالحة")
    if not username:
        raise HTTPException(status_code=401, detail="جلسة غير صالحة")
    user = db.scalar(select(User).where(User.username == username, User.is_active.is_(True)))
    if not user:
        raise HTTPException(status_code=401, detail="المستخدم غير موجود أو موقوف")
    return user

def require_admin(user: User = Depends(current_user)):
    if user.role != "super_admin":
        raise HTTPException(status_code=403, detail="هذه العملية متاحة لمدير النظام فقط")
    return user

def require_registrar(user: User = Depends(current_user)):
    if user.role not in ("super_admin", "registrar", "staff"):
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية تنفيذ هذه العملية")
    return user

def audit(db: Session, user: User, action: str, entity_type: str, entity_id: str,
          old_value=None, new_value=None, reason=None):
    db.add(AuditLog(user_id=user.id, action=action, entity_type=entity_type,
                    entity_id=str(entity_id),
                    old_value=json.dumps(old_value, ensure_ascii=False, default=str) if old_value is not None else None,
                    new_value=json.dumps(new_value, ensure_ascii=False, default=str) if new_value is not None else None,
                    reason=reason))

def student_dict(s: Student):
    return {"id": s.id, "university_number": s.university_number, "full_name": s.full_name,
            "academic_stage": s.academic_stage, "department_id": s.department_id,
            "academic_year": s.academic_year, "student_status": s.student_status,
            "created_at": s.created_at, "updated_at": s.updated_at}

PET_GAS_MINES_CODES = {"PET", "GAS", "MIN"}

def ensure_student_scope(db: Session, user: User, student: Student):
    if user.role == "super_admin":
        return
    if user.role != "registrar":
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية الوصول إلى ملفات الطلاب")
    if user.department_group == "PET_GAS_MINES":
        department = db.get(Department, student.department_id) if student.department_id else None
        if not department or department.code not in PET_GAS_MINES_CODES:
            raise HTTPException(status_code=403, detail="هذا الملف خارج نطاق قسم البترول والغازات والمناجم")
        return
    if not user.department_id or student.department_id != user.department_id:
        raise HTTPException(status_code=403, detail="لا يمكنك الوصول إلا إلى ملفات القسم المسند إليك")

def ensure_department_scope(db: Session, user: User, stage: str, department_id: int | None):
    if user.role == "super_admin":
        return
    if user.role != "registrar" or not department_id or stage != "department":
        raise HTTPException(status_code=403, detail="موظف القسم لا يملك صلاحية تسجيل أو إدارة طلاب خارج قسمه")
    if user.department_group == "PET_GAS_MINES":
        target = db.get(Department, department_id)
        if not target or target.code not in PET_GAS_MINES_CODES:
            raise HTTPException(status_code=403, detail="يمكنك إدارة أقسام البترول والغازات والمناجم فقط")
        return
    if user.department_id != department_id:
        raise HTTPException(status_code=403, detail="لا يمكنك تسجيل طالب في قسم آخر")

def validate_student_department(db: Session, stage: str, department_id: int | None):
    if stage == "preparatory" and department_id is not None:
        raise HTTPException(status_code=422, detail="الفرقة الإعدادية مرحلة عامة ولا ترتبط بقسم")
    if stage == "department":
        if department_id is None:
            raise HTTPException(status_code=422, detail="يجب اختيار القسم للطالب بعد الإعدادي")
        department = db.get(Department, department_id)
        if not department or not department.is_active:
            raise HTTPException(status_code=422, detail="القسم غير موجود أو غير مفعل")

@app.get("/health")
def health():
    return {"status": "ok", "application": settings.app_name}

@app.post("/api/login")
def login(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == username, User.is_active.is_(True)))
    if not user or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="اسم المستخدم أو كلمة المرور غير صحيحة")
    return {"access_token": create_access_token(user.username), "token_type": "bearer",
            "display_name": user.display_name, "role": user.role,
            "department_id": user.department_id, "department_group": user.department_group}

@app.get("/api/me")
def me(user: User = Depends(current_user)):
    department = db.get(Department, user.department_id) if user.department_id else None
    return {"username": user.username, "display_name": user.display_name, "role": user.role,
            "department_id": user.department_id, "department_name": department.name if department else None,
            "department_group": user.department_group}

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

@app.get("/api/students")
def list_students(q: str | None = Query(default=None, max_length=120),
                  stage: Stage | None = None, status: StudentStatus | None = None,
                  department_id: int | None = None,
                  page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
                  db: Session = Depends(get_db), user: User = Depends(current_user)):
    stmt = select(Student)
    count_stmt = select(func.count(Student.id))
    filters = []
    if q and q.strip():
        term = f"%{q.strip()}%"
        filters.append(or_(Student.full_name.ilike(term), Student.university_number.ilike(term)))
    if stage: filters.append(Student.academic_stage == stage)
    if status: filters.append(Student.student_status == status)
    if department_id: filters.append(Student.department_id == department_id)
    if user.role == "registrar":
        if user.department_group == "PET_GAS_MINES":
            allowed_ids = db.scalars(select(Department.id).where(Department.code.in_(PET_GAS_MINES_CODES))).all()
            filters.append(Student.department_id.in_(allowed_ids))
        elif user.department_id:
            filters.append(Student.department_id == user.department_id)
        else:
            raise HTTPException(status_code=403, detail="لم يتم إسناد قسم إلى حسابك؛ راجع مدير النظام")
    elif user.role != "super_admin":
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية عرض ملفات الطلاب")
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    total = db.scalar(count_stmt) or 0
    rows = db.scalars(stmt.order_by(Student.id.desc()).offset((page-1)*page_size).limit(page_size)).all()
    return {"items": [student_dict(s) for s in rows], "total": total, "page": page, "page_size": page_size}

@app.post("/api/students", status_code=201)
def create_student(data: StudentCreate, db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    number = data.university_number.strip()
    name = data.full_name.strip()
    if not number or not name:
        raise HTTPException(status_code=422, detail="الرقم الجامعي والاسم مطلوبان")
    validate_student_department(db, data.academic_stage, data.department_id)
    ensure_department_scope(db, user, data.academic_stage, data.department_id)
    if user.department_group == "PET_GAS_MINES":
        dept = db.get(Department, data.department_id) if data.department_id else None
        if not dept or dept.code not in PET_GAS_MINES_CODES: raise HTTPException(status_code=403, detail="يمكنك التسجيل في البترول والغازات والمناجم فقط")
    if db.scalar(select(Student).where(Student.university_number == number)):
        raise HTTPException(status_code=409, detail="الرقم الجامعي مسجل لطالب آخر")
    student = Student(university_number=number, full_name=name, academic_stage=data.academic_stage,
                      department_id=data.department_id, academic_year=data.academic_year.strip(),
                      student_status=data.student_status)
    db.add(student)
    try:
        db.flush()
        audit(db, user, "create", "student", student.id, new_value=student_dict(student))
        db.commit()
        db.refresh(student)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="تعذر الحفظ: الرقم الجامعي مكرر")
    return student_dict(student)

@app.get("/api/students/{student_id}")
def get_student(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student: raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    return student_dict(student)

@app.put("/api/students/{student_id}")
def update_student(student_id: int, data: StudentUpdate, db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    student = db.get(Student, student_id)
    if not student: raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    changes = data.model_dump(exclude_unset=True)
    if not changes: raise HTTPException(status_code=400, detail="لا توجد بيانات للتعديل")
    next_stage = changes.get("academic_stage", student.academic_stage)
    next_department = changes.get("department_id", student.department_id)
    validate_student_department(db, next_stage, next_department)
    ensure_department_scope(db, user, next_stage, next_department)
    old = student_dict(student)
    for key, value in changes.items():
        if isinstance(value, str): value = value.strip()
        setattr(student, key, value)
    audit(db, user, "update", "student", student.id, old, student_dict(student))
    db.commit()
    db.refresh(student)
    return student_dict(student)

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
    department_id: int | None = None
    department_group: Literal["PET_GAS_MINES"] | None = None

class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=160)
    password: str | None = Field(default=None, min_length=10, max_length=128)
    role: Literal["super_admin", "registrar", "viewer"] | None = None
    is_active: bool | None = None
    department_id: int | None = None
    department_group: Literal["PET_GAS_MINES"] | None = None

@app.get("/api/users")
def list_users(db: Session = Depends(get_db), user: User = Depends(require_admin)):
    rows = db.scalars(select(User).order_by(User.id)).all()
    departments_by_id = {d.id: d.name for d in db.scalars(select(Department)).all()}
    return [{"id": x.id, "username": x.username, "display_name": x.display_name,
             "role": x.role, "department_id": x.department_id,
             "department_name": departments_by_id.get(x.department_id),
             "department_group": x.department_group, "is_active": x.is_active,
             "created_at": x.created_at} for x in rows]

@app.post("/api/users", status_code=201)
def create_user(data: UserCreate, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    username = data.username.strip()
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(status_code=409, detail="اسم المستخدم مستخدم بالفعل")
    if data.role == "registrar":
        if bool(data.department_id) == bool(data.department_group):
            raise HTTPException(status_code=422, detail="يجب إسناد قسم واحد أو مجموعة البترول والغازات والمناجم")
        if data.department_id:
            dept = db.get(Department, data.department_id)
            if not dept or not dept.is_active or dept.code in PET_GAS_MINES_CODES:
                raise HTTPException(status_code=422, detail="القسم غير صالح؛ الأقسام الثلاثة لها إسناد جماعي مستقل")
            if db.scalar(select(User).where(User.role == "registrar", User.is_active.is_(True), User.department_id == data.department_id)):
                raise HTTPException(status_code=409, detail="يوجد بالفعل موظف نشط مسند لهذا القسم")
        if data.department_group and db.scalar(select(User).where(User.role == "registrar", User.is_active.is_(True), User.department_group == data.department_group)):
            raise HTTPException(status_code=409, detail="يوجد بالفعل موظف نشط مسؤول عن مجموعة البترول والغازات والمناجم")
    elif data.department_id or data.department_group:
        raise HTTPException(status_code=422, detail="إسناد القسم متاح لحساب موظف شؤون الطلاب فقط")
    account = User(username=username, display_name=data.display_name.strip(),
                   password_hash=hash_password(data.password), role=data.role, is_active=True,
                   department_id=data.department_id, department_group=data.department_group)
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
            "role": account.role, "department_id": account.department_id, "department_group": account.department_group, "is_active": account.is_active}

@app.patch("/api/users/{user_id}")
def update_user(user_id: int, data: UserUpdate, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    account = db.get(User, user_id)
    if not account:
        raise HTTPException(status_code=404, detail="الحساب غير موجود")
    changes = data.model_dump(exclude_unset=True)
    if "role" in changes and changes["role"] != "registrar":
        changes.setdefault("department_id", None)
        changes.setdefault("department_group", None)
    if not changes:
        raise HTTPException(status_code=400, detail="لا توجد تغييرات")
    new_role = changes.get("role", account.role)
    new_active = changes.get("is_active", account.is_active)
    next_department = changes.get("department_id", account.department_id)
    next_group = changes.get("department_group", account.department_group)
    if next_department and next_group:
        raise HTTPException(status_code=422, detail="لا يمكن إسناد قسم ومجموعة في الوقت نفسه")
    if new_role == "registrar":
        if not next_department and not next_group:
            raise HTTPException(status_code=422, detail="موظف شؤون الطلاب يحتاج إلى إسناد قسم")
        if next_department:
            dept = db.get(Department, next_department)
            if not dept or not dept.is_active or dept.code in PET_GAS_MINES_CODES:
                raise HTTPException(status_code=422, detail="القسم غير صالح لهذا الإسناد")
            conflict = db.scalar(select(User).where(User.id != account.id, User.role == "registrar",
                User.is_active.is_(True), User.department_id == next_department))
            if conflict: raise HTTPException(status_code=409, detail="القسم مسند بالفعل لموظف آخر")
        if next_group:
            conflict = db.scalar(select(User).where(User.id != account.id, User.role == "registrar",
                User.is_active.is_(True), User.department_group == next_group))
            if conflict: raise HTTPException(status_code=409, detail="المجموعة مسندة بالفعل لموظف آخر")
    elif next_department or next_group:
        raise HTTPException(status_code=422, detail="أزل إسناد القسم عند تغيير الدور إلى مدير أو عرض فقط")
    if account.id == user.id and new_active is False:
        raise HTTPException(status_code=400, detail="لا يمكنك إيقاف حسابك الحالي")
    if account.role == "super_admin" and (new_role != "super_admin" or new_active is False):
        active_admins = db.scalar(select(func.count(User.id)).where(User.role == "super_admin", User.is_active.is_(True))) or 0
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="لا يمكن إيقاف أو تخفيض صلاحية آخر مدير نظام")
    old = {"display_name": account.display_name, "role": account.role, "is_active": account.is_active, "department_id": account.department_id, "department_group": account.department_group}
    password = changes.pop("password", None)
    if password:
        account.password_hash = hash_password(password)
    for key, value in changes.items():
        setattr(account, key, value.strip() if isinstance(value, str) else value)
    new = {"display_name": account.display_name, "role": account.role, "is_active": account.is_active, "department_id": account.department_id, "department_group": account.department_group}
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

@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse("""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>شؤون الطلاب</title>
<style>
*{box-sizing:border-box}body{font-family:Tahoma,Arial;background:#f2f5f9;margin:0;color:#172033}
main{max-width:1100px;margin:24px auto;padding:16px}.card{background:white;border-radius:14px;padding:20px;margin:12px 0;box-shadow:0 5px 24px #10204010}
h1,h2{color:#174b70}input,select,button{padding:11px;border:1px solid #ccd5df;border-radius:8px;font:inherit;margin:4px}
input,select{max-width:100%}button{background:#176b87;color:white;border:0;cursor:pointer}button.secondary{background:#526579}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px}.hidden{display:none}
table{width:100%;border-collapse:collapse;margin-top:12px}td,th{padding:10px;border-bottom:1px solid #e7edf3;text-align:right}
small,.muted{color:#68788c}#message{font-weight:bold}
</style><main><section class="card"><h1>نظام شؤون الطلاب</h1><p class="muted">Student Affairs Pro — شبكة محلية</p>
<form id="login" class="grid"><input name="username" placeholder="اسم المستخدم" value="admin" required>
<input name="password" type="password" placeholder="كلمة المرور" required><button>دخول</button></form>
<p id="message"></p></section>
<section id="workspace" class="hidden">
<div class="card"><h2>إضافة طالب</h2><form id="studentForm" class="grid">
<input name="university_number" placeholder="الرقم الجامعي" required>
<input name="full_name" placeholder="اسم الطالب بالكامل" required>
<select name="academic_stage"><option value="preparatory">الفرقة الإعدادية</option><option value="department">مرحلة القسم</option></select>
<select name="department_id" id="department"><option value="">اختر القسم (لطلاب الأقسام)</option></select>
<input name="academic_year" placeholder="العام الدراسي مثال 2026-2027">
<select name="student_status"><option value="active">مقيد</option><option value="suspended">موقوف</option><option value="withdrawn">منسحب</option><option value="graduated">خريج</option><option value="dismissed">مفصول</option></select>
<button>حفظ الطالب</button></form></div>
<div class="card"><h2>ملفات الطلاب</h2><form id="search" class="grid">
<input name="q" placeholder="بحث بالاسم أو الرقم الجامعي">
<select name="stage"><option value="">كل المراحل</option><option value="preparatory">إعدادي</option><option value="department">قسم</option></select>
<select name="status"><option value="">كل الحالات</option><option value="active">مقيد</option><option value="suspended">موقوف</option><option value="withdrawn">منسحب</option><option value="graduated">خريج</option><option value="dismissed">مفصول</option></select>
<button class="secondary">بحث</button></form><p id="count" class="muted"></p>
<div style="overflow:auto"><table><thead><tr><th>الرقم الجامعي</th><th>اسم الطالب</th><th>المرحلة</th><th>العام</th><th>الحالة</th></tr></thead><tbody id="students"></tbody></table></div>
</div><div class="card"><h2>الأقسام</h2><ul id="departments"></ul></div>
</section></main><script>
let token='';const msg=document.getElementById('message'),workspace=document.getElementById('workspace');
const headers=()=>({Authorization:'Bearer '+token,'Content-Type':'application/json'});
async function api(url,options={}){const r=await fetch(url,{...options,headers:{...headers(),...(options.headers||{})}});const j=await r.json();if(!r.ok)throw Error(j.detail||'حدث خطأ');return j}
async function load(){const [ds,ss]=await Promise.all([api('/api/departments'),api('/api/students?page_size=100')]);
document.getElementById('department').innerHTML='<option value="">اختر القسم (لطلاب الأقسام)</option>'+ds.filter(d=>d.is_active).map(d=>'<option value="'+d.id+'">'+d.name+'</option>').join('');
document.getElementById('departments').innerHTML=ds.map(d=>'<li>'+d.name+(d.is_active?'':' (موقوف)')+'</li>').join('');render(ss)}
function render(data){document.getElementById('count').textContent='عدد النتائج: '+data.total;
document.getElementById('students').innerHTML=data.items.map(s=>'<tr><td>'+esc(s.university_number)+'</td><td>'+esc(s.full_name)+'</td><td>'+(s.academic_stage==='preparatory'?'إعدادي':'قسم')+'</td><td>'+esc(s.academic_year||'')+'</td><td>'+esc(s.student_status)+'</td></tr>').join('')}
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
document.getElementById('login').onsubmit=async e=>{e.preventDefault();try{const r=await fetch('/api/login',{method:'POST',body:new FormData(e.target)}),j=await r.json();if(!r.ok)throw Error(j.detail);token=j.access_token;workspace.classList.remove('hidden');msg.textContent='مرحبًا '+j.display_name;await load()}catch(x){msg.textContent=x.message}};
document.getElementById('studentForm').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target),o=Object.fromEntries(f);o.department_id=o.department_id?Number(o.department_id):null;try{await api('/api/students',{method:'POST',body:JSON.stringify(o)});msg.textContent='تم حفظ الطالب';e.target.reset();await load()}catch(x){msg.textContent=x.message}};
document.getElementById('search').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target),p=new URLSearchParams();for(const [k,v] of f)if(v)p.set(k,v);try{render(await api('/api/students?'+p.toString()))}catch(x){msg.textContent=x.message}};
</script></html>""")


# ---------------- Unified academic history and narrative statement ----------------
import hashlib

AcademicEventType = Literal[
    "enrollment", "annual_result", "department_transfer", "semester_registration",
    "course_result", "warning", "excuse", "suspension", "status_change", "graduation", "other"
]

class AcademicEventCreate(BaseModel):
    event_type: AcademicEventType
    event_date: datetime | None = None
    academic_year: str = Field(default="", max_length=20)
    semester: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=240)
    details: dict = Field(default_factory=dict)
    source_type: Literal["manual", "excel", "decision", "legacy_import"] = "manual"
    source_reference: str = Field(default="", max_length=240)
    source_file: str = Field(default="", max_length=240)
    source_row: int | None = Field(default=None, ge=1)
    decision_number: str = Field(default="", max_length=100)
    decision_date: datetime | None = None
    approval_status: Literal["approved", "pending", "rejected", "unverified"] = "unverified"
    reason: str = Field(default="", max_length=2000)

def _event_payload(e: AcademicEvent):
    try:
        details = json.loads(e.details_json or "{}")
    except (TypeError, ValueError):
        details = {}
    return {
        "id": e.id, "event_type": e.event_type, "event_date": e.event_date,
        "academic_year": e.academic_year, "semester": e.semester, "title": e.title,
        "details": details, "source_type": e.source_type,
        "source_reference": e.source_reference, "source_file": e.source_file,
        "source_row": e.source_row, "decision_number": e.decision_number,
        "decision_date": e.decision_date, "approval_status": e.approval_status,
        "created_at": e.created_at
    }

def _event_dedup_key(student_id: int, data: AcademicEventCreate) -> str:
    # Stable identity for repeated imports of the same source fact.
    identity = {
        "student": student_id, "type": data.event_type,
        "date": data.event_date.isoformat() if data.event_date else "",
        "year": data.academic_year.strip(), "semester": data.semester.strip(),
        "title": data.title.strip(), "details": data.details,
        "decision": data.decision_number.strip()
    }
    canonical = json.dumps(identity, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

@app.post("/api/students/{student_id}/academic-events", status_code=201)
def add_academic_event(student_id: int, data: AcademicEventCreate,
                       db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    if data.event_type in ("excuse", "suspension", "warning", "department_transfer") and data.approval_status == "approved" and not (data.decision_number or data.source_reference):
        raise HTTPException(status_code=422, detail="القرار المعتمد يحتاج رقم قرار أو مرجع مستند")
    if data.event_type in ("annual_result", "course_result") and len(data.reason.strip()) < 5:
        raise HTTPException(status_code=422, detail="تسجيل أو تصحيح النتائج يحتاج سببًا موثقًا")
    if data.event_type in ("annual_result", "course_result") and not (data.source_reference.strip() or data.source_file.strip()):
        raise HTTPException(status_code=422, detail="النتائج تحتاج مرجع كشف أو مستند مصدر")
    if data.event_type in ("annual_result", "course_result") and data.approval_status == "approved" and not data.decision_number.strip():
        raise HTTPException(status_code=422, detail="لا تعتمد نتيجة رسميًا دون رقم قرار أو محضر اعتماد")
    if data.approval_status == "approved" and user.role != "super_admin":
        raise HTTPException(status_code=403, detail="اعتماد الوقائع الأكاديمية من اختصاص مدير النظام");
    key = _event_dedup_key(student_id, data)
    existing = db.scalar(select(AcademicEvent).where(
        AcademicEvent.student_id == student_id, AcademicEvent.dedup_key == key))
    if existing:
        return {"duplicate": True, "event": _event_payload(existing),
                "message": "هذه الواقعة مسجلة بالفعل؛ لم تتم إضافتها مرة أخرى"}
    event = AcademicEvent(
        student_id=student_id, event_type=data.event_type, event_date=data.event_date,
        academic_year=data.academic_year.strip(), semester=data.semester.strip(),
        title=data.title.strip(), details_json=json.dumps(data.details, ensure_ascii=False, default=str),
        source_type=data.source_type, source_reference=data.source_reference.strip(),
        source_file=data.source_file.strip(), source_row=data.source_row,
        decision_number=data.decision_number.strip(), decision_date=data.decision_date,
        approval_status=data.approval_status, dedup_key=key, created_by=user.id)
    db.add(event)
    try:
        db.flush()
        audit(db, user, "create", "academic_event", event.id,
              new_value=_event_payload(event), reason=data.reason.strip() or "إضافة واقعة إلى السجل الأكاديمي التاريخي")
        db.commit()
        db.refresh(event)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="تعارض أثناء تسجيل الواقعة؛ أعد تحميل السجل")
    return {"duplicate": False, "event": _event_payload(event), "message": "تم تسجيل الواقعة"}


class AcademicEventReview(BaseModel):
    approval_status: Literal["approved", "rejected"]
    reason: str = Field(min_length=5, max_length=2000)

@app.post("/api/students/{student_id}/academic-events/{event_id}/review")
def review_academic_event(student_id: int, event_id: int, data: AcademicEventReview,
                          db: Session = Depends(get_db), user: User = Depends(require_admin)):
    event = db.scalar(select(AcademicEvent).where(
        AcademicEvent.id == event_id, AcademicEvent.student_id == student_id))
    if not event:
        raise HTTPException(status_code=404, detail="الواقعة الأكاديمية غير موجودة")
    if event.approval_status == "rejected":
        raise HTTPException(status_code=409, detail="لا يمكن اعتماد واقعة مرفوضة؛ أضف واقعة جديدة موثقة")
    if data.approval_status == "approved":
        if event.event_type in ("annual_result", "course_result") and not event.decision_number.strip():
            raise HTTPException(status_code=422, detail="لا يمكن اعتماد النتيجة دون رقم قرار أو محضر اعتماد")
        if event.event_type in ("annual_result", "course_result") and not (event.source_reference.strip() or event.source_file.strip()):
            raise HTTPException(status_code=422, detail="لا يمكن اعتماد النتيجة دون مصدر موثق")
    old = {"approval_status": event.approval_status}
    event.approval_status = data.approval_status
    audit(db, user, "review", "academic_event", event.id, old,
          {"approval_status": event.approval_status}, data.reason.strip())
    db.commit()
    db.refresh(event)
    return {"event": _event_payload(event), "message": "تم تسجيل قرار المراجعة في سجل التدقيق"}

@app.get("/api/students/{student_id}/academic-events")
def list_academic_events(student_id: int, db: Session = Depends(get_db),
                         user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    rows = db.scalars(select(AcademicEvent).where(
        AcademicEvent.student_id == student_id).order_by(
        AcademicEvent.event_date.is_(None), AcademicEvent.event_date,
        AcademicEvent.academic_year, AcademicEvent.semester, AcademicEvent.id)).all()
    return [_event_payload(e) for e in rows]

@app.get("/api/students/{student_id}/academic-statement")
def academic_statement(student_id: int, as_of: datetime | None = None,
                       db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    cutoff = as_of or datetime.utcnow()
    dept = db.get(Department, student.department_id) if student.department_id else None
    rows = db.scalars(select(AcademicEvent).where(
        AcademicEvent.student_id == student_id,
        (AcademicEvent.event_date.is_(None)) | (AcademicEvent.event_date <= cutoff)
    ).order_by(AcademicEvent.event_date.is_(None), AcademicEvent.event_date,
               AcademicEvent.academic_year, AcademicEvent.semester, AcademicEvent.id)).all()
    events = [_event_payload(e) for e in rows]

    # Merge exact duplicate semester markers and flag conflicting semester records.
    semester_groups = {}
    for e in events:
        if e["event_type"] == "semester_registration" and e["academic_year"] and e["semester"]:
            k = (e["event_type"], e["academic_year"], e["semester"])
            semester_groups.setdefault(k, []).append(e)
    duplicate_ids, conflicts = set(), []
    for key, group in semester_groups.items():
        signatures = {json.dumps(x["details"], ensure_ascii=False, sort_keys=True, default=str) for x in group}
        if len(group) > 1 and len(signatures) == 1:
            duplicate_ids.update(x["id"] for x in group[1:])
        elif len(group) > 1 and len(signatures) > 1:
            conflicts.append({"event_type": key[0], "academic_year": key[1], "semester": key[2],
                              "event_ids": [x["id"] for x in group],
                              "message": "توجد سجلات متعددة للفصل؛ يلزم مراجعة مصدرها قبل اعتماد نتيجة موحدة"})
    events = [e for e in events if e["id"] not in duplicate_ids]

    labels = {
        "enrollment": "قيد الطالب", "annual_result": "النتيجة السنوية",
        "department_transfer": "التوزيع على القسم التخصصي",
        "semester_registration": "التسجيل بالفصل الدراسي", "course_result": "نتائج المقررات",
        "warning": "إنذار أكاديمي", "excuse": "عذر معتمد",
        "suspension": "إيقاف القيد", "status_change": "تغيير الحالة",
        "graduation": "التخرج", "other": "واقعة أخرى"
    }
    paragraphs = []
    if student.created_at:
        paragraphs.append(f"قُيّد الطالب {student.full_name}، رقم جامعي {student.university_number}، بملف شؤون الطلاب.")
    if not events:
        paragraphs.append("لا تتوافر في السجل الأكاديمي وقائع تاريخية تفصيلية كافية لإعداد تسلسل دراسي موثق.")
    for e in events:
        if e["approval_status"] == "rejected":
            continue
        date_text = e["event_date"].strftime("%Y-%m-%d") if e["event_date"] else "تاريخ غير متاح"
        period = " — ".join(x for x in [e["academic_year"], e["semester"]] if x)
        title = e["title"] or labels.get(e["event_type"], "واقعة")
        d = e["details"]
        sentence = f"بتاريخ {date_text}"
        if period: sentence += f" خلال {period}"
        sentence += f": {title}."
        if e["event_type"] == "department_transfer":
            sentence += f" القسم المسجل: {d.get('department_name', 'غير محدد')}."
        if e["event_type"] in ("annual_result", "course_result"):
            sentence += f" النتيجة المسجلة: {d.get('result', 'غير متاحة')}."
        if e["event_type"] == "semester_registration":
            sentence += " تم تسجيل الفصل الدراسي وفق الواقعة المسجلة."
        if e["event_type"] == "warning":
            sentence += f" مستوى الإنذار: {d.get('level', 'غير محدد')}."
        if e["event_type"] in ("excuse", "suspension"):
            sentence += f" حالة الاعتماد: {e['approval_status']}."
        if e["decision_number"]:
            sentence += f" القرار رقم {e['decision_number']}."
        paragraphs.append(sentence)

    latest_gpa = next((e["details"].get("gpa") for e in reversed(events)
                       if e["approval_status"] == "approved" and e["details"].get("gpa") is not None), None)
    latest_hours = next((e["details"].get("earned_hours") for e in reversed(events)
                         if e["approval_status"] == "approved" and e["details"].get("earned_hours") is not None), None)
    current_status = {"active":"مقيد", "suspended":"موقوف القيد", "withdrawn":"منسحب",
                      "graduated":"خريج", "dismissed":"مفصول"}.get(student.student_status, "غير محدد")
    paragraphs.append(
        f"وحتى تاريخ {cutoff.strftime('%Y-%m-%d')}، الحالة المسجلة بالنظام: {current_status}، "
        f"والمرحلة: {'إعدادي' if student.academic_stage == 'preparatory' else 'مرحلة القسم'}، "
        f"والقسم: {dept.name if dept else 'غير متاح'}. "
        f"المعدل التراكمي: {latest_gpa if latest_gpa is not None else 'غير متاح بالسجل التاريخي'}، "
        f"والساعات المجتازة: {latest_hours if latest_hours is not None else 'غير متاحة بالسجل التاريخي'}."
    )
    missing = []
    if any(e["approval_status"] in ("pending", "unverified") for e in events): missing.append("وقائع أكاديمية تنتظر المراجعة أو الاعتماد")
    if not any(e["event_type"] == "annual_result" and e["approval_status"] == "approved" for e in events): missing.append("النتائج السنوية المعتمدة")
    if not any(e["event_type"] == "semester_registration" for e in events): missing.append("التسجيلات الفصلية")
    if latest_gpa is None: missing.append("المعدل التراكمي")
    if latest_hours is None: missing.append("الساعات المجتازة")
    if not any(e["event_type"] == "department_transfer" for e in events) and student.academic_stage == "department":
        missing.append("تفاصيل قرار التوزيع على القسم")
    if missing:
        paragraphs.append("تنبيه استكمال: لا تتوافر حاليًا بيانات موثقة عن " + "، ".join(missing) + ".")
    paragraphs.append(
        "وقد حُرر هذا البيان استنادًا إلى الوقائع المسجلة والمراجع والقرارات المرتبطة بها في النظام "
        "حتى تاريخ الاستخراج الموضح أعلاه، ولا يُعد إثباتًا لأي واقعة غير مدعومة بمستند أو سجل معتمد."
    )
    return {
        "student": student_dict(student), "as_of": cutoff,
        "department_name": dept.name if dept else None,
        "narrative": "\n\n".join(paragraphs),
        "events": events, "missing_data": missing, "conflicts": conflicts,
        "deduplicated_event_ids": sorted(duplicate_ids),
        "data_quality": "needs_review" if missing or conflicts else "complete"
    }


class AcademicEventImportBatch(BaseModel):
    student_university_number: str = Field(min_length=1, max_length=50)
    source_file: str = Field(min_length=1, max_length=240)
    rows: list[AcademicEventCreate] = Field(min_length=1, max_length=5000)

@app.post("/api/academic-events/import")
def import_academic_events(batch: AcademicEventImportBatch,
                           db: Session = Depends(get_db), user: User = Depends(require_admin)):
    student = db.scalar(select(Student).where(
        Student.university_number == batch.student_university_number.strip()))
    if not student:
        raise HTTPException(status_code=404, detail="الطالب صاحب الرقم الجامعي غير موجود")
    created, duplicates = [], 0
    try:
        for row_number, data in enumerate(batch.rows, start=1):
            data = data.model_copy(update={
                "source_type": "excel", "source_file": batch.source_file,
                "source_row": row_number + 1
            })
            key = _event_dedup_key(student.id, data)
            existing = db.scalar(select(AcademicEvent).where(
                AcademicEvent.student_id == student.id, AcademicEvent.dedup_key == key))
            if existing:
                duplicates += 1
                continue
            event = AcademicEvent(
                student_id=student.id, event_type=data.event_type, event_date=data.event_date,
                academic_year=data.academic_year.strip(), semester=data.semester.strip(),
                title=data.title.strip(), details_json=json.dumps(data.details, ensure_ascii=False, default=str),
                source_type="excel", source_reference=data.source_reference.strip(),
                source_file=batch.source_file, source_row=row_number + 1,
                decision_number=data.decision_number.strip(), decision_date=data.decision_date,
                approval_status=data.approval_status, dedup_key=key, created_by=user.id)
            db.add(event)
            db.flush()
            created.append(event.id)
            audit(db, user, "import", "academic_event", event.id,
                  new_value=_event_payload(event), reason=f"استيراد من {batch.source_file} صف {row_number+1}")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="تعارض أثناء الاستيراد؛ تم التراجع عن العملية")
    return {"student_id": student.id, "inserted": len(created), "duplicates_skipped": duplicates,
            "event_ids": created, "message": "اكتمل الاستيراد مع الاحتفاظ بمصدر كل صف"}



# مركز إصدار المستندات والقرارات
class DocumentDraftCreate(BaseModel):
    document_type: Literal["internal_memo", "academic_statement", "decision", "other"] = "other"
    title: str = Field(min_length=3, max_length=240)
    student_id: int | None = None
    student_university_number: str | None = Field(default=None, max_length=50)
    body: str = Field(min_length=1, max_length=20000)

class DocumentAction(BaseModel):
    comment: str = Field(default="", max_length=2000)

def _document_payload(db: Session, item: DocumentRequest):
    student = db.get(Student, item.student_id) if item.student_id else None
    issued = db.scalar(select(IssuedDocument).where(IssuedDocument.request_id == item.id))
    return {
        "id": item.id, "document_type": item.document_type, "title": item.title,
        "student_id": item.student_id, "student_name": student.full_name if student else None,
        "university_number": student.university_number if student else None,
        "body": item.body, "status": item.status, "created_by": item.created_by,
        "created_at": item.created_at, "submitted_at": item.submitted_at,
        "approvals": [{"action": a.action, "actor_id": a.actor_id,
                       "comment": a.comment, "created_at": a.created_at}
                      for a in db.scalars(select(DocumentApproval).where(
                          DocumentApproval.request_id == item.id).order_by(DocumentApproval.id)).all()],
        "issued": ({"id": issued.id, "serial_number": issued.serial_number,
                    "issued_at": issued.issued_at, "issued_by": issued.issued_by} if issued else None)
    }

@app.get("/api/documents")
def list_document_requests(status: str | None = None, q: str | None = Query(default=None, max_length=120),
                           db: Session = Depends(get_db), user: User = Depends(current_user)):
    stmt = select(DocumentRequest).order_by(DocumentRequest.id.desc())
    if user.role == "registrar":
        if user.department_group == "PET_GAS_MINES":
            allowed_ids = db.scalars(select(Department.id).where(Department.code.in_(PET_GAS_MINES_CODES))).all()
            allowed_students = select(Student.id).where(Student.department_id.in_(allowed_ids))
        elif user.department_id:
            allowed_students = select(Student.id).where(Student.department_id == user.department_id)
        else:
            raise HTTPException(status_code=403, detail="لم يتم إسناد قسم إلى حسابك")
        stmt = stmt.where(DocumentRequest.student_id.in_(allowed_students))
    elif user.role != "super_admin":
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية عرض الطلبات")
    if status:
        stmt = stmt.where(DocumentRequest.status == status)
    rows = db.scalars(stmt.limit(300)).all()
    payload = [_document_payload(db, x) for x in rows]
    if q:
        term = q.strip().casefold()
        payload = [x for x in payload if term in x["title"].casefold()
                   or term in (x["student_name"] or "").casefold()
                   or term in (x["university_number"] or "").casefold()
                   or (x["issued"] and term in x["issued"]["serial_number"].casefold())]
    return payload

@app.post("/api/documents", status_code=201)
def create_document_request(data: DocumentDraftCreate, db: Session = Depends(get_db),
                            user: User = Depends(require_registrar)):
    student_id = data.student_id
    if data.student_university_number:
        student = db.scalar(select(Student).where(
            Student.university_number == data.student_university_number.strip()))
        if not student:
            raise HTTPException(status_code=404, detail="الرقم الجامعي غير مسجل")
        if student_id and student_id != student.id:
            raise HTTPException(status_code=422, detail="بيانات الطالب غير متطابقة")
        student_id = student.id
    if student_id:
        linked_student = db.get(Student, student_id)
        if not linked_student:
            raise HTTPException(status_code=404, detail="الطالب غير موجود")
        ensure_student_scope(db, user, linked_student)
    item = DocumentRequest(document_type=data.document_type, title=data.title.strip(),
                           student_id=student_id, body=data.body.strip(),
                           status="draft", created_by=user.id)
    db.add(item)
    db.flush()
    audit(db, user, "create", "document_request", item.id,
          new_value={"type": item.document_type, "title": item.title, "student_id": item.student_id})
    db.commit()
    db.refresh(item)
    return _document_payload(db, item)

@app.post("/api/documents/{request_id}/submit")
def submit_document_request(request_id: int, data: DocumentAction,
                            db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    item = db.get(DocumentRequest, request_id)
    if not item: raise HTTPException(status_code=404, detail="طلب المستند غير موجود")
    if item.created_by != user.id and user.role != "super_admin":
        raise HTTPException(status_code=403, detail="لا يمكن إرسال طلب أنشأه مستخدم آخر")
    if item.status != "draft": raise HTTPException(status_code=409, detail="لا يمكن إرسال الطلب بهذه الحالة")
    item.status = "under_review"
    item.submitted_at = datetime.utcnow()
    db.add(DocumentApproval(request_id=item.id, action="submitted", actor_id=user.id, comment=data.comment))
    audit(db, user, "submit", "document_request", item.id, new_value={"status": item.status})
    db.commit()
    return _document_payload(db, item)

@app.post("/api/documents/{request_id}/approve")
def approve_document_request(request_id: int, data: DocumentAction,
                             db: Session = Depends(get_db), user: User = Depends(require_admin)):
    item = db.get(DocumentRequest, request_id)
    if not item: raise HTTPException(status_code=404, detail="طلب المستند غير موجود")
    if item.status != "under_review": raise HTTPException(status_code=409, detail="الطلب ليس قيد المراجعة")
    if item.created_by == user.id:
        raise HTTPException(status_code=403, detail="لا يجوز اعتماد مستند أنشأته بنفسك")
    item.status = "approved"
    db.add(DocumentApproval(request_id=item.id, action="approved", actor_id=user.id, comment=data.comment))
    audit(db, user, "approve", "document_request", item.id, new_value={"status": item.status}, reason=data.comment)
    db.commit()
    return _document_payload(db, item)

@app.post("/api/documents/{request_id}/reject")
def reject_document_request(request_id: int, data: DocumentAction,
                            db: Session = Depends(get_db), user: User = Depends(require_admin)):
    item = db.get(DocumentRequest, request_id)
    if not item: raise HTTPException(status_code=404, detail="طلب المستند غير موجود")
    if item.status != "under_review": raise HTTPException(status_code=409, detail="الطلب ليس قيد المراجعة")
    item.status = "rejected"
    db.add(DocumentApproval(request_id=item.id, action="rejected", actor_id=user.id, comment=data.comment))
    audit(db, user, "reject", "document_request", item.id, new_value={"status": item.status}, reason=data.comment)
    db.commit()
    return _document_payload(db, item)

@app.post("/api/documents/{request_id}/issue")
def issue_document_request(request_id: int, db: Session = Depends(get_db),
                           user: User = Depends(require_admin)):
    item = db.scalar(select(DocumentRequest).where(
        DocumentRequest.id == request_id).with_for_update())
    if not item: raise HTTPException(status_code=404, detail="طلب المستند غير موجود")
    if item.status != "approved": raise HTTPException(status_code=409, detail="يجب اعتماد الطلب قبل الإصدار")
    if item.created_by == user.id: raise HTTPException(status_code=403, detail="يجب أن يصدر المستند مستخدم غير منشئ الطلب")
    if db.scalar(select(IssuedDocument).where(IssuedDocument.request_id == item.id)):
        raise HTTPException(status_code=409, detail="سبق إصدار هذا الطلب")
    year = datetime.utcnow().year
    db.execute(pg_insert(DocumentSequence).values(
        document_type=item.document_type, sequence_year=year, next_value=1
    ).on_conflict_do_nothing(index_elements=["document_type", "sequence_year"]))
    sequence = db.scalar(select(DocumentSequence).where(
        DocumentSequence.document_type == item.document_type,
        DocumentSequence.sequence_year == year).with_for_update())
    number = sequence.next_value
    sequence.next_value += 1
    student = db.get(Student, item.student_id) if item.student_id else None
    snapshot = {
        "title": item.title, "document_type": item.document_type, "body": item.body,
        "student": ({"id": student.id, "full_name": student.full_name,
                     "university_number": student.university_number,
                     "academic_stage": student.academic_stage,
                     "academic_year": student.academic_year} if student else None),
        "created_by": item.created_by, "approved_by": user.id,
        "issued_at": datetime.utcnow().isoformat(), "template_version": "internal-v1"
    }
    serial = f"{item.document_type.upper()}-{year}-{number:06d}"
    issued = IssuedDocument(request_id=item.id, serial_number=serial,
                            document_type=item.document_type, title=item.title,
                            student_id=item.student_id,
                            snapshot_json=json.dumps(snapshot, ensure_ascii=False),
                            issued_by=user.id)
    db.add(issued)
    item.status = "issued"
    db.add(DocumentApproval(request_id=item.id, action="issued", actor_id=user.id, comment=""))
    audit(db, user, "issue", "issued_document", serial, new_value=snapshot,
          reason="إصدار نسخة ثابتة من بيانات المستند")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="حدث تعارض في الترقيم؛ أعد المحاولة")
    db.refresh(issued)
    return {"id": issued.id, "serial_number": issued.serial_number, "issued_at": issued.issued_at}

@app.get("/api/issued-documents/{issued_id}/print", response_class=HTMLResponse)
def print_issued_document(issued_id: int, db: Session = Depends(get_db),
                          user: User = Depends(current_user)):
    issued = db.get(IssuedDocument, issued_id)
    if not issued: raise HTTPException(status_code=404, detail="المستند الصادر غير موجود")
    snap = json.loads(issued.snapshot_json)
    student = snap.get("student") or {}
    if student.get("id"):
        linked_student = db.get(Student, student["id"])
        if linked_student: ensure_student_scope(db, user, linked_student)
        elif user.role != "super_admin": raise HTTPException(status_code=403, detail="ليس لديك صلاحية عرض هذا المستند")
    def safe(value):
        return (str(value or "").replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))
    body = "<br>".join(safe(line) for line in snap["body"].splitlines())
    student_html = (f"<p>اسم الطالب: {safe(student.get('full_name'))} — الرقم الجامعي: "
                    f"{safe(student.get('university_number'))}</p>" if student else "")
    return f"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
    <title>{safe(issued.title)}</title><style>body{{font-family:Tahoma,Arial;max-width:850px;margin:40px auto;line-height:2;color:#172b3d}}
    header{{text-align:center;border-bottom:2px solid #234;padding-bottom:18px}}.meta{{margin:24px 0}}
    .body{{white-space:normal;min-height:220px;border:1px solid #ddd;padding:24px}}
    footer{{margin-top:55px;display:flex;justify-content:space-between}}@media print{{button{{display:none}}body{{margin:15mm}}}}</style>
    <button onclick="window.print()">طباعة / حفظ PDF</button><header><h2>مركز إصدار المستندات والقرارات</h2>
    <h1>{safe(issued.title)}</h1><p>رقم الإصدار: {safe(issued.serial_number)}</p></header>
    <div class="meta">{student_html}<p>تاريخ الإصدار: {issued.issued_at.strftime('%Y-%m-%d')}</p></div>
    <div class="body">{body}</div><footer><span>نسخة صادرة محفوظة بالنظام</span><span>لا تتضمن هذه النسخة توقيعًا أو ختمًا رسميًا</span></footer></html>"""



# Daily work dashboard: backed by actual audit records
WORK_ACTION_LABELS = {
    "create": "إنشاء", "update": "تعديل", "import": "استيراد",
    "submit": "إرسال للمراجعة", "approve": "اعتماد", "reject": "رفض",
    "issue": "إصدار", "delete": "حذف"
}
WORK_ENTITY_LABELS = {
    "student": "ملف طالب", "academic_event": "واقعة أكاديمية",
    "document_request": "طلب مستند", "issued_document": "مستند صادر",
    "department": "قسم علمي", "user": "حساب مستخدم",
    "payment": "عملية مالية"
}

def _work_period(date_from: date | None, date_to: date | None):
    local_tz = ZoneInfo("Africa/Cairo")
    today = datetime.now(local_tz).date()
    start = date_from or date_to or today
    end = date_to or date_from or today
    if start > end:
        raise HTTPException(status_code=422, detail="تاريخ البداية يجب ألا يتجاوز تاريخ النهاية")
    if (end - start).days > 366:
        raise HTTPException(status_code=422, detail="الحد الأقصى للفترة 366 يومًا")
    start_local = datetime.combine(start, time.min, tzinfo=local_tz)
    end_local = datetime.combine(end + timedelta(days=1), time.min, tzinfo=local_tz)
    start_utc = start_local.astimezone(timezone.utc).replace(tzinfo=None)
    end_utc = end_local.astimezone(timezone.utc).replace(tzinfo=None)
    return start_utc, end_utc, start, end

def _work_rows(db: Session, start_dt: datetime, end_dt: datetime, q: str | None = None,
               category: str | None = None, actor_id: int | None = None):
    stmt = (select(AuditLog, User.display_name).outerjoin(User, User.id == AuditLog.user_id)
            .where(AuditLog.created_at >= start_dt, AuditLog.created_at < end_dt))
    if actor_id is not None:
        stmt = stmt.where(AuditLog.user_id == actor_id)
    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(5000)
    logs = db.execute(stmt).all()
    rows = []
    for log, actor_name in logs:
        try: old = json.loads(log.old_value or "{}")
        except (ValueError, TypeError): old = {}
        try: new = json.loads(log.new_value or "{}")
        except (ValueError, TypeError): new = {}
        student = None
        if log.entity_type == "student":
            st = db.get(Student, int(log.entity_id)) if str(log.entity_id).isdigit() else None
            student = ({"full_name": st.full_name, "university_number": st.university_number} if st else
                       {"full_name": new.get("full_name") or old.get("full_name"),
                        "university_number": new.get("university_number") or old.get("university_number")})
        elif log.entity_type == "academic_event":
            ev = db.get(AcademicEvent, int(log.entity_id)) if str(log.entity_id).isdigit() else None
            if ev:
                st = db.get(Student, ev.student_id)
                student = {"full_name": st.full_name, "university_number": st.university_number} if st else None
                new.setdefault("event_title", ev.title)
        elif log.entity_type == "document_request":
            req = db.get(DocumentRequest, int(log.entity_id)) if str(log.entity_id).isdigit() else None
            if req and req.student_id:
                st = db.get(Student, req.student_id)
                student = {"full_name": st.full_name, "university_number": st.university_number} if st else None
            new.setdefault("document_title", req.title if req else new.get("title"))
        elif log.entity_type == "issued_document":
            issued = db.scalar(select(IssuedDocument).where(IssuedDocument.serial_number == log.entity_id))
            if issued and issued.student_id:
                st = db.get(Student, issued.student_id)
                student = {"full_name": st.full_name, "university_number": st.university_number} if st else None
        entity_label = WORK_ENTITY_LABELS.get(log.entity_type, log.entity_type)
        row = {
            "id": log.id, "created_at": log.created_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Africa/Cairo")).isoformat(),
            "employee": actor_name or ("النظام" if log.user_id is None else "مستخدم محذوف"),
            "user_id": log.user_id, "action": log.action,
            "action_label": WORK_ACTION_LABELS.get(log.action, log.action),
            "entity_type": log.entity_type, "entity_label": entity_label,
            "entity_id": log.entity_id,
            "description": str(new.get("event_title") or new.get("document_title") or new.get("title")
                               or new.get("full_name") or log.reason or entity_label),
            "student_name": student.get("full_name") if student else None,
            "student_number": student.get("university_number") if student else None,
            "result": ("تم الإصدار" if log.entity_type == "issued_document" and log.action == "issue"
                       else "تم التسجيل" if log.action in ("create", "import")
                       else "تم التحديث" if log.action == "update" else "تمت المعالجة")
        }
        if category:
            allowed = {
                "documents": ("document_request", "issued_document"),
                "students": ("student",), "academic": ("academic_event",),
                "finance": ("payment",), "imports": ("student", "academic_event")
            }
            if log.entity_type not in allowed.get(category, (category,)): continue
            if category == "imports" and log.action != "import": continue
        if q and q.casefold() not in " ".join(str(v or "") for v in row.values()).casefold(): continue
        rows.append(row)
    return rows

@app.get("/api/daily-work")
def daily_work_report(date_from: date | None = None, date_to: date | None = None,
                      q: str | None = Query(default=None, max_length=120),
                      category: str | None = Query(default=None, max_length=30),
                      db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role not in ("super_admin", "registrar"):
        raise HTTPException(status_code=403, detail="ليس لديك صلاحية عرض سجل الأعمال")
    start_dt, end_dt, start, end = _work_period(date_from, date_to)
    actor_scope = user.id if user.role == "registrar" else None
    rows = _work_rows(db, start_dt, end_dt, q.strip() if q and q.strip() else None, category, actor_scope)
    log_stmt = select(AuditLog).where(AuditLog.created_at >= start_dt, AuditLog.created_at < end_dt)
    if actor_scope is not None:
        log_stmt = log_stmt.where(AuditLog.user_id == actor_scope)
    logs = db.scalars(log_stmt).all()
    pending_stmt = select(func.count(DocumentRequest.id)).where(
        DocumentRequest.status.in_(("draft", "under_review", "approved")))
    overdue_stmt = select(func.count(DocumentRequest.id)).where(
        DocumentRequest.status.in_(("draft", "under_review", "approved")),
        DocumentRequest.created_at < datetime.utcnow() - timedelta(hours=48))
    if actor_scope is not None:
        pending_stmt = pending_stmt.where(DocumentRequest.created_by == actor_scope)
        overdue_stmt = overdue_stmt.where(DocumentRequest.created_by == actor_scope)
    pending = db.scalar(pending_stmt) or 0
    overdue = db.scalar(overdue_stmt) or 0
    by_type = {}
    for x in logs:
        label = WORK_ENTITY_LABELS.get(x.entity_type, x.entity_type)
        by_type[label] = by_type.get(label, 0) + 1
    staff = {}
    for row in rows: staff[row["employee"]] = staff.get(row["employee"], 0) + 1
    summary = {
        "completed_actions": sum(1 for x in logs if not (x.entity_type == "document_request" and x.action == "create")),
        "issued_documents": sum(1 for x in logs if x.entity_type == "issued_document" and x.action == "issue"),
        "pending_transactions": pending, "overdue_transactions": overdue,
        "total_logged_events": len(logs), "by_type": by_type
    }
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "summary": summary,
            "staff": ([{"employee": k, "actions": v} for k, v in sorted(staff.items(), key=lambda z: z[1], reverse=True)]
                      if user.role == "super_admin" else []),
            "items": rows, "truncated": len(rows) >= 5000, "financial_tracking_available": False}

@app.get("/api/daily-work/export.xlsx")
def export_daily_work(date_from: date | None = None, date_to: date | None = None,
                      q: str | None = Query(default=None, max_length=120),
                      category: str | None = Query(default=None, max_length=30),
                      db: Session = Depends(get_db), user: User = Depends(require_admin)):
    from openpyxl import Workbook
    start_dt, end_dt, start, end = _work_period(date_from, date_to)
    rows = _work_rows(db, start_dt, end_dt, q.strip() if q and q.strip() else None, category)
    wb = Workbook()
    ws = wb.active
    ws.title = "سجل الأعمال"
    ws.append(["التاريخ والوقت", "الموظف", "الإجراء", "نوع العملية", "اسم الطالب",
               "الرقم الجامعي", "الوصف", "النتيجة", "المرجع"])
    for x in reversed(rows):
        ws.append([x["created_at"], x["employee"], x["action_label"], x["entity_label"],
                   x["student_name"], x["student_number"], x["description"], x["result"], x["entity_id"]])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for col, width in zip("ABCDEFGHI", [22, 24, 20, 22, 30, 18, 40, 18, 18]):
        ws.column_dimensions[col].width = width
    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    filename = f"daily-work-{start.isoformat()}-{end.isoformat()}.xlsx"
    return StreamingResponse(stream, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---------------- Student data management: profiles, controlled edits, history, finance, archive ----------------
from pydantic import model_validator

class StudentManagedUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=220)
    academic_stage: Stage | None = None
    department_id: int | None = None
    academic_year: str | None = Field(default=None, max_length=20)
    student_status: StudentStatus | None = None
    nationality: str | None = Field(default=None, max_length=100)
    national_id: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=2000)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=180)
    reason: str = Field(min_length=5, max_length=1000)
    source_reference: str = Field(default="", max_length=240)

class FinancialRecordCreate(BaseModel):
    record_type: Literal["fee", "discount", "payment", "receipt", "adjustment"] 
    amount: str = Field(min_length=1, max_length=40)
    academic_year: str = Field(default="", max_length=20)
    reference_number: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=1000)
    attachment_name: str = Field(default="", max_length=240)

class ArchiveStudentRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)

class ExcelSyncRow(BaseModel):
    university_number: str = Field(min_length=1, max_length=50)
    full_name: str = Field(min_length=2, max_length=220)
    academic_stage: Stage = "preparatory"
    department_code: str | None = None
    academic_year: str = ""
    student_status: StudentStatus = "active"
    nationality: str = ""
    national_id: str = ""
    address: str = ""
    phone: str = ""
    email: str = ""

class ExcelSyncCommit(BaseModel):
    rows: list[ExcelSyncRow] = Field(min_length=1, max_length=5000)
    mode: Literal["update_existing", "insert_new", "both"] = "both"
    reason: str = Field(min_length=5, max_length=1000)

def managed_student_snapshot(db: Session, student: Student):
    profile = db.scalar(select(StudentProfile).where(StudentProfile.student_id == student.id))
    return {
        "university_number": student.university_number, "full_name": student.full_name,
        "academic_stage": student.academic_stage, "department_id": student.department_id,
        "academic_year": student.academic_year, "student_status": student.student_status,
        "nationality": profile.nationality if profile else "",
        "national_id": profile.national_id if profile else "",
        "address": profile.address if profile else "", "phone": profile.phone if profile else "",
        "email": profile.email if profile else ""
    }

def apply_managed_snapshot(db: Session, student: Student, snapshot: dict):
    for key in ("full_name", "academic_stage", "department_id", "academic_year", "student_status"):
        if key in snapshot:
            setattr(student, key, snapshot[key])
    profile_fields = ("nationality", "national_id", "address", "phone", "email")
    profile_values = {k: snapshot.get(k, "") or "" for k in profile_fields if k in snapshot}
    profile = db.scalar(select(StudentProfile).where(StudentProfile.student_id == student.id))
    if profile_values and (any(profile_values.values()) or profile):
        if not profile:
            profile = StudentProfile(student_id=student.id)
            db.add(profile)
        for key, value in profile_values.items():
            setattr(profile, key, value)

@app.patch("/api/students/{student_id}/managed")
def managed_update_student(student_id: int, data: StudentManagedUpdate,
                           db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    old = managed_student_snapshot(db, student)
    incoming = data.model_dump(exclude={"reason", "source_reference"}, exclude_unset=True)
    merged = {**old, **incoming}
    validate_student_department(db, merged["academic_stage"], merged["department_id"])
    ensure_department_scope(db, user, merged["academic_stage"], merged["department_id"])
    if user.department_group == "PET_GAS_MINES":
        target_department = db.get(Department, merged["department_id"]) if merged["department_id"] else None
        if not target_department or target_department.code not in PET_GAS_MINES_CODES:
            raise HTTPException(status_code=403, detail="يمكنك إدارة طلاب البترول والغازات والمناجم فقط")
    if merged["email"] and "@" not in merged["email"]:
        raise HTTPException(status_code=422, detail="البريد الإلكتروني غير صحيح")
    if merged == old:
        raise HTTPException(status_code=400, detail="لا توجد تغييرات لاعتمادها")
    apply_managed_snapshot(db, student, merged)
    audit(db, user, "update", "student", student.id, old, merged,
          reason=f"{data.reason.strip()} | المصدر: {data.source_reference.strip() or 'غير مرفق'}")
    db.commit()
    db.refresh(student)
    return {"student": student_dict(student), "old_value": old, "new_value": merged,
            "message": "تم اعتماد التعديل وتسجيل النسخة السابقة"}

@app.get("/api/students/{student_id}/managed")
def get_managed_student(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    return managed_student_snapshot(db, student)

@app.get("/api/students/{student_id}/change-history")
def student_change_history(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    rows = db.scalars(select(AuditLog).where(
        AuditLog.entity_type == "student", AuditLog.entity_id == str(student_id)
    ).order_by(AuditLog.id.desc()).limit(300)).all()
    users = {u.id: u.display_name for u in db.scalars(select(User)).all()}
    return [{
        "id": x.id, "employee": users.get(x.user_id, "مستخدم غير معروف"),
        "created_at": x.created_at, "action": x.action, "old_value": x.old_value,
        "new_value": x.new_value, "reason": x.reason
    } for x in rows]

@app.post("/api/students/{student_id}/change-history/{audit_id}/restore")
def restore_student_version(student_id: int, audit_id: int, data: ArchiveStudentRequest,
                            db: Session = Depends(get_db), user: User = Depends(require_admin)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    entry = db.scalar(select(AuditLog).where(
        AuditLog.id == audit_id, AuditLog.entity_type == "student",
        AuditLog.entity_id == str(student_id)))
    if not entry or not entry.old_value:
        raise HTTPException(status_code=404, detail="النسخة السابقة غير متاحة للاستعادة")
    try:
        previous = json.loads(entry.old_value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="تعذر قراءة النسخة السابقة")
    student = db.get(Student, student_id)
    current = managed_student_snapshot(db, student)
    if "university_number" in previous and previous["university_number"] != student.university_number:
        raise HTTPException(status_code=409, detail="لا يمكن استعادة رقم جامعي مختلف من سجل تاريخي")
    apply_managed_snapshot(db, student, previous)
    audit(db, user, "restore", "student", student.id, current, previous,
          reason=f"استعادة نسخة سابقة من سجل التعديل رقم {audit_id}: {data.reason.strip()}")
    db.commit()
    return {"message": "تمت استعادة النسخة السابقة مع الاحتفاظ بسجل العملية الجديدة"}

@app.post("/api/students/{student_id}/archive")
def archive_student(student_id: int, data: ArchiveStudentRequest,
                    db: Session = Depends(get_db), user: User = Depends(require_admin)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    record = db.scalar(select(StudentArchive).where(StudentArchive.student_id == student_id))
    if record and record.archived:
        raise HTTPException(status_code=409, detail="الطالب مؤرشف بالفعل")
    if not record:
        record = StudentArchive(student_id=student_id, reason=data.reason.strip(), archived_by=user.id)
        db.add(record)
    else:
        record.archived, record.reason, record.archived_by, record.archived_at = True, data.reason.strip(), user.id, datetime.utcnow()
    audit(db, user, "archive", "student", student.id, new_value={"archived": True}, reason=data.reason.strip())
    db.commit()
    return {"message": "تمت أرشفة ملف الطالب دون حذف بياناته"}

@app.post("/api/students/{student_id}/unarchive")
def unarchive_student(student_id: int, data: ArchiveStudentRequest,
                      db: Session = Depends(get_db), user: User = Depends(require_admin)):
    record = db.scalar(select(StudentArchive).where(StudentArchive.student_id == student_id))
    if not record or not record.archived:
        raise HTTPException(status_code=404, detail="ملف الطالب غير مؤرشف")
    record.archived = False
    record.reason = data.reason.strip()
    audit(db, user, "unarchive", "student", student_id, new_value={"archived": False}, reason=data.reason.strip())
    db.commit()
    return {"message": "تمت إعادة تفعيل ملف الطالب"}

@app.post("/api/students/{student_id}/finance", status_code=201)
def add_student_finance(student_id: int, data: FinancialRecordCreate,
                        db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    try:
        amount = float(data.amount.replace(",", ""))
        if amount < 0:
            raise ValueError()
    except ValueError:
        raise HTTPException(status_code=422, detail="قيمة المبلغ يجب أن تكون رقمًا موجبًا أو صفرًا")
    row = StudentFinancialRecord(student_id=student_id, record_type=data.record_type,
        amount=f"{amount:.2f}", academic_year=data.academic_year.strip(),
        reference_number=data.reference_number.strip(), note=data.note.strip(),
        attachment_name=data.attachment_name.strip(), created_by=user.id)
    db.add(row)
    db.flush()
    audit(db, user, "create", "student_finance", row.id,
          new_value={"student_id": student_id, "record_type": row.record_type,
                     "amount": row.amount, "academic_year": row.academic_year,
                     "reference_number": row.reference_number, "attachment_name": row.attachment_name},
          reason=row.note or "إضافة حركة مالية")
    db.commit()
    return {"id": row.id, "student_id": row.student_id, "record_type": row.record_type,
            "amount": row.amount, "academic_year": row.academic_year,
            "reference_number": row.reference_number, "note": row.note,
            "attachment_name": row.attachment_name, "created_at": row.created_at}

@app.get("/api/students/{student_id}/finance")
def list_student_finance(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    rows = db.scalars(select(StudentFinancialRecord).where(
        StudentFinancialRecord.student_id == student_id
    ).order_by(StudentFinancialRecord.id.desc())).all()
    return [{"id": x.id, "record_type": x.record_type, "amount": x.amount,
             "academic_year": x.academic_year, "reference_number": x.reference_number,
             "note": x.note, "attachment_name": x.attachment_name,
             "created_at": x.created_at} for x in rows]

@app.post("/api/students/import/sync-preview")
async def preview_student_sync(file: UploadFile = File(...),
                               db: Session = Depends(get_db), user: User = Depends(require_admin)):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=415, detail="ارفع ملف Excel بصيغة .xlsx")
    raw = await file.read()
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="الحد الأقصى 10 ميجابايت")
    try:
        from openpyxl import load_workbook
        wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
        values = list(wb.active.iter_rows(values_only=True))
        wb.close()
    except Exception:
        raise HTTPException(status_code=400, detail="تعذر قراءة ملف Excel")
    if not values:
        raise HTTPException(status_code=400, detail="الملف فارغ")
    aliases = {
        "university_number": {"university_number", "student_number", "الرقم الجامعي", "رقم الطالب", "الكود"},
        "full_name": {"full_name", "name", "اسم الطالب", "الاسم"},
        "academic_stage": {"academic_stage", "stage", "المرحلة", "الفرقة"},
        "department_code": {"department_code", "department", "القسم", "رمز القسم"},
        "academic_year": {"academic_year", "year", "العام الدراسي", "العام"},
        "student_status": {"student_status", "status", "الحالة"},
        "nationality": {"nationality", "الجنسية"}, "national_id": {"national_id", "الرقم القومي"},
        "address": {"address", "العنوان"}, "phone": {"phone", "الهاتف", "الموبايل"},
        "email": {"email", "البريد الإلكتروني"}
    }
    headers = [str(v).strip().lower() if v is not None else "" for v in values[0]]
    mapping = {key: i for i, h in enumerate(headers) for key, names in aliases.items() if h in names}
    if "university_number" not in mapping or "full_name" not in mapping:
        raise HTTPException(status_code=422, detail="يلزم وجود عمودي الرقم الجامعي واسم الطالب")
    departments = {d.code: d.id for d in db.scalars(select(Department).where(Department.is_active.is_(True))).all()}
    seen, rows = set(), []
    for line, source in enumerate(values[1:], start=2):
        if not any(v is not None and str(v).strip() for v in source):
            continue
        def val(key, default=""):
            i = mapping.get(key)
            return str(source[i]).strip() if i is not None and i < len(source) and source[i] is not None else default
        item = {"university_number": val("university_number"), "full_name": val("full_name"),
                "academic_stage": val("academic_stage", "preparatory") or "preparatory",
                "department_code": val("department_code").upper() or None,
                "academic_year": val("academic_year"), "student_status": val("student_status", "active") or "active",
                "nationality": val("nationality"), "national_id": val("national_id"),
                "address": val("address"), "phone": val("phone"), "email": val("email")}
        errors = []
        if not item["university_number"]: errors.append("الرقم الجامعي فارغ")
        if not item["full_name"]: errors.append("اسم الطالب فارغ")
        if item["university_number"] in seen: errors.append("الرقم الجامعي مكرر داخل الملف")
        seen.add(item["university_number"])
        if item["academic_stage"] not in ("preparatory", "department"): errors.append("مرحلة غير صحيحة")
        if item["student_status"] not in ("active", "suspended", "withdrawn", "graduated", "dismissed"): errors.append("حالة غير صحيحة")
        if item["academic_stage"] == "preparatory" and item["department_code"]: errors.append("طالب الإعدادي لا يرتبط بقسم")
        if item["academic_stage"] == "department" and item["department_code"] not in departments: errors.append("رمز القسم غير معروف")
        existing = db.scalar(select(Student).where(Student.university_number == item["university_number"])) if item["university_number"] else None
        old = managed_student_snapshot(db, existing) if existing else None
        new = dict(item)
        if existing:
            new["department_id"] = departments.get(item["department_code"]) if item["department_code"] else None
            new.pop("department_code", None)
            diffs = [{"field": k, "old": old.get(k), "new": new.get(k)}
                     for k in new if k in old and (old.get(k) or "") != (new.get(k) or "")]
            action = "update" if diffs else "unchanged"
        else:
            diffs = []
            action = "create"
        rows.append({"row_number": line, "action": action, "old": old, "new": item,
                     "differences": diffs, "errors": errors})
    return {"total_rows": len(rows), "create_count": sum(x["action"]=="create" and not x["errors"] for x in rows),
            "update_count": sum(x["action"]=="update" and not x["errors"] for x in rows),
            "unchanged_count": sum(x["action"]=="unchanged" and not x["errors"] for x in rows),
            "error_count": sum(bool(x["errors"]) for x in rows), "rows": rows,
            "note": "معاينة فقط: لم يتم إنشاء أو تعديل أي سجل"}

@app.post("/api/students/import/sync-commit")
def commit_student_sync(batch: ExcelSyncCommit, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    numbers = [x.university_number.strip() for x in batch.rows]
    if len(numbers) != len(set(numbers)):
        raise HTTPException(status_code=409, detail="يوجد رقم جامعي مكرر داخل الدفعة")
    departments = {d.code: d for d in db.scalars(select(Department).where(Department.is_active.is_(True))).all()}
    created = updated = unchanged = 0
    try:
        for row in batch.rows:
            number = row.university_number.strip()
            student = db.scalar(select(Student).where(Student.university_number == number))
            if student:
                if batch.mode == "insert_new":
                    raise HTTPException(status_code=409, detail=f"الرقم {number} موجود بالفعل")
                old = managed_student_snapshot(db, student)
                dept = departments.get(row.department_code.strip().upper()) if row.department_code else None
                if row.academic_stage == "department" and not dept:
                    raise HTTPException(status_code=422, detail=f"القسم غير معروف للرقم {number}")
                new = {"full_name": row.full_name.strip(), "academic_stage": row.academic_stage,
                       "department_id": dept.id if dept else None, "academic_year": row.academic_year.strip(),
                       "student_status": row.student_status, "nationality": row.nationality.strip(),
                       "national_id": row.national_id.strip(), "address": row.address.strip(),
                       "phone": row.phone.strip(), "email": row.email.strip()}
                if row.academic_stage == "preparatory" and row.department_code:
                    raise HTTPException(status_code=422, detail=f"طالب الإعدادي لا يرتبط بقسم: {number}")
                validate_student_department(db, new["academic_stage"], new["department_id"])
                if new == old:
                    unchanged += 1
                    continue
                apply_managed_snapshot(db, student, new)
                audit(db, user, "update", "student", student.id, old, new,
                      reason=f"{batch.reason.strip()} | تحديث جماعي من Excel")
                updated += 1
            else:
                if batch.mode == "update_existing":
                    continue
                dept = departments.get(row.department_code.strip().upper()) if row.department_code else None
                if row.academic_stage == "department" and not dept:
                    raise HTTPException(status_code=422, detail=f"القسم غير معروف للرقم {number}")
                validate_student_department(db, row.academic_stage, dept.id if dept else None)
                student = Student(university_number=number, full_name=row.full_name.strip(),
                    academic_stage=row.academic_stage, department_id=dept.id if dept else None,
                    academic_year=row.academic_year.strip(), student_status=row.student_status)
                db.add(student)
                db.flush()
                profile = StudentProfile(student_id=student.id, nationality=row.nationality.strip(),
                    national_id=row.national_id.strip(), address=row.address.strip(),
                    phone=row.phone.strip(), email=row.email.strip())
                db.add(profile)
                audit(db, user, "create", "student", student.id, new_value=managed_student_snapshot(db, student),
                      reason=f"{batch.reason.strip()} | إضافة جماعية من Excel")
                created += 1
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="تعارض أثناء الاعتماد؛ لم يتم حفظ أي تغيير")
    return {"created": created, "updated": updated, "unchanged": unchanged,
            "message": "تم اعتماد الدفعة في معاملة واحدة"}

@app.get("/api/students/{student_id}/archive-status")
def student_archive_status(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student: raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    record = db.scalar(select(StudentArchive).where(StudentArchive.student_id == student_id))
    return {"archived": bool(record and record.archived), "reason": record.reason if record else ""}


@app.post("/api/students/{student_id}/documents", status_code=201)
async def upload_student_document(student_id: int, file: UploadFile = File(...),
                                  description: str = Form(default=""),
                                  db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="الملف فارغ")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="الحد الأقصى لحجم المستند 10 ميجابايت")
    filename = (file.filename or "document").replace("\\", "_").replace("/", "_")[:240]
    document = StudentDocument(student_id=student_id, filename=filename,
        content_type=file.content_type or "application/octet-stream", file_data=raw,
        description=description.strip(), uploaded_by=user.id)
    db.add(document)
    db.flush()
    audit(db, user, "upload", "student_document", document.id,
          new_value={"student_id": student_id, "filename": filename, "content_type": document.content_type},
          reason=description.strip() or "إرفاق مستند مؤيد بملف الطالب")
    db.commit()
    return {"id": document.id, "filename": filename, "description": document.description,
            "created_at": document.created_at}

@app.get("/api/students/{student_id}/documents")
def list_student_documents(student_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    ensure_student_scope(db, user, student)
    rows = db.scalars(select(StudentDocument).where(StudentDocument.student_id == student_id)
                      .order_by(StudentDocument.id.desc())).all()
    return [{"id": x.id, "filename": x.filename, "description": x.description,
             "content_type": x.content_type, "created_at": x.created_at,
             "download_url": f"/api/students/{student_id}/documents/{x.id}/download"} for x in rows]

@app.get("/api/students/{student_id}/documents/{document_id}/download")
def download_student_document(student_id: int, document_id: int,
                              db: Session = Depends(get_db), user: User = Depends(current_user)):
    from fastapi.responses import Response
    document = db.scalar(select(StudentDocument).where(
        StudentDocument.id == document_id, StudentDocument.student_id == student_id))
    if not document:
        raise HTTPException(status_code=404, detail="المستند غير موجود")
    ensure_student_scope(db, user, db.get(Student, student_id))
    safe_name = document.filename.replace('"', "")
    return Response(content=document.file_data, media_type=document.content_type,
                    headers={"Content-Disposition": f'attachment; filename="{safe_name}"'})



@app.get("/api/student-duplicates/check")
def check_student_duplicates(university_number: str | None = None,
                             full_name: str | None = None,
                             national_id: str | None = None,
                             db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    candidates = {}
    if user.role == "registrar":
        if user.department_group == "PET_GAS_MINES":
            allowed_ids = db.scalars(select(Department.id).where(Department.code.in_(PET_GAS_MINES_CODES))).all()
            scope_filter = Student.department_id.in_(allowed_ids)
        elif user.department_id:
            scope_filter = Student.department_id == user.department_id
        else:
            raise HTTPException(status_code=403, detail="لم يتم إسناد قسم إلى حسابك")
    else:
        scope_filter = None
    if university_number and university_number.strip():
        stmt = select(Student).where(Student.university_number == university_number.strip())
        if scope_filter is not None: stmt = stmt.where(scope_filter)
        rows = db.scalars(stmt.limit(10)).all()
        for row in rows:
            candidates[row.id] = {"id": row.id, "university_number": row.university_number,
                                  "full_name": row.full_name, "match_reason": "تطابق الرقم الجامعي"}
    if national_id and national_id.strip():
        stmt = select(Student, StudentProfile).join(
            StudentProfile, StudentProfile.student_id == Student.id
        ).where(StudentProfile.national_id == national_id.strip())
        if scope_filter is not None: stmt = stmt.where(scope_filter)
        rows = db.execute(stmt.limit(10)).all()
        for student, profile in rows:
            candidates[student.id] = {"id": student.id, "university_number": student.university_number,
                                      "full_name": student.full_name, "match_reason": "تطابق الرقم القومي"}
    if full_name and full_name.strip():
        normalized = " ".join(full_name.split()).lower()
        stmt = select(Student).where(func.lower(Student.full_name) == normalized)
        if scope_filter is not None: stmt = stmt.where(scope_filter)
        rows = db.scalars(stmt.limit(10)).all()
        for row in rows:
            candidates.setdefault(row.id, {"id": row.id, "university_number": row.university_number,
                                           "full_name": row.full_name, "match_reason": "تشابه الاسم بالكامل"})
    return {"has_possible_duplicates": bool(candidates), "matches": list(candidates.values()),
            "note": "التطابق بالاسم تنبيه للمراجعة وليس إثباتًا أن الطالب هو الشخص نفسه"}


# مركز استيراد البيانات متعدد التنسيقات: يحفظ المصدر الأصلي ويستورد الحقول المؤكدة فقط.
@app.post("/api/import-center/preview")
async def import_center_preview(file: UploadFile = File(...),
                                db: Session = Depends(get_db), user: User = Depends(require_admin)):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=415, detail="ارفع ملف Excel بصيغة .xlsx")
    raw = await file.read()
    if not raw or len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="الملف فارغ أو يتجاوز الحد الأقصى 20 ميجابايت")
    try:
        from .import_center_parser import parse_workbook
        parsed_rows = parse_workbook(raw, file.filename)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"تعذر تحليل ملف Excel: {str(exc)[:180]}")
    if not parsed_rows:
        raise HTTPException(status_code=422, detail="لم يتم العثور على صفوف بيانات قابلة للمعاينة")
    batch = ExcelImportBatch(source_filename=file.filename[:240],
        source_kind="student_register" if any(x["record_kind"] == "student" for x in parsed_rows) else "source_document",
        total_rows=len(parsed_rows), created_by=user.id)
    db.add(batch)
    db.flush()
    seen = set()
    result_rows = []
    for item in parsed_rows:
        number = item["student_number"]
        warnings = list(item["warnings"])
        existing = None
        if number:
            existing = db.scalar(select(Student).where(Student.university_number == number))
            if number in seen:
                warnings.append("الرقم الجامعي مكرر داخل الملف/الأوراق؛ راجع التكرار قبل الاعتماد")
            if existing and existing.academic_stage != "department":
                warnings.append("الطالب موجود بالمرحلة الإعدادية؛ يلزم ربطه بقرار التوزيع قبل نقله للقسم")
            elif existing and existing.department_id:
                target_code = (item["parsed"].get("department_code") or "").upper()
                current_department = db.get(Department, existing.department_id)
                if target_code and current_department and current_department.code != target_code:
                    warnings.append("القسم في الملف يختلف عن قسم الطالب المسجل؛ لن يتم نقل الطالب تلقائيًا")
            seen.add(number)
        if item["record_kind"] == "student" and not item["parsed"].get("department_code"):
            warnings.append("لا يمكن إنشاء ملف طالب قبل تحديد القسم")
        row = ExcelImportRow(batch_id=batch.id, sheet_name=item["sheet_name"][:160],
            row_number=item["row_number"], record_kind=item["record_kind"],
            student_number=number[:50], student_name=item["student_name"][:220],
            parsed_json=json.dumps(item["parsed"], ensure_ascii=False),
            raw_json=json.dumps(item["raw"], ensure_ascii=False),
            warnings_json=json.dumps(warnings, ensure_ascii=False),
            status="matched" if existing else "pending", student_id=existing.id if existing else None)
        db.add(row)
        result_rows.append({"sheet": item["sheet_name"], "row": item["row_number"],
            "kind": item["record_kind"], "student_number": number,
            "student_name": item["student_name"], "existing_student": bool(existing),
            "warnings": warnings, "parsed": item["parsed"]})
    db.commit()
    return {"batch_id": batch.id, "filename": batch.source_filename,
        "total_rows": len(result_rows),
        "student_rows": sum(x["kind"] == "student" for x in result_rows),
        "source_only_rows": sum(x["kind"] != "student" for x in result_rows),
        "matched_students": sum(x["existing_student"] for x in result_rows),
        "warning_rows": sum(bool(x["warnings"]) for x in result_rows),
        "rows": result_rows[:500],
        "note": "هذه معاينة محفوظة في مركز الاستيراد. لم يتم تعديل أي ملف طالب أو حركة مالية."}


@app.get("/api/import-center/batches")
def list_import_batches(db: Session = Depends(get_db), user: User = Depends(require_admin)):
    batches = db.scalars(select(ExcelImportBatch).order_by(ExcelImportBatch.id.desc()).limit(100)).all()
    return [{"id": b.id, "filename": b.source_filename, "kind": b.source_kind,
        "status": b.status, "total_rows": b.total_rows, "created_at": b.created_at,
        "committed_at": b.committed_at} for b in batches]


@app.get("/api/import-center/batches/{batch_id}")
def import_batch_details(batch_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    batch = db.get(ExcelImportBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="دفعة الاستيراد غير موجودة")
    rows = db.scalars(select(ExcelImportRow).where(ExcelImportRow.batch_id == batch_id)
        .order_by(ExcelImportRow.sheet_name, ExcelImportRow.row_number)).all()
    return {"id": batch.id, "filename": batch.source_filename, "status": batch.status,
        "total_rows": batch.total_rows, "rows": [{
            "id": r.id, "sheet": r.sheet_name, "row": r.row_number,
            "kind": r.record_kind, "student_number": r.student_number,
            "student_name": r.student_name, "status": r.status,
            "warnings": json.loads(r.warnings_json or "[]"),
            "parsed": json.loads(r.parsed_json or "{}"),
            "raw": json.loads(r.raw_json or "[]")
        } for r in rows]}


@app.post("/api/import-center/batches/{batch_id}/commit")
def commit_import_batch(batch_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    batch = db.get(ExcelImportBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="دفعة الاستيراد غير موجودة")
    if batch.status == "committed":
        raise HTTPException(status_code=409, detail="تم اعتماد هذه الدفعة من قبل")
    all_rows = db.scalars(select(ExcelImportRow).where(
        ExcelImportRow.batch_id == batch_id
    ).order_by(ExcelImportRow.sheet_name, ExcelImportRow.row_number)).all()
    rows = [r for r in all_rows if r.record_kind == "student"]
    fee_count = 0
    departments = {d.code: d for d in db.scalars(select(Department)).all()}
    seen = set()
    created = updated_profiles = linked = skipped = 0
    try:
        for source in all_rows:
            if source.record_kind != "fee_catalog":
                continue
            data = json.loads(source.parsed_json or "{}")
            duplicate_fee = db.scalar(select(FeeCatalogItem).where(
                FeeCatalogItem.source_batch_id == batch_id,
                FeeCatalogItem.source_sheet == source.sheet_name,
                FeeCatalogItem.source_row == source.row_number))
            if not duplicate_fee and data.get("service_name"):
                db.add(FeeCatalogItem(service_name=data["service_name"][:300],
                    amount_text=(data.get("amount_text") or "")[:80],
                    amount_words=data.get("amount_words") or "",
                    currency=data.get("currency") or "unspecified",
                    bank_name=(data.get("bank_name") or "")[:200],
                    source_batch_id=batch_id, source_sheet=source.sheet_name,
                    source_row=source.row_number, is_approved=False))
                fee_count += 1
                source.status = "catalog_saved"
        for source in rows:
            data = json.loads(source.parsed_json or "{}")
            number = (data.get("university_number") or "").strip()
            name = (data.get("full_name") or "").strip()
            code = (data.get("department_code") or "").strip().upper()
            warnings = json.loads(source.warnings_json or "[]")
            if not number or not name or not code or code not in departments:
                source.status = "needs_review"
                skipped += 1
                continue
            if number in seen:
                source.status = "duplicate_in_batch"
                skipped += 1
                continue
            seen.add(number)
            student = db.scalar(select(Student).where(Student.university_number == number))
            if student:
                # Do not silently promote a preparatory student or reassign an existing student.
                # Department transfer must pass through the approved distribution workflow.
                if student.academic_stage != "department" or not student.department_id:
                    source.status = "stage_transition_review"
                    skipped += 1
                    continue
                if student.department_id != departments[code].id:
                    source.status = "department_conflict"
                    skipped += 1
                    continue
                source.student_id = student.id
                linked += 1
            else:
                student = Student(university_number=number, full_name=name,
                    academic_stage="department", department_id=departments[code].id,
                    academic_year=(data.get("academic_year") or "")[:20], student_status="active")
                db.add(student)
                db.flush()
                source.student_id = student.id
                created += 1
                audit(db, user, "create", "student", student.id,
                    new_value={"university_number": number, "full_name": name,
                        "department_code": code, "academic_year": data.get("academic_year", "")},
                    reason=f"استيراد من {batch.source_filename} - {source.sheet_name} - صف {source.row_number}")
            profile = db.scalar(select(StudentProfile).where(StudentProfile.student_id == student.id))
            if not profile:
                profile = StudentProfile(student_id=student.id)
                db.add(profile)
            changed = False
            for field, value in (("nationality", data.get("nationality")),
                                 ("phone", data.get("phone"))):
                value = (value or "").strip()
                if value and not getattr(profile, field):
                    setattr(profile, field, value)
                    changed = True
            if changed:
                updated_profiles += 1
            # Keep every source row as an unverified historical fact; no GPA/result is auto-approved.
            details = {"source_data": data, "raw_row": json.loads(source.raw_json or "[]"),
                "source_kind": "excel_register"}
            dedup = __import__("hashlib").sha256(
                f"{batch.id}|{source.sheet_name}|{source.row_number}|{number}".encode("utf-8")
            ).hexdigest()
            exists_event = db.scalar(select(AcademicEvent).where(
                AcademicEvent.student_id == student.id, AcademicEvent.dedup_key == dedup))
            if not exists_event:
                db.add(AcademicEvent(student_id=student.id, event_type="source_register_import",
                    academic_year=(data.get("academic_year") or "")[:20],
                    title=f"استيراد سجل {data.get('level') or source.sheet_name}"[:240],
                    details_json=json.dumps(details, ensure_ascii=False),
                    source_type="excel", source_file=batch.source_filename[:240],
                    source_row=source.row_number, approval_status="unverified", dedup_key=dedup,
                    created_by=user.id))
            source.status = "imported"
        batch.status = "committed"
        batch.committed_at = datetime.utcnow()
        audit(db, user, "import", "excel_import_batch", batch.id,
            new_value={"filename": batch.source_filename, "created": created,
                "linked": linked, "skipped": skipped, "fee_catalog_items": fee_count},
            reason="اعتماد دفعة استيراد Excel")
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"batch_id": batch.id, "created_students": created,
        "linked_existing": linked, "profiles_enriched": updated_profiles, "fee_catalog_items_saved": fee_count,
        "skipped_for_review": skipped,
        "message": "تم حفظ الطلاب والوقائع المصدرية غير المعتمدة. لم يتم تسجيل أي مبلغ كمدفوع تلقائيًا."}


@app.get("/api/fees/catalog")
def list_fee_catalog(db: Session = Depends(get_db), user: User = Depends(require_admin)):
    rows = db.scalars(select(FeeCatalogItem).order_by(
        FeeCatalogItem.service_name, FeeCatalogItem.id.desc())).all()
    return [{"id": x.id, "service_name": x.service_name, "amount_text": x.amount_text,
        "amount_words": x.amount_words, "currency": x.currency, "bank_name": x.bank_name,
        "source_batch_id": x.source_batch_id, "source_sheet": x.source_sheet,
        "source_row": x.source_row, "is_approved": x.is_approved}
        for x in rows]
