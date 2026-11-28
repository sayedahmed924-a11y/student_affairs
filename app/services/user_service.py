"""Authentication and user administration use cases."""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from ..models import User
from ..security import hash_password, verify_password, create_access_token
from ..repositories.user_repository import repository
from .audit_writer import audit

class UserServiceError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code, self.detail = status_code, detail
        super().__init__(detail)

def login(db: Session, username: str, password: str):
    account = repository.get_by_username(db, username)
    if not account or not account.is_active or not verify_password(password, account.password_hash):
        raise UserServiceError(401, "اسم المستخدم أو كلمة المرور غير صحيحة")
    return {"access_token": create_access_token(account.username), "token_type": "bearer",
            "display_name": account.display_name, "role": account.role}

def list_users(db: Session):
    return [{"id": x.id, "username": x.username, "display_name": x.display_name,
             "role": x.role, "department_id": x.department_id,
             "is_active": x.is_active, "created_at": x.created_at}
            for x in repository.list(db)]

def _validate_assignment(db: Session, role: str, department_id: int | None):
    if role == "registrar":
        if department_id is None or not repository.department_is_active(db, department_id):
            raise UserServiceError(422, "يجب اختيار قسم مفعل لموظف شؤون الطلاب")
    elif department_id is not None:
        raise UserServiceError(422, "لا يمكن ربط هذا الدور بقسم")

def create_user(db: Session, data, actor: User):
    username = data.username.strip()
    if repository.get_by_username(db, username):
        raise UserServiceError(409, "اسم المستخدم مستخدم بالفعل")
    _validate_assignment(db, data.role, data.department_id)
    account = User(username=username, display_name=data.display_name.strip(),
                   password_hash=hash_password(data.password), role=data.role,
                   department_id=data.department_id, is_active=True)
    try:
        repository.add(db, account)
        audit(db, actor, "create", "user", account.id,
              new_value={"username": account.username, "display_name": account.display_name,
                         "role": account.role, "department_id": account.department_id})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise UserServiceError(409, "تعذر إنشاء الحساب بسبب تعارض في البيانات")
    return {"id": account.id, "username": account.username, "display_name": account.display_name,
            "role": account.role, "department_id": account.department_id, "is_active": account.is_active}

def update_user(db: Session, user_id: int, data, actor: User):
    account = repository.get(db, user_id)
    if not account:
        raise UserServiceError(404, "الحساب غير موجود")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise UserServiceError(400, "لا توجد تغييرات")
    new_role = changes.get("role", account.role)
    new_department = changes.get("department_id", account.department_id)
    new_active = changes.get("is_active", account.is_active)
    if account.id == actor.id and new_active is False:
        raise UserServiceError(400, "لا يمكنك إيقاف حسابك الحالي")
    if account.role == "super_admin" and (new_role != "super_admin" or new_active is False):
        if repository.count_active_admins(db) <= 1:
            raise UserServiceError(409, "لا يمكن إيقاف أو تخفيض صلاحية آخر مدير نظام")
    _validate_assignment(db, new_role, new_department)
    old = {"display_name": account.display_name, "role": account.role,
           "department_id": account.department_id, "is_active": account.is_active}
    password = changes.pop("password", None)
    if password:
        account.password_hash = hash_password(password)
    for key, value in changes.items():
        setattr(account, key, value.strip() if isinstance(value, str) else value)
    new = {"display_name": account.display_name, "role": account.role,
           "department_id": account.department_id, "is_active": account.is_active}
    audit(db, actor, "update", "user", account.id, old, new,
          reason="تغيير كلمة المرور" if password else None)
    db.commit()
    return {"id": account.id, "username": account.username, **new}
