"""User persistence and lookup operations."""
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from ..models import User, Department

class UserRepository:
    def get_by_username(self, db: Session, username: str):
        return db.scalar(select(User).where(User.username == username))
    def get(self, db: Session, user_id: int):
        return db.get(User, user_id)
    def list(self, db: Session):
        return db.scalars(select(User).order_by(User.id)).all()
    def count_active_admins(self, db: Session):
        return db.scalar(select(func.count(User.id)).where(User.role == "super_admin", User.is_active.is_(True))) or 0
    def department_is_active(self, db: Session, department_id: int):
        department = db.get(Department, department_id)
        return bool(department and department.is_active)
    def add(self, db: Session, user: User):
        db.add(user)
        db.flush()
        return user

repository = UserRepository()
