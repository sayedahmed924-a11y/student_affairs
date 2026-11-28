"""Database lookups used by bulk student import."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..models import Student, Department

class ImportRepository:
    def existing_numbers(self, db: Session, numbers: list[str]):
        return set(db.scalars(select(Student.university_number).where(Student.university_number.in_(numbers))).all())
    def active_departments_by_code(self, db: Session):
        return {d.code: d for d in db.scalars(select(Department).where(Department.is_active.is_(True))).all()}

repository = ImportRepository()
