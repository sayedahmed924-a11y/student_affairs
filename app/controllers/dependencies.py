"""Shared authentication and audit dependencies used by HTTP controllers."""
import json
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..config import settings
from ..database import get_db
from ..models import User
from ..services.audit_writer import audit
from ..services.student_mapper import student_dict
from ..security import ALGORITHM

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
