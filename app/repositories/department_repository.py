"""Department persistence operations."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..models import Department

class DepartmentRepository:
    def list(self, db: Session):
        return db.scalars(select(Department).order_by(Department.sort_order, Department.name)).all()
    def get(self, db: Session, department_id: int):
        return db.get(Department, department_id)
    def get_by_code(self, db: Session, code: str):
        return db.scalar(select(Department).where(Department.code == code))
    def add(self, db: Session, department: Department):
        db.add(department)
        db.flush()
        return department

repository = DepartmentRepository()
