"""HTTP controller for audit-log browsing."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..services.audit_service import list_audit
from .dependencies import require_admin

router = APIRouter()

@router.get("/api/audit")
def list_audit_endpoint(limit: int = Query(default=50, ge=1, le=200),
                        db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return list_audit(db, limit)
