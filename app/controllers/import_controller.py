"""HTTP controller for Excel student import preview and commit."""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..schemas.import_student import ImportBatch
from ..services.import_service import preview_student_import, commit_student_import, ImportServiceError
from .dependencies import require_registrar

router = APIRouter()
def _run(operation, *args):
    try: return operation(*args)
    except ImportServiceError as exc: raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

@router.post("/api/students/import/preview")
async def preview_endpoint(file: UploadFile = File(...), user: User = Depends(require_registrar)):
    return _run(preview_student_import, file.filename, await file.read())

@router.post("/api/students/import/commit")
def commit_endpoint(batch: ImportBatch, db: Session = Depends(get_db), user: User = Depends(require_registrar)):
    return _run(commit_student_import, batch, db, user)
