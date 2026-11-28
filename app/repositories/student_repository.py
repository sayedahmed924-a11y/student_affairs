"""SQLAlchemy persistence operations for student records."""
from sqlalchemy import select, or_, func
from sqlalchemy.orm import Session
from ..models import Student

class StudentRepository:
    def list(self, db: Session, *, q=None, stage=None, status=None, department_id=None, page=1, page_size=25):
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
        return rows, total

    def get(self, db: Session, student_id: int):
        return db.get(Student, student_id)

    def get_by_number(self, db: Session, university_number: str):
        return db.scalar(select(Student).where(Student.university_number == university_number))

    def add(self, db: Session, student: Student):
        db.add(student)
        db.flush()
        return student

repository = StudentRepository()
