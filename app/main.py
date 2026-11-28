"""Application composition root: startup lifecycle and router registration."""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from sqlalchemy import select
from .config import settings
from .database import Base, engine, SessionLocal
from .models import User, Department
from .security import hash_password
from .controllers.pages import router as pages_router
from .controllers.students_controller import router as students_router
from .controllers.departments_controller import router as departments_router
from .controllers.users_controller import router as users_router
from .controllers.audit_controller import router as audit_router
from .controllers.import_controller import router as import_router
from .controllers.reports_controller import router as reports_router
from .controllers.finance_controller import router as finance_router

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

@app.get("/health")
def health():
    return {"status": "ok", "application": settings.app_name}

app.include_router(pages_router)
app.include_router(students_router)
app.include_router(departments_router)
app.include_router(users_router)
app.include_router(audit_router)
app.include_router(import_router)
app.include_router(reports_router)
app.include_router(finance_router)
