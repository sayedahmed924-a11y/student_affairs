"""Audit-log persistence queries."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..models import AuditLog

class AuditRepository:
    def latest(self, db: Session, limit: int = 50):
        return db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()

repository = AuditRepository()
