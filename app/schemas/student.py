"""Student API request schemas and constrained field types."""
from typing import Literal
from pydantic import BaseModel, Field

Stage = Literal["preparatory", "department"]
StudentStatus = Literal["active", "suspended", "withdrawn", "graduated", "dismissed"]

class StudentCreate(BaseModel):
    university_number: str = Field(min_length=1, max_length=50)
    full_name: str = Field(min_length=2, max_length=220)
    academic_stage: Stage = "preparatory"
    department_id: int | None = None
    academic_year: str = Field(default="", max_length=20)
    student_status: StudentStatus = "active"

class StudentUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=220)
    academic_stage: Stage | None = None
    department_id: int | None = None
    academic_year: str | None = Field(default=None, max_length=20)
    student_status: StudentStatus | None = None
