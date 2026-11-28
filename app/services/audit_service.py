"""Audit-log query use cases."""
from sqlalchemy.orm import Session
from ..repositories.audit_repository import repository

def list_audit(db: Session, limit: int = 50):
    rows = repository.latest(db, limit)
    return [{"id": x.id, "user_id": x.user_id, "action": x.action,
             "entity_type": x.entity_type, "entity_id": x.entity_id,
             "old_value": x.old_value, "new_value": x.new_value,
             "reason": x.reason, "created_at": x.created_at} for x in rows]
