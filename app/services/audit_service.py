"""Audit-log query use cases."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..models import AuditLog

def list_audit(db: Session, limit: int = 50):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    return [{"id": x.id, "user_id": x.user_id, "action": x.action,
             "entity_type": x.entity_type, "entity_id": x.entity_id,
             "old_value": x.old_value, "new_value": x.new_value,
             "reason": x.reason, "created_at": x.created_at} for x in rows]
