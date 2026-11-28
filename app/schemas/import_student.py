"""Excel import request schemas."""
from pydantic import BaseModel, Field
from .student import Stage, StudentStatus

class ImportStudent(BaseModel):
    university_number: str
    full_name: str
    academic_stage: Stage = "preparatory"
    department_code: str | None = None
    academic_year: str = ""
    student_status: StudentStatus = "active"

class ImportBatch(BaseModel):
    rows: list[ImportStudent] = Field(min_length=1, max_length=5000)
