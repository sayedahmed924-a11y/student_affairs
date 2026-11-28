from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session
from sqlalchemy import select
from .config import settings
from .database import Base, engine, get_db, SessionLocal
from .models import User, Department, AuditLog
from .security import hash_password, verify_password, create_access_token, ALGORITHM

DEPARTMENTS = [
    ("مدني", "CIV"), ("طبية", "MED"), ("حاسبات", "CMP"),
    ("ميكانيكا قوى", "PWR"), ("ميكانيكا إنتاج", "PRD"),
    ("اتصالات", "COM"), ("عمارة", "ARC"), ("بترول", "PET"),
    ("فلزات", "MET"), ("مناجم", "MIN")
]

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
    user = db.scalar(select(User).where(User.username == username, User.is_active == True))
    if not user:
        raise HTTPException(status_code=401, detail="المستخدم غير موجود أو موقوف")
    return user

@app.get("/health")
def health():
    return {"status": "ok", "application": settings.app_name}

@app.post("/api/login")
def login(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == username, User.is_active == True))
    if not user or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="اسم المستخدم أو كلمة المرور غير صحيحة")
    return {"access_token": create_access_token(user.username), "token_type": "bearer",
            "display_name": user.display_name, "role": user.role}

@app.get("/api/departments")
def departments(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(Department).order_by(Department.sort_order)).all()
    return [{"id": d.id, "name": d.name, "code": d.code, "is_active": d.is_active} for d in rows]

@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse("""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>شؤون الطلاب</title>
    <style>
    body{font-family:Tahoma,Arial;background:#f3f6fa;margin:0;color:#172033}
    main{max-width:760px;margin:5vh auto;padding:24px}
    .card{background:white;border-radius:16px;padding:24px;box-shadow:0 8px 30px #10204012}
    h1{margin-top:0;color:#174b70}.muted{color:#65758b}
    input,button{box-sizing:border-box;width:100%;padding:12px;margin:7px 0;border:1px solid #ccd5df;border-radius:9px;font-size:16px}
    button{background:#176b87;color:white;border:0;cursor:pointer}
    li{padding:7px;border-bottom:1px solid #edf0f4}
    </style><main><section class="card"><h1>نظام شؤون الطلاب</h1>
    <p class="muted">نسخة الشبكة المحلية — تسجيل الدخول من جهاز الخادم أو أي جهاز على الشبكة.</p>
    <form id="login"><input name="username" placeholder="اسم المستخدم" value="admin" required>
    <input name="password" type="password" placeholder="كلمة المرور" required>
    <button>دخول</button></form><p id="msg" class="muted"></p><div id="content"></div></section></main>
    <script>
    const form=document.getElementById('login'),msg=document.getElementById('msg'),content=document.getElementById('content');
    form.onsubmit=async e=>{e.preventDefault();msg.textContent='جار تسجيل الدخول...';
      const data=new FormData(form);try{const r=await fetch('/api/login',{method:'POST',body:data});
      const j=await r.json();if(!r.ok)throw Error(j.detail||'تعذر الدخول');
      sessionStorage.setItem('token',j.access_token);msg.textContent='مرحبًا '+j.display_name;
      const d=await fetch('/api/departments',{headers:{Authorization:'Bearer '+j.access_token}});
      const list=await d.json();content.innerHTML='<h3>الأقسام</h3><ul>'+list.map(x=>'<li>'+x.name+'</li>').join('')+'</ul>';
      }catch(err){msg.textContent=err.message}};
    </script></html>""")

@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return {"username": user.username, "display_name": user.display_name, "role": user.role}
