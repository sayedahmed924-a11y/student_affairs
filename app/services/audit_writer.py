"""Audit event writer shared by application services and auth dependencies."""
import json
from ..models import User, AuditLog

def audit(db, user: User, action: str, entity_type: str, entity_id: str,
          old_value=None, new_value=None, reason=None):
    db.add(AuditLog(user_id=user.id, action=action, entity_type=entity_type,
                    entity_id=str(entity_id),
                    old_value=json.dumps(old_value, ensure_ascii=False, default=str) if old_value is not None else None,
                    new_value=json.dumps(new_value, ensure_ascii=False, default=str) if new_value is not None else None,
                    reason=reason))
