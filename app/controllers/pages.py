"""MVC page controller."""
from pathlib import Path
from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter()
_VIEW_FILE = Path(__file__).resolve().parents[1] / "static" / "index.html"

@router.get("/", include_in_schema=False)
def home_page():
    return FileResponse(_VIEW_FILE, media_type="text/html; charset=utf-8")
