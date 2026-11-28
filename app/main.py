from contextlib import asynccontextmanager
from datetime import datetime
import json
from typing import Literal

from fastapi import Depends, FastAPI, Form, HTTPException, Query, File, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, or_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .database import Base, engine, get_db, SessionLocal
from .models import User, Department, Student, AuditLog
from .security import hash_password, verify_password, create_access_token, ALGORITHM
from .academic import router as academic_router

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
app.include_router(academic_router)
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
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    total = db.scalar(count_stmt) or 0
    rows = db.scalars(stmt.order_by(Student.id.desc()).offset((page-1)*page_size).limit(page_size)).all()
    department_ids = {s.department_id for s in rows if s.department_id is not None}
    department_names = {}
    if department_ids:
        department_names = {d.id: d.name for d in db.scalars(select(Department).where(Department.id.in_(department_ids))).all()}
    items = []
    for student in rows:
        item = student_dict(student)
        item["department_name"] = department_names.get(student.department_id)
        items.append(item)
    return {"items": items, "total": total, "page": page, "page_size": page_size}

@app.post("/api/students", status_code=201)
def create_student(data: StudentCreate, db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    number = data.university_number.strip()
    name = data.full_name.strip()
    if not number or not name:
        raise HTTPException(status_code=422, detail="الرقم الجامعي والاسم مطلوبان")
    validate_student_department(db, data.academic_stage, data.department_id)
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
    return student_dict(student)

@app.put("/api/students/{student_id}")
def update_student(student_id: int, data: StudentUpdate, db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    student = db.get(Student, student_id)
    if not student: raise HTTPException(status_code=404, detail="الطالب غير موجود")
    changes = data.model_dump(exclude_unset=True)
    if not changes: raise HTTPException(status_code=400, detail="لا توجد بيانات للتعديل")
    next_stage = changes.get("academic_stage", student.academic_stage)
    next_department = changes.get("department_id", student.department_id)
    if next_stage != student.academic_stage or next_department != student.department_id:
        raise HTTPException(status_code=409, detail="لا يجوز تغيير المرحلة أو القسم مباشرة؛ استخدم إجراء التوزيع لتسجيل القرار وحفظ تاريخ الانتقال")
    validate_student_department(db, next_stage, next_department)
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
