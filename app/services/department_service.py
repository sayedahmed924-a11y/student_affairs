"""Department use cases."""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from ..models import Department, User
from ..repositories.department_repository import repository
from ..controllers.dependencies import audit

class DepartmentServiceError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code, self.detail = status_code, detail
        super().__init__(detail)

def list_departments(db: Session):
    return [{"id": d.id, "name": d.name, "code": d.code, "is_active": d.is_active,
             "sort_order": d.sort_order} for d in repository.list(db)]

def create_department(db: Session, data, user: User):
    department = Department(name=data.name.strip(), code=data.code.strip().upper(), sort_order=data.sort_order)
    try:
        repository.add(db, department)
        audit(db, user, "create", "department", department.id,
              new_value={"name": department.name, "code": department.code})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise DepartmentServiceError(409, "اسم القسم أو رمزه مستخدم بالفعل")
    return {"id": department.id, "name": department.name, "code": department.code}

def update_department(db: Session, department_id: int, data, user: User):
    department = repository.get(db, department_id)
    if not department:
        raise DepartmentServiceError(404, "القسم غير موجود")
    old = {"name": department.name, "sort_order": department.sort_order, "is_active": department.is_active}
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(department, key, value)
    new = {"name": department.name, "sort_order": department.sort_order, "is_active": department.is_active}
    audit(db, user, "update", "department", department.id, old, new)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise DepartmentServiceError(409, "اسم القسم مستخدم بالفعل")
    return {"id": department.id, "name": department.name, "is_active": department.is_active}
