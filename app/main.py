from contextlib import asynccontextmanager
from datetime import datetime
import json
from typing import Literal

from fastapi import Depends, FastAPI, Form, HTTPException, Query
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
    return {"items": [student_dict(s) for s in rows], "total": total, "page": page, "page_size": page_size}

@app.post("/api/students", status_code=201)
def create_student(data: StudentCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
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
def update_student(student_id: int, data: StudentUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    student = db.get(Student, student_id)
    if not student: raise HTTPException(status_code=404, detail="الطالب غير موجود")
    changes = data.model_dump(exclude_unset=True)
    if not changes: raise HTTPException(status_code=400, detail="لا توجد بيانات للتعديل")
    next_stage = changes.get("academic_stage", student.academic_stage)
    next_department = changes.get("department_id", student.department_id)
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
