"""Shared report query schema types."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, Field, model_validator

class ReportFilters(BaseModel):
    q: str | None = Field(default=None, max_length=120)
    university_number: str | None = Field(default=None, max_length=50)
    stage: Literal["preparatory", "department"] | None = None
    status: Literal["active", "suspended", "withdrawn", "graduated", "dismissed"] | None = None
    department_id: int | None = Field(default=None, ge=1)
    academic_year: str | None = Field(default=None, max_length=20)
    created_from: date | None = None
    created_to: date | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.created_from and self.created_to and self.created_from > self.created_to:
            raise ValueError("created_from must be before created_to")
        return self
