"""Read-only aggregate and filtered-query persistence for student reports."""
from datetime import datetime
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session
from ..models import Student, Department

class ReportRepository:
    def _filters(self, *, q=None, university_number=None, stage=None, status=None,
                 department_id=None, academic_year=None, created_from=None, created_to=None):
        filters = []
        if q and q.strip():
            term = f"%{q.strip()}%"
            filters.append(or_(Student.full_name.ilike(term), Student.university_number.ilike(term)))
        if university_number and university_number.strip():
            filters.append(Student.university_number == university_number.strip())
        if stage: filters.append(Student.academic_stage == stage)
        if status: filters.append(Student.student_status == status)
        if department_id is not None: filters.append(Student.department_id == department_id)
        if academic_year and academic_year.strip():
            filters.append(Student.academic_year.ilike(f"%{academic_year.strip()}%"))
        if created_from: filters.append(Student.created_at >= datetime.combine(created_from, datetime.min.time()))
        if created_to: filters.append(Student.created_at < datetime.combine(created_to, datetime.max.time()))
        return filters

    def page(self, db: Session, *, page=1, page_size=50, **filters):
        where = self._filters(**filters)
        count = db.scalar(select(func.count(Student.id)).where(*where)) or 0
        stmt = (select(Student, Department.name)
                .outerjoin(Department, Department.id == Student.department_id)
                .where(*where).order_by(Student.id.desc())
                .offset((page - 1) * page_size).limit(page_size))
        return db.execute(stmt).all(), count

    def all_for_export(self, db: Session, *, limit=50000, **filters):
        where = self._filters(**filters)
        stmt = (select(Student, Department.name)
                .outerjoin(Department, Department.id == Student.department_id)
                .where(*where).order_by(Student.id.desc()).limit(limit + 1))
        return db.execute(stmt).all()

    def summary(self, db: Session, **filters):
        where = self._filters(**filters)
        total = db.scalar(select(func.count(Student.id)).where(*where)) or 0
        stage_rows = db.execute(select(Student.academic_stage, func.count(Student.id)).where(*where).group_by(Student.academic_stage)).all()
        status_rows = db.execute(select(Student.student_status, func.count(Student.id)).where(*where).group_by(Student.student_status)).all()
        year_rows = db.execute(select(Student.academic_year, func.count(Student.id)).where(*where).group_by(Student.academic_year).order_by(Student.academic_year)).all()
        department_rows = db.execute(
            select(Student.department_id, Department.name, func.count(Student.id))
            .outerjoin(Department, Department.id == Student.department_id)
            .where(*where).group_by(Student.department_id, Department.name)
            .order_by(Department.name)
        ).all()
        return {
            "total": total,
            "by_stage": [{"key": key, "count": count} for key, count in stage_rows],
            "by_status": [{"key": key, "count": count} for key, count in status_rows],
            "by_year": [{"key": key or "غير محدد", "count": count} for key, count in year_rows],
            "by_department": [{"department_id": department_id, "name": name or "بدون قسم", "count": count} for department_id, name, count in department_rows],
        }

repository = ReportRepository()
